"""混剪临时成片回收：通过/废弃时已删除，兜底清理超过 24 小时的残留。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import and_, func, not_, or_, select

from core.ports.library_lookup import get_library_lookup
from core.scheduler import periodic
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutCut,
    MixcutRender,
)
from modules.mixcut.render_errors import purge_expired_render_errors
from modules.mixcut.service import refresh_asset_projections
from modules.mixcut.status import MixcutRenderKind, MixcutStatus

_TTL = timedelta(hours=24)
#: 待审/待烧录（finalizing）的审片成片最长保留 7 天（ADR-0017）。
_REVIEW_TEMP_TTL = timedelta(days=7)
_REFRESH_LIMIT = 500
_STALE_AFTER = timedelta(minutes=10)


@periodic("mixcut.tmp.gc", every=3600, leader_only=True)
async def reclaim_temp_renders() -> None:
    storage = get_storage()
    now = utcnow()
    cutoff = now - _TTL
    async with get_session_factory()() as session:
        latest_attempt = (
            select(
                MixcutRender.cut_id.label("cut_id"),
                func.max(MixcutRender.attempt).label("max_attempt"),
            )
            .group_by(MixcutRender.cut_id)
            .subquery()
        )
        # 最新一次尝试是 final 且 cut 仍在排队/渲染/失败待重试：审片 temp 是
        # final 的输入，必须保留（超限时仍按 7 天上限回收）。
        finalizing_cuts = (
            select(MixcutCut.id)
            .join(latest_attempt, latest_attempt.c.cut_id == MixcutCut.id)
            .join(
                MixcutRender,
                and_(
                    MixcutRender.cut_id == MixcutCut.id,
                    MixcutRender.attempt == latest_attempt.c.max_attempt,
                ),
            )
            .where(
                MixcutRender.kind == MixcutRenderKind.FINAL,
                MixcutCut.status.in_(
                    (
                        MixcutStatus.QUEUED,
                        MixcutStatus.RENDERING,
                        MixcutStatus.FAILED,
                    )
                ),
            )
        )
        needed_cut_ids = select(MixcutCut.id).where(
            or_(
                MixcutCut.status == MixcutStatus.PENDING_REVIEW,
                MixcutCut.id.in_(finalizing_cuts),
            )
        )
        # 豁免在 SQL 侧排除：不占用每次 200 条的清理窗口。
        protected = and_(
            MixcutRender.kind == MixcutRenderKind.REVIEW,
            MixcutRender.updated_at >= now - _REVIEW_TEMP_TTL,
            MixcutRender.cut_id.in_(needed_cut_ids),
        )
        rows = (
            await session.scalars(
                select(MixcutRender)
                .where(
                    MixcutRender.temp_key != "",
                    MixcutRender.updated_at < cutoff,
                    not_(protected),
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
