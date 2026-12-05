"""LLM 配置的一次性迁移命令。"""

from __future__ import annotations

import argparse
import asyncio


def cmd_migrate_default(args: argparse.Namespace) -> None:
    """把旧 default 供应商迁到具名供应商，并同步随机改写配置里的模型引用。"""
    from core.random_rewrite import RANDOM_REWRITE_META_KEY
    from db.app_meta import get_json, set_json
    from db.session import get_session_factory
    from infra.runtime_settings.resolve import ConfigUnavailable
    from modules.llm_config.migration import RenameResult, migrate_legacy_default

    async def run() -> tuple[RenameResult, str]:
        factory = get_session_factory()
        async with factory() as session:
            try:
                result = await migrate_legacy_default(session, args.name)
            except ValueError as exc:
                raise SystemExit(f"迁移失败：{exc}") from exc
            except ConfigUnavailable as exc:
                raise SystemExit(
                    f"迁移失败：运行时配置不可用（{exc}），请检查数据库与 CONFIG_SECRET_KEY"
                ) from exc

            entry = await get_json(session, RANDOM_REWRITE_META_KEY)
            updated = ""
            if isinstance(entry, dict):
                model = entry.get("model")
                if isinstance(model, str) and model in result.model_ids:
                    written = await set_json(
                        session,
                        RANDOM_REWRITE_META_KEY,
                        {**entry, "model": result.model_ids[model]},
                        actor="cli:llm-migrate-default",
                        detail="default 供应商迁移",
                    )
                    if not written:
                        # 迁移本身已经落库，这里没同步上 → 随机改写会拿着一个已经
                        # 不存在的模型 id 去调用。非零退出，别让人以为迁移是完整的。
                        raise SystemExit(
                            "迁移未完全完成：default 供应商已迁走，但运行期随机改写"
                            "配置的模型引用没能同步（写入冲突），请手工核对 "
                            "app_meta.llm.random_rewrite"
                        )
                    await session.commit()
                    updated = result.model_ids[model]
        return result, updated

    result, updated = asyncio.run(run())
    print(f"已迁移 default → {result.provider.name}")
    print(f"模型：{', '.join(m.id for m in result.provider.models)}")
    print(f"降级链：{', '.join(result.chain)}")
    if updated:
        print(f"随机改写配置模型已同步为：{updated}")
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
