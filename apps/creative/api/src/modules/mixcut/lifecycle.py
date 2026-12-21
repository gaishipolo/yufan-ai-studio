"""混剪生命周期 helper：审片成片入库与工单收尾（ADR-0017）。

抽出来供 orders（同步入库 / 异步 final 分支）与 worker（final 入库）复用，
避免两套 `source_key` 与入库失败翻译。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.library_ingest import IngestRequest, get_library_ingest
from core.ports.library_lookup import LibraryAssetKind
from db.base import utcnow
from modules.mixcut.errors import MixcutIngestFailed
from modules.mixcut.models import MixcutCut, MixcutOrder
from modules.mixcut.status import TERMINAL_CUT_STATUSES, MixcutStatus

logger = get_logger(__name__)


async def ingest_cut_video(
    session: AsyncSession,
    *,
    order: MixcutOrder,
    cut: MixcutCut,
    storage_key: str,
    source_suffix: str,
) -> str:
    """把一条成片临时文件入库为素材库视频并确认可用；失败抛 `MixcutIngestFailed`。

    只 flush，不 commit（由调用方业务边界提交）。`source_key` 稳定：
    `mixcut:{order}:{cut}:{source_suffix}`（同步分支用 render.id，final 用 "final"）。
    """
    ingest = get_library_ingest()
    order_id = str(order.id)
    cut_id = str(cut.id)
    # 入库失败时 session 可能已经处于「必须 rollback」状态，属性访问会触发
    # 惰性刷新并抛 PendingRollbackError，把真正的 502 盖掉。先把 id 存成
    # 字符串，日志与异常路径就不再碰 ORM 属性。
    try:
        result = await ingest.ingest_generated(
            session,
            IngestRequest(
                source_module="mixcut",
                source_task_id=cut_id,
                source_key=f"mixcut:{order_id}:{cut_id}:{source_suffix}",
                kind=LibraryAssetKind.VIDEO,
                owner_id=order.owner_id,
                name=f"{order.title}-第{cut.index + 1}条",
                storage_key=storage_key,
                mime_type="video/mp4",
                # 内部端口值，必须与 `LibraryAssetOrigin.MIXCUT` 一致：
                # 混剪是本地拼接，不是模型生成，来源要和 generated 分开。
                origin="mixcut",
            ),
        )
    except Exception as exc:  # noqa: BLE001 - 入库失败必须受控 502
        logger.exception("混剪成片入库失败 order=%s cut=%s", order_id, cut_id)
        raise MixcutIngestFailed() from exc
    if not await ingest.confirm_generated(session, result.asset_id):
        raise MixcutIngestFailed()
    return result.asset_id


async def finish_order_if_done(session: AsyncSession, order: MixcutOrder) -> None:
    """所有 cut 进入终态时收尾工单：有通过 → completed，否则 discarded。"""
    statuses = (
        await session.scalars(
            select(MixcutCut.status).where(MixcutCut.order_id == order.id)
        )
    ).all()
    if not statuses or any(status not in TERMINAL_CUT_STATUSES for status in statuses):
        return
    order.status = (
        MixcutStatus.COMPLETED
        if MixcutStatus.APPROVED in statuses
        else MixcutStatus.DISCARDED
    )
    order.finished_at = utcnow()
    order.state_version += 1
