"""LLM 配置的一次性迁移命令。"""

from __future__ import annotations

import argparse
import asyncio


def cmd_migrate_default(args: argparse.Namespace) -> None:
    """把旧 default 供应商迁到具名供应商，并同步运行期模型引用。

    模型引用（随机改写 / 素材分类生产配置）的迁移在 `migrate_legacy_default` 内部
    与运行期键同一笔提交，这里只负责打印结果。
    """
    from db.session import get_session_factory
    from infra.runtime_settings.resolve import ConfigUnavailable
    from infra.runtime_settings.store import RuntimeConflict
    from modules.llm_config.migration import RenameResult, migrate_legacy_default

    async def run() -> RenameResult:
        factory = get_session_factory()
        async with factory() as session:
            try:
                return await migrate_legacy_default(session, args.name)
            except ValueError as exc:
                raise SystemExit(f"迁移失败：{exc}") from exc
            except ConfigUnavailable as exc:
                raise SystemExit(
                    f"迁移失败：运行时配置不可用（{exc}），请检查数据库与 CONFIG_SECRET_KEY"
                ) from exc
            except RuntimeConflict as exc:
                # 运行期模型引用没同步上（写入冲突）：迁移已整笔回滚，必须让人看见。
                raise SystemExit(f"迁移失败：{exc}") from exc

    result = asyncio.run(run())
    print(f"已迁移 default → {result.provider.name}")
    print(f"模型：{', '.join(m.id for m in result.provider.models)}")
    print(f"降级链：{', '.join(result.chain)}")
    for key, model in result.model_references.items():
        print(f"{key} 的模型已同步为：{model}")
    print("旧 LLM_* 键仍留在 .env 里（运行时已不读它们）：确认无误后可手工删除。")


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = sub.add_parser(
        "llm-migrate-default",
        help="把旧 default 供应商的 LLM_*/llm/* 迁移为具名供应商",
    )
    parser.add_argument(
        "--name",
        default="primary",
        help="迁移后的供应商名（默认 primary）",
    )
    parser.set_defaults(func=cmd_migrate_default)


__all__ = ["register"]
