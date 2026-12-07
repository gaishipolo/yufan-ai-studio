"""混剪工单对素材库资产的占用：未终态工单不允许原片被彻底删除。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.mixcut.models import MixcutCut, MixcutCutAsset, MixcutOrder
from modules.mixcut.status import ACTIVE_ORDER_STATUSES

_ACTIVE = ACTIVE_ORDER_STATUSES


class CutAssetReferences:
    async def references(
        self, session: AsyncSession, asset_ids: Sequence[str]
    ) -> Mapping[str, Sequence[str]]:
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
        if not wanted:
            return {}
        rows = (
            await session.execute(
                select(MixcutCutAsset.asset_id, MixcutOrder.id, MixcutOrder.title)
                .join(MixcutCut, MixcutCut.id == MixcutCutAsset.cut_id)
                .join(MixcutOrder, MixcutOrder.id == MixcutCut.order_id)
                .where(
                    MixcutCutAsset.asset_id.in_(wanted),
                    MixcutOrder.status.in_(_ACTIVE),
                )
            )
        ).all()
        found: dict[str, list[str]] = {}
        for asset_id, order_id, title in rows:
            found.setdefault(str(asset_id), []).append(f"混剪工单《{title}》({order_id})")
        return found
