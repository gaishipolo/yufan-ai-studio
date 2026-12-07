"""混剪部署自检：ffmpeg、投影缺口、卡住渲染与临时成片占用。

自检纪律：只读，不触发刷新/清理；发现问题只报告，不在 doctor 里改数据。
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import imageio_ffmpeg
from sqlalchemy import func, select

from api.module import DoctorReportLike
from db.base import utcnow

__all__ = ["check"]

_STUCK_AFTER = timedelta(minutes=15)


async def check(report: DoctorReportLike) -> None:
    try:
        ffmpeg = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if await asyncio.to_thread(ffmpeg.is_file):
            report.add("mixcut.ffmpeg", "PASS", f"ffmpeg 可用：{ffmpeg.name}")
        else:
            report.add("mixcut.ffmpeg", "FAIL", f"ffmpeg 不存在：{ffmpeg}")
    except Exception as exc:  # noqa: BLE001 - 自检必须留下结论而不是崩掉
        report.add("mixcut.ffmpeg", "FAIL", f"ffmpeg 不可用：{exc}")

    from db.session import get_session_factory
    from modules.mixcut.models import (
        MixcutAsset,
        MixcutAssetProjection,
        MixcutRender,
    )
    from modules.mixcut.status import MixcutStatus

    async with get_session_factory()() as session:
        missing_projection = int(
            await session.scalar(
                select(func.count(func.distinct(MixcutAsset.library_asset_id)))
                .select_from(MixcutAsset)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id
                    == MixcutAsset.library_asset_id,
                )
                .where(MixcutAssetProjection.library_asset_id.is_(None))
            )
            or 0
        )
        stuck = int(
            await session.scalar(
                select(func.count())
                .select_from(MixcutRender)
                .where(
                    MixcutRender.status == MixcutStatus.RENDERING,
                    MixcutRender.updated_at < utcnow() - _STUCK_AFTER,
                )
            )
            or 0
        )
        temp_count, temp_bytes = (
            await session.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(MixcutRender.temp_size_bytes), 0),
                ).where(MixcutRender.temp_key != "")
            )
        ).one()

    if missing_projection:
        report.add(
            "mixcut.projection",
            "WARN",
            f"{missing_projection} 条剪辑素材缺少元数据投影；等待周期刷新或手动触发",
        )
    else:
        report.add("mixcut.projection", "PASS", "剪辑素材元数据投影完整")

    if stuck:
        report.add(
            "mixcut.renders",
            "WARN",
            f"{stuck} 条渲染超过 15 分钟仍在 rendering；检查 worker 与启动恢复",
        )
    else:
        report.add("mixcut.renders", "PASS", "没有长时间卡住的渲染")

    report.add(
        "mixcut.temp",
        "INFO",
        f"临时成片 {int(temp_count)} 条，共 {int(temp_bytes) / 1024 / 1024:.1f} MB",
    )