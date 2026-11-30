"""混剪临时成片回收：通过/废弃时已删除，兜底清理超过 24 小时的残留。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from core.scheduler import periodic
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from modules.mixcut.models import MixcutRender

_TTL = timedelta(hours=24)


@periodic("mixcut.tmp.gc", every=3600, leader_only=True)
async def reclaim_temp_renders() -> int:
    storage = get_storage()
    cutoff = utcnow() - _TTL
    async with get_session_factory()() as session:
        rows = (
            await session.scalars(
                select(MixcutRender).where(
                    MixcutRender.temp_key != "",
                    MixcutRender.updated_at < cutoff,
                )
            )
        ).all()
        for render in rows:
            await storage.delete(render.temp_key)
            render.temp_key = ""
        if rows:
            await session.commit()
        return len(rows)
