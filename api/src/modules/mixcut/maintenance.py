"""混剪临时成片回收：通过/废弃时已删除，兜底清理超过 24 小时的残留。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from core.ports.library_lookup import get_library_lookup
from core.scheduler import periodic
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from modules.mixcut.models import MixcutAsset, MixcutAssetProjection, MixcutRender
from modules.mixcut.render_errors import purge_expired_render_errors
from modules.mixcut.service import refresh_asset_projections

_TTL = timedelta(hours=24)
_REFRESH_LIMIT = 500
_STALE_AFTER = timedelta(minutes=10)


@periodic("mixcut.tmp.gc", every=3600, leader_only=True)
async def reclaim_temp_renders() -> None:
    storage = get_storage()
    cutoff = utcnow() - _TTL
    async with get_session_factory()() as session:
        rows = (
            await session.scalars(
                select(MixcutRender).where(
                    MixcutRender.temp_key != "",
                    MixcutRender.updated_at < cutoff,
                )
                .order_by(MixcutRender.updated_at)
                .limit(200)
            )
        ).all()
        for render in rows:
            await storage.delete(render.temp_key)
            render.temp_key = ""
            render.temp_size_bytes = 0
        # 30 天前的错误详情一起清空：与临时成片共用本轮巡检，不新增调度器。
        purged = await purge_expired_render_errors(session)
        if rows or purged:
            await session.commit()


@periodic("mixcut.projection.refresh", every=300, immediate=True, leader_only=True)
async def refresh_asset_metadata() -> None:
    """分批刷新素材元数据投影；缺失的行优先，其余按最旧同步时间轮转。"""
    lookup = get_library_lookup()
    async with get_session_factory()() as session:
        ids = list(
            await session.scalars(
                select(MixcutAsset.library_asset_id)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                )
                .where(MixcutAssetProjection.library_asset_id.is_(None))
                # 同一原片可能有多条引用：按原片分组，别让重复行吃掉本批配额。
                .group_by(MixcutAsset.library_asset_id)
                .order_by(func.min(MixcutAsset.created_at))
                .limit(_REFRESH_LIMIT)
            )
        )
        remaining = _REFRESH_LIMIT - len(ids)
        if remaining > 0:
            cutoff = utcnow() - _STALE_AFTER
            ids.extend(
                await session.scalars(
                    select(MixcutAsset.library_asset_id)
                    .join(
                        MixcutAssetProjection,
                        MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                    )
                    .where(MixcutAssetProjection.synced_at < cutoff)
                    .group_by(MixcutAsset.library_asset_id)
                    .order_by(func.min(MixcutAssetProjection.synced_at))
                    .limit(remaining)
                )
            )
        if not ids:
            return
        await refresh_asset_projections(session, lookup, ids)
        await session.commit()
