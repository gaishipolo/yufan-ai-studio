"""混剪模块的运维命令。

- `mixcut-scene-backfill`：给历史视频素材回填镜头边界缓存（ADR-0004）。

命令通过 `ModuleSpec.cli` 注册：`src/cli.py` 不需要 import 本模块，删掉混剪模块
也不会让 `app backup` 这类救命命令起不来（与 identity / library 的约定一致）。

命令本身**不直接跑 ffmpeg**：dry-run 只输出待回填数量；`--execute` 只把
`mixcut.scene` job 入队，检测在 worker 中执行并把结果写进
`mixcut_scene_boundaries`（失败/无边界回退 start=0）。
"""

from __future__ import annotations

import argparse
import asyncio


def cmd_scene_backfill(args: argparse.Namespace) -> None:
    """历史素材镜头边界回填：dry-run 看数量，--execute 仅入队。"""
    asyncio.run(_scene_backfill(execute=bool(args.execute)))


async def _scene_backfill(*, execute: bool) -> None:
    from sqlalchemy import select

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAssetProjection
    from modules.mixcut.scene import enqueue_scene_job

    async with get_session_factory()() as session:
        rows = (
            await session.execute(
                select(
                    MixcutAssetProjection.library_asset_id,
                    MixcutAssetProjection.duration_sec,
                ).where(
                    MixcutAssetProjection.kind == "video",
                    MixcutAssetProjection.valid.is_(True),
                    MixcutAssetProjection.duration_sec.is_not(None),
                )
            )
        ).all()

    durations = {
        str(asset_id): float(duration)
        for asset_id, duration in rows
        if asset_id and duration
    }
    if not execute:
        print(f"镜头边界待回填 {len(durations)} 条（dry-run；加 --execute 仅入队）")
        return
    for asset_id, duration in durations.items():
        await enqueue_scene_job(asset_id, duration)
    print(f"镜头边界已入队 {len(durations)} 条（worker 异步检测）")


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """把本模块的运维命令挂到 `app` 上（框架在组装解析器时调用一次）。"""
    parser = sub.add_parser(
        "mixcut-scene-backfill",
        help="回填历史视频素材的镜头边界缓存（默认 dry-run；--execute 仅入队）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="只输出待回填数量（默认行为，可显式指定）",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        help="把检测 job 入队（不直接跑 ffmpeg，由 worker 检测并缓存）",
    )
    parser.set_defaults(func=cmd_scene_backfill)