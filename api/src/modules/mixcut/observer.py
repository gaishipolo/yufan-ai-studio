"""素材状态变化时同步混剪投影（只 flush，由素材库事务统一提交）。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.library_lookup import get_library_lookup
from modules.mixcut.models import MixcutAsset, MixcutAssetProjection
from modules.mixcut.scene import enqueue_scene_job
from modules.mixcut.service import refresh_asset_projections

logger = get_logger(__name__)


class MixcutAssetObserver:
    async def assets_changed(
        self, session: AsyncSession, asset_ids: Sequence[str]
    ) -> None:
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return
        tracked = list(
            await session.scalars(
                select(MixcutAsset.library_asset_id)
                .where(MixcutAsset.library_asset_id.in_(wanted))
                .distinct()
            )
        )
        if not tracked:
            return
        before = {
            row.library_asset_id: (row.duration_sec, row.kind)
            for row in await session.scalars(
                select(MixcutAssetProjection).where(
                    MixcutAssetProjection.library_asset_id.in_(tracked)
                )
            )
        }
        await refresh_asset_projections(session, get_library_lookup(), tracked)
        after = {
            row.library_asset_id: (row.duration_sec, row.kind)
            for row in await session.scalars(
                select(MixcutAssetProjection).where(
                    MixcutAssetProjection.library_asset_id.in_(tracked)
                )
            )
        }
        for asset_id in tracked:
            previous = before.get(asset_id)
            current = after.get(asset_id)
            if current is None:
                continue
            duration, kind = current
            if kind != "video" or not duration:
                continue
            if previous is not None and previous[0] == duration:
                continue  # 只有时长变化才重算镜头边界
            try:
                await enqueue_scene_job(asset_id, duration)
            except Exception:  # noqa: BLE001 - 观察者跑在素材库事务里，不能因队列失败回滚
                logger.warning("镜头边界 job 入队失败 asset=%s", asset_id, exc_info=True)