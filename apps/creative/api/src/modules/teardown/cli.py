"""拆解模块的运维命令。

- `teardown-features-rebuild`：按「每个条目的最新成功报告」重建成片级内容特征表。

命令通过 `ModuleSpec.cli` 注册：`src/cli.py` 不需要 import 本模块，删掉拆解模块
也不会让 `app backup` 这类救命命令起不来（与 mixcut / identity / library 的约定一致）。
"""

from __future__ import annotations

import argparse
import asyncio


def cmd_features_rebuild(args: argparse.Namespace) -> None:
    """成片级内容特征重建：默认 dry-run，加 --execute 才写库。"""
    asyncio.run(_features_rebuild(execute=bool(args.execute)))


async def _features_rebuild(*, execute: bool) -> None:
    from sqlalchemy import func, select

    from db.session import get_session_factory
    from modules.teardown.features import rebuild_all_features
    from modules.teardown.models import TeardownItemFeature, TeardownReport

    async with get_session_factory()() as session:
        if not execute:
            pending = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(TeardownReport)
                        .where(TeardownReport.status == "succeeded")
                    )
                ).scalar_one()
            )
            existing = int(
                (
                    await session.execute(
                        select(func.count()).select_from(TeardownItemFeature)
                    )
                ).scalar_one()
            )
            print(
                f"成功报告 {pending} 份，已有特征行 {existing} 条"
                "（dry-run；加 --execute 才写库）"
            )
            return
        written = await rebuild_all_features(session)
        await session.commit()
    print(f"成片级内容特征已重建 {written} 条")


def cmd_script_index_rebuild(args: argparse.Namespace) -> None:
    """脚本库参考索引重建：默认 dry-run，加 --execute 才写库。"""
    asyncio.run(_script_index_rebuild(execute=bool(args.execute)))


async def _script_index_rebuild(*, execute: bool) -> None:
    from sqlalchemy import func, select

    from db.session import get_session_factory
    from modules.teardown.models import (
        TeardownReport,
        TeardownScriptSegment,
        TeardownScriptSentence,
        TeardownSegmentModule,
    )
    from modules.teardown.script_reference import rebuild_all_script_index

    async with get_session_factory()() as session:
        if not execute:
            succeeded = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(TeardownReport)
                        .where(TeardownReport.status == "succeeded")
                    )
                ).scalar_one()
            )
            segments = int(
                (
                    await session.execute(
                        select(func.count()).select_from(TeardownScriptSegment)
                    )
                ).scalar_one()
            )
            sentences = int(
                (
                    await session.execute(
                        select(func.count()).select_from(TeardownScriptSentence)
                    )
                ).scalar_one()
            )
            modules = int(
                (
                    await session.execute(
                        select(func.count()).select_from(TeardownSegmentModule)
                    )
                ).scalar_one()
            )
            print(
                f"成功报告 {succeeded} 份，已有段落索引 {segments} 条、句子索引 {sentences} 条、"
                f"段落模块 {modules} 条（dry-run；加 --execute 才写库）"
            )
            return
        reports, sentences = await rebuild_all_script_index(session)
        await session.commit()
    print(f"脚本库参考索引已重建：报告 {reports} 份、句子 {sentences} 条")


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """把本模块的运维命令挂到 `app` 上（框架在组装解析器时调用一次）。"""
    parser = sub.add_parser(
        "teardown-features-rebuild",
        help="重建成片级内容特征表（默认 dry-run；--execute 才写库）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="只输出成功报告数与已有特征行数（默认行为，可显式指定）",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        help="真正重建特征表（幂等：存在则覆盖）",
    )
    parser.set_defaults(func=cmd_features_rebuild)
    index_parser = sub.add_parser(
        "teardown-script-index-rebuild",
        help="重建脚本库写作参考索引（段落 / 句子；默认 dry-run；--execute 才写库）",
    )
    index_mode = index_parser.add_mutually_exclusive_group()
    index_mode.add_argument(
        "--dry-run",
        action="store_true",
        help="只输出成功报告数与已有索引行数（默认行为，可显式指定）",
    )
    index_mode.add_argument(
        "--execute",
        action="store_true",
        help="清空并重写全部成功报告的段落 / 句子索引（幂等）",
    )
    index_parser.set_defaults(func=cmd_script_index_rebuild)
