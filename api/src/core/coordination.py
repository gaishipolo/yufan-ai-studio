"""集群协调原语：谁有资格跑「全集群只能跑一次」的任务。

以前调度器的约束写在注释里：「本扩展点不做分布式选主，多副本要自己加锁」。
结果是 `ARCHIVE_GC_ENABLED` 只能默认关掉——不可逆删除在多实例下会各跑一份，
而代码里没有任何地方能表达「我现在是不是唯一实例」。这不是文档问题，是缺一层能力。

这里把选主做成**可插拔策略**：

- `LocalLeaderElector`：单实例部署，永远返回 True（默认，行为与以前一致）；
- `BackendLeaderElector`：用归档存储已有的 `create()` 原子条件写抢一份带 TTL 的
  租约。本地驱动是 `O_EXCL`，S3 驱动是 `If-None-Match: *`，两者都是集群级原语，
  不需要引入 Redis / 数据库 advisory lock。租约过期后别人能接管，进程崩溃不会
  把任务永久锁死。**接管本身也要原子**——见 `BackendLeaderElector` 的类注释，
  那里记着「读到过期就删掉重建」为什么会让两个实例同时选上。

剩下的边界（不打算在这层解决）：执行时间超过 TTL 的任务仍可能被执行两遍——
本策略没有租约续期，`ttl` 要按「最慢一次 handler」给足。

`LEADER_ELECTOR=backend` 不是「顺便也支持多实例」：运行工作区仍需共享盘、
配额仍需串行化、预签名仍有 TOCTOU。doctor 会把这些边界逐条报出来。
"""

from __future__ import annotations

import time
import uuid
from contextlib import suppress
from datetime import datetime
from functools import lru_cache
from typing import Any, Protocol, runtime_checkable

from core.config import settings
from core.exceptions import Unavailable

__all__ = [
    "BackendLeaderElector",
    "LeaderElector",
    "LeaderLeaseStore",
    "LocalLeaderElector",
    "bind_leader_lease_store",
    "get_leader_elector",
    "get_leader_lease_store",
    "reset_leader_elector",
]

LEASE_PREFIX = "system/leases"


@runtime_checkable
class LeaderLeaseStore(Protocol):
    """选主租约需要的能力（**窄协议**）。

    core 是最底层，不能反向 import `infra` —— 以前这里直接 import 了
    `infra.archive.ArchiveStorage` 与 `get_archive_storage()`：import 期就把
    平台实现拉进来，方向倒置、且一旦 infra 引入 core 就成环。

    现在 core 只声明「要用哪几个方法」，实现由 infra 层注入
    （见 `bind_leader_lease_store`）。
    """

    def exists(self, location: Any) -> bool: ...

    def read(self, location: Any) -> Any: ...

    def create(self, location: Any, value: Any) -> bool: ...

    def remove(self, location: Any) -> None: ...

    def modified_at(self, location: Any) -> datetime | None: ...


#: 已注入的租约存储实现（由 infra 层在装配期 bind 进来）。
_lease_store: LeaderLeaseStore | None = None


def bind_leader_lease_store(store: LeaderLeaseStore) -> None:
    """注入「租约存储」的实现（由 infra 层调用）。

    没有默认值是有意的：`LEADER_ELECTOR=backend` 时如果没人接线，
    **响亮失败**（见 `get_leader_lease_store`）—— 静默退回 local 选主 =
    多实例各跑一份不可逆的删除，那正是这个机制要防的事故。
    """
    global _lease_store
    _lease_store = store


def get_leader_lease_store() -> LeaderLeaseStore:
    """取租约存储；没装配就**响亮失败**，不静默退回。"""
    if _lease_store is None:
        raise Unavailable(
            "选主租约存储未装配：core 不认识归档驱动，实现要由 infra 层 bind 进来"
        )
    return _lease_store

# 接管标记的有效期。接管本身是毫秒级动作，这个值只决定「接管者崩在中间之后，
# 别人要等多久才能接手」。不要调小到分钟以下：集群里各实例的墙钟可能差几秒，
# 太小会让「刚写下、还没做完」的标记被误判为过期。
TAKEOVER_TICKET_TTL_SEC = 300.0

# 过期接管票据最多向后找多少个后继键。正常只在接管者崩溃后才会往后走。
_MAX_TICKET_ATTEMPTS = 64

# 「读不动的租约」的宽限期：文件刚被改过就先不接管。
#
# 为什么需要：独占创建与内容发布之间有一个极短的窗口（`O_EXCL` 占位 → 发布），
# 读者会看到一个**空文件**。那可能是写者正在发布，也可能是写者崩了 —— 两者的
# 区别只有「距今多久」。抢走一个正在发布的租约 = 两个实例同时当 leader，一起跑
# 不可逆的删除；所以刚被改过的先放过这一轮，等它老到不可能还在写。
#
# 30 秒足以容忍集群里几秒的墙钟偏移（`TAKEOVER_TICKET_TTL_SEC` 的注释里
# 记着同一件事）。读不到修改时间的存储驱动按「不新」处理。
LEASE_CORRUPT_GRACE_SEC = 30.0


class _CorruptLease(Exception):
    """租约文件在，但内容读不动（半截 JSON / 空文件）。"""



@runtime_checkable
class LeaderElector(Protocol):
    """单次执行的资格判定。

    **两个方法都是同步的，而且允许阻塞**：底层原语（文件锁、对象存储条件写）
    没有异步版本。调用方负责把调用挪出事件循环——`Scheduler` 用
    `asyncio.to_thread` 包着调（见 `core/scheduler.py::_acquire`）。

    实现方**不要**自己 `async def`：那会让「调用方必须 offload」这条约定消失，
    下一个人在新调用点上直接 `await elector.acquire()` 就又把事件循环按住了。
    """

    # 策略名（local / backend），进 doctor 报告与日志
    name: str

    def acquire(self, name: str, *, ttl: float = 60.0) -> bool: ...
    def release(self, name: str) -> None: ...


class LocalLeaderElector:
    """单实例：所有任务都由自己跑。"""

    name = "local"

    def acquire(self, name: str, *, ttl: float = 60.0) -> bool:
        return True

    def release(self, name: str) -> None:
        return None


class BackendLeaderElector:
    """用归档存储的条件写抢租约；同一时刻全集群只有一个实例成功。

    租约值里带 `holder` 与过期时间：进程挂掉不会释放文件，靠 TTL 让别的实例接管。
    续租不是必需的——周期任务的执行时间远小于 TTL，`acquire` 成功即执行一轮；
    超过 TTL 的长任务仍可能被执行两遍，这是本策略的已知边界，doctor 会报出来。

    ## 接管为什么需要一个额外的键（这一条不是啰嗦，是事故）

    `create()` 是这里唯一的原子原语（本地 `O_EXCL` / S3 `If-None-Match: *`），
    而**删除不是**。「读到过期 → 删掉 → 重建」因此不是原子的：

        A 读到过期租约 ┐
        B 读到过期租约 ┘（同一份）
        B 删除 → B 重建成功（B 认为自己是 leader，开始跑 GC）
        A 删除 ← 把 B 刚写的那份删了！
        A 重建成功（A 也认为自己是 leader）

    两个实例同时跑同一个「不可逆删除」任务。注释里写「只有一个 create 会成功」
    是错的：抢占发生在 create 之前，那次 create 早已成功。

    补法是给「接管」这个动作本身也找一个原子性：接管权写在一个**只由被接管的
    那份租约决定**的键上（`leases/<name>.takeover-<旧到期毫秒>.json`）。所有
    竞争者算出的键名完全相同，于是 `create` 的原子性直接给出唯一赢家；
    输家不删不建，直接返回 False。

    这块接管标记只挡「握着同一份过期租约的其他人」，所以按
    `takeover-<旧到期>` 命名天然按代际隔离，不会挡住下一代租约的接管。
    它带 `TAKEOVER_TICKET_TTL_SEC` 的有效期：接管者如果崩在「删旧租约」和
    「写新租约」之间，这块标记会过期，后人可以接手，不至于把任务永久锁死。
    过期票据也不删除重写：后来者按确定性的后继键（`.1`、`.2` …）用 create
    重新抢占，避免两个实例互相删掉对方刚创建的票据（2026-12-27 审查 P2-1）。
    """

    name = "backend"

    def __init__(
        self,
        storage: LeaderLeaseStore | None = None,
        *,
        instance_id: str = "",
    ) -> None:
        self.storage = storage if storage is not None else get_leader_lease_store()
        self.instance_id = instance_id or uuid.uuid4().hex

    @staticmethod
    def _key(name: str) -> str:
        return f"{LEASE_PREFIX}/{name}.json"

    @staticmethod
    def _ticket_key(name: str, expires_at: float) -> str:
        """接管权键名：只由「被接管的那份租约」决定，与谁在抢无关。"""
        return f"{LEASE_PREFIX}/{name}.takeover-{int(expires_at * 1000)}.json"

    @staticmethod
    def _broken_ticket_key(name: str) -> str:
        """接管「读不动的租约」用的票据键。

        与按到期时刻算出来的票据**分开**：到期时刻是「这份租约的代际标识」，
        而读不动的租约没有可信的到期时刻，只能用一把固定的键。所有竞争者算出的
        键名相同 → `create` 的原子性照样给出唯一赢家。
        """
        return f"{LEASE_PREFIX}/{name}.takeover-broken.json"

    def _read(self, key: str) -> dict[str, Any] | None:
        """读一份租约。

        返回 `None` = **文件不存在**；抛 `_CorruptLease` = 文件在但读不动。
        这两种情况必须分开：不存在 → 去创建；读不动 → 当成过期租约走接管。

        早先把两者都当成「不存在」，于是写者崩在写文件中途留下的半截 JSON
        让 `create` 永远返回 `False`（文件已存在），`_take_over` 永不进入 ——
        回收站 GC、工作区 GC、导出回收、自动备份全部永久停摆，只有一条 debug 日志。
        """
        try:
            if not self.storage.exists(key):
                return None
            value = self.storage.read(key)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise _CorruptLease(f"{key} 读不动") from exc
        if not isinstance(value, dict):
            raise _CorruptLease(f"{key} 的内容不是一份租约")
        return value

    def _recently_modified(self, key: str) -> bool:
        """这个键刚被改过吗（可能是写者正在发布内容）。

        存储驱动没实现 `modified_at`（或读不到）时按「不新」处理：宁可少一层
        保护，也不能把一份健康的租约当成损坏的。
        """
        try:
            modified = self.storage.modified_at(key)
        except Exception:  # noqa: BLE001 - 读不到时间就当它不新
            return False
        if modified is None:
            return False
        try:
            age = time.time() - modified.timestamp()
        except (AttributeError, OSError, OverflowError, ValueError):
            return False
        return age < LEASE_CORRUPT_GRACE_SEC

    def _claim(self, key: str, now: float, ttl: float) -> bool:
        """原子创建租约；输家返回 False。"""
        try:
            return self.storage.create(
                key, {"holder": self.instance_id, "expiresAt": now + ttl}
            )
        except Exception:  # noqa: BLE001 - 存储不可达时不该让调度器崩掉
            return False

    @staticmethod
    def _ticket_attempt_key(ticket: str, attempt: int) -> str:
        """过期/损坏票据的后继键：票据只创建、不删除，靠下一个键重新原子抢占。"""
        return ticket if attempt == 0 else f"{ticket}.{attempt}"

    def _claim_ticket(self, ticket: str, now: float) -> str | None:
        """抢「接管权」；返回赢到的票据键（失败 `None`）。

        票据只创建、不重写：上一轮票据过期或读不动时，所有竞争者按同一顺序
        找到第一个还没创建的后继键（`.1`、`.2` …）去 `create`，原子性照样
        只给出一个赢家（2026-12-27 审查 P2-1）。返回的是**真正赢到的那个键**
        （可能是后继键），调用方清理时必须删它而不是基础票据键（审查 P3-6）。
        """
        payload = {"holder": self.instance_id, "takenAt": now}
        for attempt in range(_MAX_TICKET_ATTEMPTS):
            key = self._ticket_attempt_key(ticket, attempt)
            try:
                existing = self._read(key)
            except _CorruptLease:
                # 读不动：可能上一位接管者正写到一半。刚改过的先放过；
                # 早已损坏的跳过，换下一个后继键重抢，不删它。
                if self._recently_modified(key):
                    return None
                continue
            except Exception:  # noqa: BLE001
                return None
            if existing is None:
                try:
                    if self.storage.create(key, payload):
                        return key
                except Exception:  # noqa: BLE001 - 抢不到就是没抢到，失败方向是安全
                    return None
                # 别人抢先写了同一个键：回头按它的内容判断是否仍有效。
                try:
                    existing = self._read(key)
                except Exception:  # noqa: BLE001
                    return None
                if existing is None:
                    return None
            try:
                taken_at = float(existing.get("takenAt", 0))
            except (TypeError, ValueError):
                taken_at = 0.0
            if now - taken_at < TAKEOVER_TICKET_TTL_SEC:
                return None
        return None

    def acquire(self, name: str, *, ttl: float = 60.0) -> bool:
        key = self._key(name)
        now = time.time()
        try:
            current = self._read(key)
        except _CorruptLease:
            # 读不动 = 写者崩在「独占创建」与「内容发布」之间留下的半截文件。
            # 当成过期租约走接管；但刚被改过的先放过这一轮（可能正有人在发布）。
            if self._recently_modified(key):
                return False
            return self._take_over(
                key, self._broken_ticket_key(name), now, ttl, only_if_corrupt=True
            )
        if current is None:
            return self._claim(key, now, ttl)
        holder = str(current.get("holder", ""))
        try:
            expires_at = float(current.get("expiresAt", 0))
        except (TypeError, ValueError):
            expires_at = 0.0
        if expires_at > now:
            # 未过期：只有我自己能「续租」。**不要在这里删别人的租约**——
            # 那一句正是上面那段竞态的入口。
            return holder == self.instance_id
        return self._take_over(
            key,
            self._ticket_key(name, expires_at),
            now,
            ttl,
            expected_holder=holder,
            expected_expires_at=expires_at,
        )

    def _take_over(
        self,
        key: str,
        ticket: str,
        now: float,
        ttl: float,
        *,
        only_if_corrupt: bool = False,
        expected_holder: str | None = None,
        expected_expires_at: float | None = None,
    ) -> bool:
        claimed = self._claim_ticket(ticket, now)
        if claimed is None:
            return False
        try:
            return self._finish_take_over(
                key,
                now,
                ttl,
                only_if_corrupt=only_if_corrupt,
                expected_holder=expected_holder,
                expected_expires_at=expected_expires_at,
            )
        finally:
            # 票据是「接管进行中」的互斥标记，不是永久账本：成功或失败都清理
            # 自己赢到的那个键（含 `.1` 后继键）。不清理会让每次接管代际都留下
            # 一个文件（审查 P3-6）。晚到的竞争者即使重新抢到票据，也会在下面的
            # 再次确认里看到新租约（holder/expires 不符）而不会删掉它。
            with suppress(Exception):
                self.storage.remove(claimed)

    def _finish_take_over(
        self,
        key: str,
        now: float,
        ttl: float,
        *,
        only_if_corrupt: bool = False,
        expected_holder: str | None = None,
        expected_expires_at: float | None = None,
    ) -> bool:
        if only_if_corrupt:
            # 重新确认这一行还是「读不动」：抢到票据的这段时间里，可能已经有别人
            # 把它换成了一份正常的租约。那份租约不该被我们删掉 —— 删了它，它的
            # 持有者还以为自己是 leader，我们又建一份，两个 leader 同时跑不可逆的活。
            try:
                self._read(key)
            except _CorruptLease:
                pass
            else:
                return False
        else:
            # 重新确认这一行还是我们刚才读到的那份过期租约：拿票据期间它可能
            # 已被别人接管，或旧持有者释放后又被重新 create。无校验的 remove(key)
            # 会把新 leader 的租约删掉，两个实例就都以为自己是 leader（P2-1）。
            try:
                latest = self._read(key)
            except _CorruptLease:
                return False
            if not isinstance(latest, dict):
                return False
            try:
                latest_expires = float(latest.get("expiresAt", 0))
            except (TypeError, ValueError):
                return False
            if (
                str(latest.get("holder", "")) != (expected_holder or "")
                or latest_expires != expected_expires_at
                or latest_expires > now
            ):
                return False
        # 到此为止我是唯一有权清理这份过期租约的实例（票据在 _take_over 的
        # finally 里统一清理，不再只删基础票据键）
        try:
            self.storage.remove(key)
        except Exception:  # noqa: BLE001 - 删不掉就抢不到，失败方向是安全
            return False
        # 清掉之后、重建之前有第三个实例用普通 create 抢到了（那是一次合法的原子
        # 领取）；我们的 create 会失败并返回 False，不会覆盖新租约。
        return self._claim(key, now, ttl)

    def release(self, name: str) -> None:
        key = self._key(name)
        try:
            current = self._read(key)
        except _CorruptLease:
            # 读不动就不知道是不是我写的那份：不删（接管路径会收拾它）。
            return
        except Exception:  # noqa: BLE001
            return
        if current is None or str(current.get("holder", "")) != self.instance_id:
            return
        try:
            expires_at = float(current.get("expiresAt", 0))
        except (TypeError, ValueError):
            expires_at = 0.0
        now = time.time()
        if expires_at <= now:
            # 已过期交给接管流程（票据串行），不在这里删：与接管者删除/重建
            # 交错时可能把别人刚写的新租约删掉。
            return
        # 先抢「这一代租约」的接管票据再删：任何接管同一份过期租约的实例都必须
        # 先赢下同一个票据键，所以「再次确认仍是我的租约 → 删除」期间不会有接管
        # 插入（审查 P2-11）。抢不到 = 有人正在接管，交给对方，不碰租约。
        ticket = self._claim_ticket(self._ticket_key(name, expires_at), now)
        if ticket is None:
            return
        try:
            try:
                latest = self._read(key)
            except Exception:  # noqa: BLE001
                return
            if not isinstance(latest, dict):
                return
            if str(latest.get("holder", "")) != self.instance_id:
                return
            try:
                latest_expires = float(latest.get("expiresAt", 0))
            except (TypeError, ValueError):
                return
            # 拿票据期间跨过到期时刻：交给接管流程，不能在这里删
            if latest_expires != expires_at or latest_expires <= time.time():
                return
            try:
                self.storage.remove(key)
            except Exception:  # noqa: BLE001 - TTL 兜底，不释放也只是多等一轮
                return
        finally:
            # 归还自己赢到的票据键：释放动作已完成（或已放弃），不能再挡着
            # 租约过期后的正常接管。
            with suppress(Exception):
                self.storage.remove(ticket)


@lru_cache(maxsize=1)
def get_leader_elector() -> LeaderElector:
    mode = settings.leader_elector.strip().lower()
    if mode == LocalLeaderElector.name:
        return LocalLeaderElector()
    if mode == BackendLeaderElector.name:
        return BackendLeaderElector()
    # 正常走不到这里：`Settings` 的 `leader_elector` 校验器在配置加载期就拒掉了
    # 其它取值。留这一句是给「绕过 Settings 直接改 settings 字段」的测试与脚本
    # 兜底——它抛的是同一个意思，但**不该**再是生产里的第一现场。
    raise RuntimeError(
        f"LEADER_ELECTOR 只能是 local 或 backend，收到 {mode!r}；"
        "多实例部署必须用 backend，否则 GC 会各跑一份"
    )


def reset_leader_elector() -> None:
    """仅测试用：清空按配置缓存的选主器。"""
    get_leader_elector.cache_clear()
