"""导出领域服务：业务规则都在这里，路由只做协议转换。

约定：一个 service 方法 = 一次事务提交（`await self.session.commit()`）。

## 开箱可用的横向能力（直接 import，不要自己 new）

| 能力 | 入口 | 注意 |
|---|---|---|
| 缓存 | `from infra import get_cache` | 只放可丢失的数据（限流计数、热点只读） |
| 出站 HTTP | `from infra.http import get_http, fetch_bytes` | 过 SSRF 校验、限大小、只重试幂等码 |
| 队列 | `from infra import get_queue` + `Job(name=..., payload=...)` | 只拿协议，换驱动业务不改 |
| 可靠事件 | `from db.outbox import record` | **与业务行同一次 commit**，不要单独提交 |
| 限流 | 路由上 `Depends(rate_limit("export.create", limit=30))` | 只在显式挂载的接口生效 |
| 功能开关 | `from core.flags import is_on` | 名字用 `领域.动作`，doctor 会列出全部 |
| 指标 | `from core.metrics import METRICS` | 导入期声明一次；标签只用低基数字段 |
| 上下文 | `from core.context import get_current_user, get_request_id` | 日志已自动带 request id |

## 这个模块特有的三处坑

1. **入队必须在 `commit()` 之后**。先入队后提交时，worker 可能在行还没落库的
   瞬间取到 job，查不到记录就直接丢掉——症状是「有时候导出永远 queued」。
2. **判重不要用 SQL 比较 JSON 列**。sqlite 把 JSON 存成 TEXT，`params = :p` 比的是
   文本，键顺序一变就不相等；postgres 的 `jsonb` 又按结构比。同一个判断在两种
   库上结果不同，只能把「进行中的那几行」拉回来在 Python 里比。
3. **下载只认 `object_key`，不认 `status`**。产物可能被运维手动删掉，
   行还停在 `succeeded`——`local_path()` 拿到路径后要再 `exists()` 一次。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, cast

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core import audit
from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import NotFound
from core.logging import get_logger
from core.response import Page, PageParams
from core.serving import Served
from db.base import utcnow
from db.repository import BaseRepository
from infra import get_queue, get_storage
from infra.queue.base import Job
from modules.export.enums import ACTIVE_STATUSES, ExportStatus
from modules.export.errors import ExportBusy, ExportGone, ExportNotReady
from modules.export.models import Export
from modules.export.schema import CreateExportIn, ExportDetailOut, ExportOut
from modules.export.sources import normalize_params, params_digest, resolve_source

logger = get_logger(__name__)

#: 单次 job 的上限（秒）。必须小于 `export_stale_after_sec`，
#: 否则「还在跑」会被周期任务判成「卡死」。
BUILD_TIMEOUT_SEC = 600.0




class ExportService:
    def __init__(self, session: AsyncSession, repo: BaseRepository[Export]) -> None:
        self.session = session
        self.repo = repo
        self.settings = get_settings()

    # ------------------------------------------------------------------ #
    # 读
    # ------------------------------------------------------------------ #
    async def list_items(
        self,
        actor: CurrentUser,
        page: PageParams,
        *,
        status: str | None = None,
        data_source: str | None = None,
    ) -> Page[ExportOut]:
        stmt = select(Export).where(Export.requested_by == actor.id)
        if status:
            stmt = stmt.where(Export.status == status)
        if data_source:
            stmt = stmt.where(Export.data_source == data_source)
        # 排序键以主键收尾：同一毫秒的两行在翻页边界上顺序不定
        stmt = stmt.order_by(Export.created_at.desc(), Export.id.desc())

        rows, total = await self.repo.paginate(stmt, page)
        return Page.create([ExportOut.model_validate(row) for row in rows], total, page)

    async def detail(self, actor: CurrentUser, export_id: str) -> ExportDetailOut:
        record = await self._get_owned(actor, export_id)
        out = ExportDetailOut.model_validate(record)
        out.downloadable = record.status == ExportStatus.SUCCEEDED.value and bool(
            record.object_key
        )
        return out

    async def download(self, actor: CurrentUser, export_id: str) -> Served:
        record = await self._get_owned(actor, export_id)
        if record.status == ExportStatus.EXPIRED.value:
            raise ExportGone()
        if record.status != ExportStatus.SUCCEEDED.value or not record.object_key:
            raise ExportNotReady()

        key = record.object_key
        storage = get_storage()
        path = storage.local_path(key)
        if path is not None and not path.exists():
            # 行说成功了、文件没了：运维清过目录，或换了驱动没迁移。
            # 告诉用户「重新导一次」，不要 500。
            logger.warning("导出产物丢失 id=%s key=%s", record.id, key)
            raise ExportGone()

        filename = f"{record.data_source}-{record.id}.csv"
        await self._audit(
            "export.download",
            actor_id=actor.id,
            target_type="export",
            target_id=record.id,
            detail={"data_source": record.data_source, "row_count": record.row_count},
        )
        if path is not None:
            return Served(path=path, mime="text/csv", filename=filename)
        url = await storage.presigned_download_url(
            key, expires_in=300, filename=filename
        )
        return Served(url=url, mime="text/csv", filename=filename)

    # ------------------------------------------------------------------ #
    # 写
    # ------------------------------------------------------------------ #
    async def create(self, actor: CurrentUser, payload: CreateExportIn) -> ExportOut:
        # 字段注解是 `ExportSource`，运行时就是枚举实例——`.value` 有类型检查兜底，
        # `str()` 只是把「本该被 mypy 抓到的拼写错误」拖到运行期才发现。
        source_name = payload.data_source.value
        # 权限与「源是否存在」一起判：不存在是 400（客户端传错），没权限是 403
        resolve_source(source_name, actor)
        params = normalize_params(payload.params.model_dump(exclude_none=True))

        await self._reject_duplicate(actor.id, source_name, params)

        record = Export(
            data_source=source_name,
            params=params,
            params_digest=params_digest(params),
            status=ExportStatus.QUEUED.value,
            requested_by=actor.id,
        )
        self.session.add(record)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            # 并发同参数：应用层查重两边都过了，部分唯一索引只放行一个。
            await self.session.rollback()
            raise ExportBusy("相同筛选条件的导出正在进行，请稍候查看结果") from exc
        await self.session.refresh(record)

        try:
            await get_queue().enqueue(
                Job(
                    name="export.build",
                    payload={"id": record.id},
                    max_attempts=1,
                    idempotency_key=f"export:{record.id}",
                    timeout_sec=BUILD_TIMEOUT_SEC,
                )
            )
        except Exception as exc:  # noqa: BLE001
            # 行已落库但活没排上：不置失败的话它会永远 queued，
            # 用户看到「排队中」直到天荒地老，而日志里什么都没有。
            record.status = ExportStatus.FAILED.value
            record.error = "任务入队失败，请重新导出"
            await self.session.commit()
            logger.exception("导出入队失败 id=%s", record.id)
            raise ExportBusy("导出服务暂时不可用，请稍后重试") from exc

        await self._audit(
            "export.create",
            actor_id=actor.id,
            target_type="export",
            target_id=record.id,
            detail={"data_source": source_name, "params": params},
        )
        logger.info(
            "导出已受理 id=%s source=%s actor=%s", record.id, source_name, actor.id
        )
        return ExportOut.model_validate(record)

    async def delete(self, actor: CurrentUser, export_id: str) -> None:
        record = await self._get_owned(actor, export_id)
        if record.status == ExportStatus.RUNNING.value:
            # 正在写 CSV：删了会让 worker 的 UPDATE 打到不存在的行上
            raise ExportBusy("导出正在生成，请等它完成后再删除")

        object_key = record.object_key
        source = record.data_source
        if object_key:
            try:
                await get_storage().delete(object_key)
            except Exception:  # noqa: BLE001
                # 字节删不掉不该阻止删记录：留下的是孤儿文件，
                # 比「用户永远删不掉一条记录」好
                logger.warning("导出产物删除失败 key=%s", object_key)

        await self.repo.delete(record)
        await self.session.commit()
        await self._audit(
            "export.delete",
            actor_id=actor.id,
            target_type="export",
            target_id=export_id,
            detail={"data_source": source},
        )

    async def _audit(self, action: str, **kwargs: Any) -> None:
        """记一条审计：**失败绝不影响业务结果**。

        `core.audit.record` 自己已经吞掉 sink 的异常（见 `core/audit.py` 的
        硬规则 1），这里再包一层是第二道防线：审计是**旁路**，不能因为它抛了
        就把一个**已经落库、已经排上队列**的导出变成 500 —— 用户以为失败而重试，
        于是多出一条重复的导出记录（`_reject_duplicate` 只拦 ACTIVE 状态，
        失败态不拦）。

        完整 traceback 只进日志：审计写失败本身也要能查。
        """
        try:
            await audit.record(action, **kwargs)
        except Exception:  # noqa: BLE001 - 审计是旁路，不能拖垮业务
            logger.exception("导出审计写入失败 action=%s", action)

    # ------------------------------------------------------------------ #
    # 运维（周期任务调用）
    # ------------------------------------------------------------------ #
    async def reclaim_expired(self, *, limit: int = 200) -> dict[str, int]:
        """回收到期产物：删字节、状态转 expired、记录保留。"""
        now = utcnow()
        stmt = (
            select(Export)
            .where(
                Export.status == ExportStatus.SUCCEEDED.value,
                Export.expires_at.is_not(None),
                Export.expires_at < now,
            )
            .order_by(Export.expires_at.asc())
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).scalars().all()

        reclaimed = 0
        failed = 0
        for row in rows:
            if row.object_key:
                try:
                    await get_storage().delete(row.object_key)
                except Exception:  # noqa: BLE001
                    # 删不掉就下轮再试：状态不改，下一条继续
                    failed += 1
                    logger.warning("回收导出产物失败 id=%s", row.id)
                    continue
            row.status = ExportStatus.EXPIRED.value
            row.object_key = None
            reclaimed += 1

        if reclaimed or failed:
            await self._audit(
                "export.reclaim",
                actor_id=None,
                target_type="export",
                detail={"reclaimed": reclaimed, "failed": failed},
            )
            await self.session.commit()
        return {"scanned": len(rows), "reclaimed": reclaimed, "failed": failed}

    async def fail_stale(self, *, older_than_sec: int) -> int:
        """把「卡住」的导出置失败。

        进程内队列重启即丢，`queued` / `running` 会永远挂在列表上转圈。
        这条兜底让用户至少能看到一个明确的失败，而不是无限等待。

        ## 判据按状态分两支

        - `queued` 看**创建时间**：排太久了没人接手；
        - `running` 看**开始时间**（`started_at`，worker 接手时写的）：跑太久了
          没结束。

        原来两种状态都看创建时间，于是「一小时前创建、刚被 worker 接手的导出」
        会被当成卡死置成 failed，随后 worker 干完又写 succeeded —— 用户先看到
        「失败」、再看到「成功」，而产物其实早就好了。worker 的 `started_at` 在
        `running` 缺失时（刚接手还没写）回落到创建时间，不给那种行留缺口。
        """
        cutoff = utcnow() - timedelta(seconds=older_than_sec)
        # 状态谓词必须在 UPDATE 里再判一次：从「读出来」到「写回去」之间，
        # worker 可能刚好干完并提交 succeeded。只按读到的行写回，会把已成功的
        # 导出改回 failed（用户先看到成功、再看到失败，产物却还在）。
        stmt = (
            update(Export)
            .where(
                or_(
                    and_(
                        Export.status == ExportStatus.QUEUED.value,
                        Export.created_at < cutoff,
                    ),
                    and_(
                        Export.status == ExportStatus.RUNNING.value,
                        func.coalesce(Export.started_at, Export.created_at) < cutoff,
                    ),
                )
            )
            .values(
                status=ExportStatus.FAILED.value,
                error="导出超时未完成，请重新导出",
            )
        )
        result = await self.session.execute(stmt)
        count = cast(CursorResult[Any], result).rowcount or 0
        if count > 0:
            await self.session.commit()
            logger.warning("有 %d 条导出超时被置失败", count)
        return count

    # ------------------------------------------------------------------ #
    # 内部
    # ------------------------------------------------------------------ #
    async def _get_owned(self, actor: CurrentUser, export_id: str) -> Export:
        record = await self.repo.get(export_id)
        # 别人的导出一律 404，不用 403：403 等于告诉对方「这条 id 是真的」
        if record is None or record.requested_by != actor.id:
            raise NotFound("导出记录不存在")
        return record

    async def _reject_duplicate(
        self, actor_id: str, source_name: str, params: dict[str, Any]
    ) -> None:
        """同一个用户对同一份数据只允许一份在跑。

        为什么把「进行中的那几行」拉回 Python 比：SQL 里 `params = :p` 在
        sqlite（TEXT 比较，键序敏感）和 postgres（jsonb 结构比较）结果不一致，
        同一个判断在两种库上会给不同答案。进行中的行最多几条，成本可以忽略。
        """
        stmt = select(Export).where(
            Export.requested_by == actor_id,
            Export.data_source == source_name,
            Export.status.in_(ACTIVE_STATUSES),
        )
        active = (await self.session.execute(stmt)).scalars().all()
        for row in active:
            if dict(row.params or {}) == params:
                raise ExportBusy()


__all__ = ["BUILD_TIMEOUT_SEC", "ExportService"]
