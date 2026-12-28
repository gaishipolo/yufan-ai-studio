"""集群选主与调度门控：不可逆任务不能靠「注释里写了要小心」来保证。

`BackendLeaderElector` 用归档存储的 `create()` 条件写抢租约，这里用内存假驱动
验证「同一时刻只有一个赢家 / 过期可接管 / 只释放自己的租约」，并验证调度器
在抢不到租约时确实跳过任务。
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import time
from datetime import UTC, datetime
from typing import Any

import pytest

from core.config import settings
from core.coordination import (
    BackendLeaderElector,
    LocalLeaderElector,
    get_leader_elector,
    reset_leader_elector,
)
from core.scheduler import PeriodicJob, Scheduler


class _MemoryLeaseStorage:
    """只实现选主需要的四个方法；`create` 用 dict 的 O_EXCL 语义。"""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def exists(self, key: str) -> bool:
        return key in self.data

    def read(self, key: str) -> Any:
        if key not in self.data:
            raise FileNotFoundError(key)
        return copy.deepcopy(self.data[key])

    def create(self, key: str, value: Any) -> bool:
        if key in self.data:
            return False
        self.data[key] = copy.deepcopy(value)
        return True

    def remove(self, key: str) -> None:
        self.data.pop(key, None)


def test_two_instances_only_one_wins() -> None:
    storage = _MemoryLeaseStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert first.acquire("asset.gc") is True
    assert second.acquire("asset.gc") is False
    # 同一个实例续租不算抢别人的
    assert first.acquire("asset.gc") is True


def test_expired_lease_can_be_taken_over() -> None:
    storage = _MemoryLeaseStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data["system/leases/asset.gc.json"]["expiresAt"] = 0
    assert second.acquire("asset.gc") is True
    assert storage.data["system/leases/asset.gc.json"]["holder"] == "b"


def test_release_only_removes_own_lease() -> None:
    storage = _MemoryLeaseStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert first.acquire("asset.gc") is True
    second.release("asset.gc")
    assert storage.exists("system/leases/asset.gc.json")
    first.release("asset.gc")
    assert not storage.exists("system/leases/asset.gc.json")


def test_local_elector_always_acquires() -> None:
    assert LocalLeaderElector().acquire("anything") is True


def test_unknown_elector_mode_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "leader_elector", "bogus")
    reset_leader_elector()
    try:
        with pytest.raises(RuntimeError, match="LEADER_ELECTOR"):
            get_leader_elector()
    finally:
        reset_leader_elector()


class _NoLeader:
    def acquire(self, name: str, *, ttl: float = 60.0) -> bool:
        return False

    def release(self, name: str) -> None:
        return None


class _YesLeader(_NoLeader):
    def acquire(self, name: str, *, ttl: float = 60.0) -> bool:
        return True


def _job(leader_only: bool, calls: list[int]) -> PeriodicJob:
    async def handler() -> None:
        calls.append(1)

    return PeriodicJob(
        name="asset.gc", every=60.0, handler=handler, immediate=True, leader_only=leader_only
    )


def test_scheduler_skips_leader_only_job_without_lease() -> None:
    calls: list[int] = []
    scheduler = Scheduler(jobs=[_job(True, calls)], elector=_NoLeader())  # type: ignore[arg-type]
    assert asyncio.run(scheduler.run_once(0.0)) == []
    assert calls == []


def test_scheduler_runs_leader_only_job_with_lease() -> None:
    calls: list[int] = []
    scheduler = Scheduler(jobs=[_job(True, calls)], elector=_YesLeader())  # type: ignore[arg-type]
    assert asyncio.run(scheduler.run_once(0.0)) == ["asset.gc"]
    assert calls == [1]


def test_scheduler_leaves_plain_jobs_alone() -> None:
    calls: list[int] = []
    scheduler = Scheduler(jobs=[_job(False, calls)], elector=_NoLeader())  # type: ignore[arg-type]
    assert asyncio.run(scheduler.run_once(0.0)) == ["asset.gc"]
    assert calls == [1]


class _RacyStorage(_MemoryLeaseStorage):
    """能把同一份「过期租约」同时喂给多个实例：这正是竞态的交织点。

    真实事故里，A、B 都是先读到过期租约、再去删和建。串行调用两个 `acquire`
    复现不出来（后一个会读到前一个刚写的新租约），所以这里把读结果预置成快照。
    """

    def __init__(self) -> None:
        super().__init__()
        self.stale: list[Any] = []

    def prime(self, key: str, count: int) -> None:
        for _ in range(count):
            self.stale.append(copy.deepcopy(self.data[key]))

    def read(self, key: str) -> Any:
        if self.stale:
            return self.stale.pop(0)
        return super().read(key)


class _KeyedRacyStorage(_MemoryLeaseStorage):
    """按 key 存放「旧的读结果快照」，用于复现跨多个键的交织。"""

    def __init__(self) -> None:
        super().__init__()
        self.stale: dict[str, list[Any]] = {}

    def prime(self, key: str, value: Any, count: int = 1) -> None:
        self.stale.setdefault(key, []).extend(copy.deepcopy(value) for _ in range(count))

    def read(self, key: str) -> Any:
        queued = self.stale.get(key)
        if queued:
            return queued.pop(0)
        return super().read(key)


LEASE_KEY = "system/leases/asset.gc.json"


def test_two_instances_taking_over_an_expired_lease_only_one_wins() -> None:
    """接管过期租约必须是单赢家。

    原来的实现是「读到过期 → 删掉 → 重建」，删除不是原子的：
    B 先删后建拿到租约，A 再删就把 B 刚写的那份删了、然后自己建成功——
    两个实例都认为自己是 leader，一起跑不可逆任务。这条用例就是那个交织。
    """
    storage = _RacyStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data[LEASE_KEY]["expiresAt"] = 0
    # 两边都先读到这份过期租约
    storage.prime(LEASE_KEY, 2)

    winners = [first.acquire("asset.gc"), second.acquire("asset.gc")]
    assert winners.count(True) == 1, f"接管出现了 {winners.count(True)} 个赢家"
    # 而且文件里那个人，必须就是自称赢了的那个
    assert storage.data[LEASE_KEY]["holder"] == ("a" if winners[0] else "b")


def test_late_contender_with_a_stale_read_cannot_steal_the_new_lease() -> None:
    """晚到的竞争者可能还握着一份很旧的读结果，它不能把新租约删掉。"""
    storage = _RacyStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data[LEASE_KEY]["expiresAt"] = 0
    expired = copy.deepcopy(storage.data[LEASE_KEY])

    assert BackendLeaderElector(storage=storage, instance_id="b").acquire("asset.gc") is True
    # c 拿着过期快照来抢：必须失败，且不能删掉 b 刚写下的租约
    storage.stale.append(expired)
    assert BackendLeaderElector(storage=storage, instance_id="c").acquire("asset.gc") is False
    assert storage.data[LEASE_KEY]["holder"] == "b"


def test_a_crashed_takeover_does_not_lock_the_task_forever() -> None:
    """接管者崩在「删旧租约」和「写新租约」之间：标记过期后必须能被接手。

    没有这条兜底，一块永远不会过期的接管标记会把「每天跑一次的 GC」
    永久锁死，而且症状是「什么都没发生」。
    """
    storage = _RacyStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data[LEASE_KEY]["expiresAt"] = 0
    # 模拟幽灵接管：标记写下了、旧租约没删、人崩了
    storage.data[BackendLeaderElector._ticket_key("asset.gc", 0.0)] = {
        "holder": "ghost",
        "takenAt": 0.0,
    }
    assert BackendLeaderElector(storage=storage, instance_id="b").acquire("asset.gc") is True
    assert storage.data[LEASE_KEY]["holder"] == "b"


def test_a_live_takeover_ticket_blocks_a_second_winner() -> None:
    """接管标记还在有效期内时，第二个人必须被挡住（这是单赢家的全部机制）。"""
    storage = _RacyStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data[LEASE_KEY]["expiresAt"] = 0
    ticket = BackendLeaderElector._ticket_key("asset.gc", 0.0)
    storage.data[ticket] = {"holder": "a", "takenAt": 9e9}  # 有效期还没过

    assert BackendLeaderElector(storage=storage, instance_id="b").acquire("asset.gc") is False
    assert storage.data[LEASE_KEY]["expiresAt"] == 0  # 旧租约没被动过


def test_expired_takeover_ticket_race_still_yields_one_leader() -> None:
    """过期接管票据的「删后重抢」不能造出两个接管者（2026-12-27 审查 P2-1）。

    上一轮接管票据过期后，A、B 都读到同一份过期票据：旧实现各自 remove+create，
    B 能删掉 A 刚建的票据并也拿到接管权，随后 B 的 remove(key) 再删掉 A 的新租约，
    两个实例都 acquire 成功。票据只能靠原子 create 抢占，不能靠删除重写。
    """
    storage = _KeyedRacyStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data[LEASE_KEY]["expiresAt"] = 0.0
    expired_lease = copy.deepcopy(storage.data[LEASE_KEY])
    base_ticket = BackendLeaderElector._ticket_key("asset.gc", 0.0)
    expired_ticket = {"holder": "ghost", "takenAt": 0.0}
    storage.data[base_ticket] = copy.deepcopy(expired_ticket)
    # A 先跑完；B 拿着「过期租约 + 过期票据」的旧快照进入接管。
    storage.prime(LEASE_KEY, expired_lease, 2)
    storage.prime(base_ticket, expired_ticket, 2)

    winners = [first.acquire("asset.gc"), second.acquire("asset.gc")]
    assert winners.count(True) == 1, f"接管出现了 {winners.count(True)} 个赢家"
    assert storage.data[LEASE_KEY]["holder"] == ("a" if winners[0] else "b")


def test_a_stale_expired_read_cannot_replace_a_newer_healthy_lease() -> None:
    """拿旧过期快照接管时，不能无校验 remove(key) 删掉别人刚建好的租约。"""
    storage = _KeyedRacyStorage()
    holder = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert holder.acquire("asset.gc", ttl=60.0) is True
    storage.prime(LEASE_KEY, {"holder": "ghost", "expiresAt": 0.0})

    late = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    assert late.acquire("asset.gc") is False
    assert storage.data[LEASE_KEY]["holder"] == "b"


def test_corrupted_s3_lease_is_taken_over_instead_of_wedging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S3 归档里的坏租约被驱动包成 UpstreamError 时，选主器仍须能当作坏租约接管。"""
    import io

    from infra.archive import _ArchiveLeaseStore
    from infra.archive.s3 import ArchiveS3Settings, S3ArchiveStorage

    class _FakeS3:
        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}

        def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
            if Key not in self.objects:
                raise FileNotFoundError(Key)
            return {"ContentLength": len(self.objects[Key]), "LastModified": None}

        def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
            return {"Body": io.BytesIO(self.objects[Key])}

        def put_object(
            self, *, Bucket: str, Key: str, Body: bytes, **kwargs: Any
        ) -> None:
            self.objects[Key] = Body

        def delete_object(self, *, Bucket: str, Key: str) -> None:
            self.objects.pop(Key, None)

    fake = _FakeS3()
    monkeypatch.setattr("infra.archive.s3.s3_client", lambda *a, **k: fake)
    settings = ArchiveS3Settings(
        endpoint="http://127.0.0.1:9000",
        access_key="key",
        secret_key="secret",
        use_ssl=False,
        bucket_mode="separate",
        archive_bucket="arc",
    )
    storage = S3ArchiveStorage(settings=settings)
    key = storage._key(LEASE_KEY)
    fake.objects[key] = b'{"holder": "a", "expiresAt"'
    monkeypatch.setattr("infra.archive.get_archive_storage", lambda: storage)

    elector = BackendLeaderElector(
        storage=_ArchiveLeaseStore(),  # type: ignore[arg-type]
        instance_id="b",
    )
    assert elector.acquire("asset.gc") is True
    assert json.loads(fake.objects[key].decode("utf-8"))["holder"] == "b"


class _TimedStorage(_MemoryLeaseStorage):
    """能报修改时间的假驱动（用来模拟「这份文件刚被改过」）。"""

    def __init__(self, modified_at: float | None = None) -> None:
        super().__init__()
        self.modified = modified_at

    def modified_at(self, key: str) -> Any:
        if self.modified is None:
            return None
        return datetime.fromtimestamp(self.modified, UTC)


def test_a_corrupted_lease_can_be_taken_over() -> None:
    """租约文件读不动（写者崩在写文件中途）→ 必须能接管，不能永远 False。

    早先的实现把「读不动」与「不存在」都当成「不存在」→ `create` 因文件已
    存在永远返回 False → 接管路径进不去 → 回收站 GC、工作区 GC、导出回收、
    自动备份全部永久停摆，只有一条 debug 日志。
    """
    storage = _MemoryLeaseStorage()
    storage.data[LEASE_KEY] = '{"holder": "a", "expiresAt"'  # 半截 JSON
    elector = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]

    assert elector.acquire("asset.gc") is True
    assert storage.data[LEASE_KEY]["holder"] == "b"


def test_a_freshly_modified_corrupted_lease_is_left_alone() -> None:
    """刚被改过的损坏租约先不接管：它可能正有人在发布内容。

    独占创建与内容发布之间有一个极短的窗口，读者会看到**空文件**。抢走一个
    正在发布的租约 = 两个实例同时当 leader，一起跑不可逆的删除。
    """
    storage = _TimedStorage(modified_at=time.time())
    storage.data[LEASE_KEY] = "{"
    elector = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]

    assert elector.acquire("asset.gc") is False
    assert storage.data[LEASE_KEY] == "{", "一个可能正在发布的租约被抢走了"


def test_the_grace_period_boundary_is_where_it_says() -> None:
    """宽限期的边界要钉住：刚改过的放过，老的接管。

    宽限期拿「**写者**的文件系统时钟」比「**读者**的墙钟」——写者时钟慢几秒
    是常见情况（集群里各实例的墙钟本来就可能差几秒），所以边界附近的行为
    必须明确：差几秒 → 放过；超过宽限期 → 接管。
    """
    fresh = _TimedStorage(modified_at=time.time() - 5)
    fresh.data[LEASE_KEY] = "{"
    assert BackendLeaderElector(storage=fresh, instance_id="b").acquire("asset.gc") is False
    assert fresh.data[LEASE_KEY] == "{", "刚改过的损坏租约被抢走了"

    old = _TimedStorage(modified_at=time.time() - 31)
    old.data[LEASE_KEY] = "{"
    assert BackendLeaderElector(storage=old, instance_id="b").acquire("asset.gc") is True
    assert old.data[LEASE_KEY]["holder"] == "b"


def test_a_corrupted_takeover_ticket_does_not_lock_the_task_forever() -> None:
    """接管标记读不动（上一位接管者崩在写标记的路上）→ 不能永久挡住接管。"""
    storage = _MemoryLeaseStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=0.001) is True
    storage.data[LEASE_KEY]["expiresAt"] = 0
    storage.data[BackendLeaderElector._ticket_key("asset.gc", 0.0)] = "{半截"

    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert second.acquire("asset.gc") is True
    assert storage.data[LEASE_KEY]["holder"] == "b"


def test_a_corrupted_lease_self_heals_on_the_real_file_driver(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同样的自愈要在**真的本地驱动**上成立。

    内存假驱动验的是逻辑；这条验的是「真有一个半截 JSON 躺在租约文件里」时，
    另一个实例能不能把它接管过去 —— 落盘、`os.replace` 发布、`O_EXCL` 独占
    这些只有真驱动才走得到。
    """
    from infra.archive.local import LocalArchiveStorage, get_archive_settings

    monkeypatch.setattr(get_archive_settings(), "root", str(tmp_path))
    storage = LocalArchiveStorage()

    lease = tmp_path / "system/leases/asset.gc.json"
    lease.parent.mkdir(parents=True, exist_ok=True)
    lease.write_text('{"holder": "a", "expiresAt"', encoding="utf-8")  # 半截 JSON
    # 看起来「不是刚改过」：宽限期只放过最近 30 秒内的文件
    old = time.time() - 120
    os.utime(lease, (old, old))

    elector = BackendLeaderElector(storage=storage, instance_id="b")
    assert elector.acquire("asset.gc") is True
    assert json.loads(lease.read_text(encoding="utf-8"))["holder"] == "b"


def test_release_does_not_delete_a_lease_it_cannot_read() -> None:
    """租约读不动时不能删：不知道是不是自己的，删了可能把别人的租约拆掉。"""
    storage = _MemoryLeaseStorage()
    storage.data[LEASE_KEY] = "{半截"
    BackendLeaderElector(storage=storage, instance_id="b").release("asset.gc")
    assert storage.data[LEASE_KEY] == "{半截"


def test_a_stale_corrupt_read_cannot_delete_a_healthy_lease() -> None:
    """拿着旧的「损坏租约」读结果，不能删掉后来人写好的正常租约。

    删了它，它的持有者还以为自己是 leader，我们又建一份 —— 两个 leader 同时跑
    不可逆的删除。接管前必须重新确认这一行还是「读不动」。
    """
    storage = _RacyStorage()
    storage.data[LEASE_KEY] = "{半截"
    # B 先接管：租约变回健康的
    assert BackendLeaderElector(storage=storage, instance_id="b").acquire("asset.gc") is True
    assert storage.data[LEASE_KEY]["holder"] == "b"
    # B 的接管票据已经过期（模拟很久之后又有实例撞上损坏读结果）
    storage.data[BackendLeaderElector._broken_ticket_key("asset.gc")] = {
        "holder": "b",
        "takenAt": 0.0,
    }
    # A 握着一份旧的「损坏」读结果（prime 复制的是**当时**的数据，所以直接压入）
    storage.stale.append("{半截")

    assert BackendLeaderElector(storage=storage, instance_id="a").acquire("asset.gc") is False
    assert storage.data[LEASE_KEY]["holder"] == "b", "A 把 B 的正常租约删了"
