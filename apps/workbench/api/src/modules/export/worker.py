"""导出任务处理器：把一条 queued 记录变成一份 CSV。

## 状态机

    queued ──(领取)──> running ──(写盘成功)──> succeeded ──(到期)──> expired
                          └──(异常)──> failed

## 三条约定

1. **幂等**：只有 `queued` 的记录能被领取（条件 UPDATE）；领取后若记录已被
   删除或被巡检判超时，写回同样带 `status='running'` 谓词并丢弃产物。
   进程内队列重启会丢 job，但 db 驱动的 job 可能被重投；重复执行时第二遍必须
   什么都不做。
2. **失败不重试**。`max_attempts=1` + 这里把异常吞掉置 `failed`：导出是用户
   主动点的操作，失败了让他再点一次，比在数据源故障时反复打库更合理。
   真要重试，用户点第二次会新建一条（参数判重只在 `queued`/`running` 时生效）。
3. **行数上限写进 SQL**，不是 `rows[:limit]`。数据源自己负责 `LIMIT` 下推，
   否则「限 10 万行」等于先把 500 万行读进内存再切。取 `limit+1` 行判断是否
   被截断；超限明确失败（413），不给一份少了尾巴却看不出问题的文件。
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult

from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import BadRequest, Forbidden, UpstreamError
from core.logging import get_logger
from core.metrics import METRICS
from core.ports.permission_directory import (
    get_permission_directory,
    has_permission_directory,
)
from db.base import utcnow
from db.repository import BaseRepository
from db.session import get_session_factory
from infra import get_storage
from infra.queue.base import Job
from modules.export.enums import ACTIVE_STATUSES, ExportStatus
from modules.export.errors import ExportTooLarge
from modules.export.models import Export
from modules.export.sources import (
    lookup_source,
    new_csv_writer,
    render_csv_to_path,
    resolve_source,
    write_csv_row,
)
from workers import register_handler

logger = get_logger(__name__)

#: 异常类型 → 面向用户的中文原因。
#:
#: 对外字段（`ExportOut.error`）**不能写原始异常**：`str(exc)` 里可能带内部文件
#: 路径、SQL 片段、数据库连接串、上游依赖地址，等于给前端开了一条信息泄露通道；
#: 同一模块的其它两处错误都写的用户文案（`service.py` 的「任务入队失败，请重新
#: 导出」「导出超时未完成，请重新导出」），只有 worker 这一处是原始异常——口径不一
#: 致。完整 traceback 只进日志（`logger.exception`），对外只留一句看得懂的话。
_ERROR_HINTS: tuple[tuple[type[Exception], str], ...] = (
    (Forbidden, "没有导出该数据的权限，请联系管理员"),
    (BadRequest, "导出参数不合法，请调整后重试"),
    (UpstreamError, "上游服务异常，请稍后重试"),
    (TimeoutError, "数据源查询超时，请缩小筛选范围后重试"),
    (ExportTooLarge, "导出内容过大，请缩小筛选范围后重试"),
)

#: 兜底文案：不能出现异常类型名、路径或连接串
_GENERIC_ERROR = "导出失败，请稍后重试；若持续失败请联系管理员"


def _user_error(exc: Exception) -> str:
    """把异常翻译成一句可以给用户看的话。"""
    for exc_type, message in _ERROR_HINTS:
        if isinstance(exc, exc_type):
            return message
    return _GENERIC_ERROR

# 导入期声明一次。标签只用低基数字段：outcome 是枚举，data_source 是有限集合。
BUILD_TOTAL = METRICS.counter(
    "export_build_total", "导出生成次数", ("data_source", "outcome")
)
BUILD_ROWS = METRICS.histogram(
    "export_build_rows", "单次导出的行数分布", buckets=(100, 1000, 10_000, 50_000, 100_000)
)


def _object_key(export_id: str) -> str:
    """按年月分区：运维清理时能按目录成片删，不必逐 key 查。"""
    now = utcnow()
    return f"exports/{now:%Y}/{now:%m}/{export_id}.csv"


async def _render_streaming(
    source: Any,
    session: Any,
    actor_id: str,
    params: dict[str, Any],
    limit: int,
    path: str,
    settings: Any,
) -> tuple[int, int]:
    """逐行写入，不在进程里攒整份 rows。返回 (字节数, 行数)。"""
    count = 0
    with open(path, "wb") as handle:  # noqa: ASYNC230 - 逐行小写入，避免再攒一份全量
        writer = new_csv_writer(handle, source.columns)
        async for row in source.iter_rows(
            session, actor_id=actor_id, params=params, limit=limit + 1
        ):
            if count >= limit:
                raise ExportTooLarge(f"导出超过 {limit} 行，请缩小时间范围或增加筛选条件")
            write_csv_row(writer, row)
            count += 1
            if handle.tell() > settings.export_max_bytes:
                raise ExportTooLarge("导出内容过大，请缩小筛选范围后重试")
        return handle.tell(), count


@register_handler("export.build")
async def build_export(job: Job) -> None:
    export_id = str(job.payload["id"])
    settings = get_settings()

    async with get_session_factory()() as session:
        repo = BaseRepository(session, Export)
        record = await repo.get(export_id)
        if record is None:
            # 用户建完就删了。不是错误，记一条 info 即可。
            logger.info("导出记录已不存在，跳过 id=%s", export_id)
            return
        if record.status not in ACTIVE_STATUSES:
            logger.info(
                "导出已是终态，跳过 id=%s status=%s", export_id, record.status
            )
            return

        source_name = record.data_source
        requested_by = record.requested_by
        params = dict(record.params or {})
        # 领取必须是条件 UPDATE：从 `get()` 到提交 RUNNING 之间，用户可能已删除
        # 记录，巡检也可能已把它判成超时。只按读到的行写回会抛 `StaleDataError`
        # （对象已被删）或把巡检的结论覆盖掉。
        claimed = await session.execute(
            update(Export)
            .where(
                Export.id == export_id,
                Export.status == ExportStatus.QUEUED.value,
            )
            .values(status=ExportStatus.RUNNING.value, started_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        if (cast("CursorResult[Any]", claimed).rowcount or 0) != 1:
            logger.info("导出已被接手、判失败或删除，跳过 id=%s", export_id)
            return
        await session.commit()

        try:
            # 受理时判过权限，但排队期间可能已被撤权/停用；构建前用权威快照再判一次。
            if has_permission_directory():
                permissions = await get_permission_directory().permissions_of(
                    requested_by
                )
                if permissions is None:
                    raise Forbidden("导出账号已被停用或删除")
                resolve_source(
                    source_name,
                    CurrentUser(id=requested_by, name="", permissions=permissions),
                )
            source = lookup_source(source_name)
            # 多取一行用来识别「刚好到底」还是「被截断」：直接按上限取，用户拿到
            # 的是一份看起来完整、实际少了尾巴的 CSV，没有任何提示。
            limit = settings.export_max_rows
            streaming = hasattr(source, "iter_rows")
            rows: list[Any] = []
            if not streaming:
                # 兜底来源仍是列表：多取一行识别「刚好到底」还是「被截断」。
                rows = await source.fetch(
                    session,
                    actor_id=requested_by,
                    params=params,
                    limit=limit + 1,
                )
                if len(rows) > limit:
                    raise ExportTooLarge(
                        f"导出超过 {limit} 行，请缩小时间范围或增加筛选条件"
                    )
            # 先落到临时文件再 put_file：worker 是共享进程，整份 CSV 留在内存里
            # 会与同进程其它 job 抢内存；Storage 本来就有流式/分片写入。
            fd, tmp_path = tempfile.mkstemp(prefix=f"export-{export_id}-", suffix=".csv")
            os.close(fd)
            try:
                if streaming:
                    byte_size, row_count = await _render_streaming(
                        source, session, requested_by, params, limit, tmp_path, settings
                    )
                else:
                    byte_size = await asyncio.to_thread(
                        render_csv_to_path,
                        tmp_path,
                        source.columns,
                        rows,
                        max_bytes=settings.export_max_bytes,
                    )
                    row_count = len(rows)
                key = _object_key(export_id)
                await get_storage().put_file(key, Path(tmp_path), "text/csv")
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_path)

            finished_at = utcnow()
            # 成功落库同样带 `status='running'` 谓词：巡检超过 900 秒会把它判成
            # failed。没有这层守卫，用户会看到「失败 → 成功」的翻转，而产物其实
            # 早就存在；反过来若记录已被删，写回还会抛 StaleDataError 给队列。
            written = await session.execute(
                update(Export)
                .where(
                    Export.id == export_id,
                    Export.status == ExportStatus.RUNNING.value,
                )
                .values(
                    object_key=key,
                    row_count=row_count,
                    byte_size=byte_size,
                    status=ExportStatus.SUCCEEDED.value,
                    error=None,
                    finished_at=finished_at,
                    expires_at=finished_at
                    + timedelta(hours=settings.export_ttl_hours),
                )
                .execution_options(synchronize_session=False)
            )
            if (cast("CursorResult[Any]", written).rowcount or 0) != 1:
                await session.rollback()
                with contextlib.suppress(Exception):
                    await get_storage().delete(key)
                logger.warning(
                    "导出已被判失败或删除，丢弃刚写入的产物 id=%s key=%s",
                    export_id,
                    key,
                )
                BUILD_TOTAL.inc(data_source=source_name, outcome="abandoned")
                return
            await session.commit()
        except Exception as exc:  # noqa: BLE001
            # 这里吞掉异常是刻意的：见模块 docstring 第 2 条。
            # 但仍然要把原因留给用户——只是给**用户文案**，不是原始异常；
            # 完整 traceback 留给下面的 logger.exception。
            failed = await session.execute(
                update(Export)
                .where(
                    Export.id == export_id,
                    Export.status == ExportStatus.RUNNING.value,
                )
                .values(
                    status=ExportStatus.FAILED.value,
                    error=_user_error(exc),
                    attempts=Export.attempts + 1,
                    finished_at=utcnow(),
                )
                .execution_options(synchronize_session=False)
            )
            await session.commit()
            logger.exception("导出生成失败 id=%s source=%s", export_id, source_name)
            if (cast("CursorResult[Any]", failed).rowcount or 0) != 1:
                logger.warning(
                    "导出已不在 running（被判超时或删除），失败不再覆盖 id=%s",
                    export_id,
                )
                BUILD_TOTAL.inc(data_source=source_name, outcome="abandoned")
                return
            BUILD_TOTAL.inc(data_source=source_name, outcome="failed")
            return

    BUILD_TOTAL.inc(data_source=source_name, outcome="succeeded")
    BUILD_ROWS.observe(float(row_count))
    logger.info(
        "导出完成 id=%s source=%s rows=%d bytes=%d",
        export_id,
        source_name,
        row_count,
        byte_size,
    )
