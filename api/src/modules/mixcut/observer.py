"""素材状态变化时同步混剪投影（只 flush，由素材库事务统一提交）。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.library_lookup import get_library_lookup
from modules.mixcut.models import MixcutAsset
from modules.mixcut.service import refresh_asset_projections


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
        await refresh_asset_projections(session, get_library_lookup(), tracked)