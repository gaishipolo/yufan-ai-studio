"""供应商重命名 / 旧 default 配置迁移（写数据库，单事务）。

两种动作共用一套约束：

- 读旧键（快照；迁移命令额外允许读 `.env` 文件里的历史键）；
- 写新键 + 删除旧键 + 改模型 id 前缀 + 同步 `LLM_MODEL_CHAIN`，同一笔
  `runtime_settings.store.write`（upsert / 删除 / revision 同事务）；
- 返回 `model_ids` 映射，供调用方同步运行期引用（`app_meta.llm.random_rewrite`）。

旧 `llm/*` 模型 id 只允许在「default → 具名供应商」迁移里出现，迁移后立即失效。

`migrate_legacy_default` 是 CLI 一次性命令：旧键只在 `.env` 里，所以它读文件；
**不写回 `.env`**（文件里的历史键由 Task 9 的 doctor 提示清理）。
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import Conflict
from core.random_rewrite import RANDOM_REWRITE_META_KEY, renamed_model_reference
from db.app_meta import get_json, set_json
from infra.llm.providers.source import (
    MODEL_CHAIN_KEY,
    all_keys_of,
    encode_model_chain,
    normalize_model_chain,
    normalize_provider_name,
    parse_model_entries,
    read_file_values,
)
from infra.runtime_settings import store as runtime_store
from infra.runtime_settings.resolve import get_resolver
from modules.llm_config.store import (
    ModelMapping,
    ProviderOut,
    _provider_out,
    encode_models,
    keys_of,
    parse_models,
    read_model_chain,
    validate_base_url,
    validate_env_value,
)

#: 迁移命令的写入者。审计与 `updated_by` 都记它。
_CLI_ACTOR = "cli:llm-migrate-default"


@dataclass(frozen=True, slots=True)
class RenameResult:
    """改名/迁移后的结果。`model_ids` 用于同步运行期引用。"""

    provider: ProviderOut
    model_ids: dict[str, str]
    chain: tuple[str, ...]


def _renamed_models(
    old_name: str, new_name: str, models: Sequence[ModelMapping]
) -> tuple[tuple[ModelMapping, ...], dict[str, str]]:
    old_prefix = f"{old_name}/"
    new_prefix = f"{new_name}/"
    renamed: list[ModelMapping] = []
    mapping: dict[str, str] = {}
    for model in models:
        if not model.id.startswith(old_prefix):
            raise ValueError(f"模型 id 不属于供应商 {old_name}：{model.id}")
        new_id = new_prefix + model.id[len(old_prefix) :]
        mapping[model.id] = new_id
        renamed.append(ModelMapping(new_id, model.upstream))
    return tuple(renamed), mapping


def _renamed_chain(
    old_name: str, new_name: str, chain: Sequence[str], mapping: Mapping[str, str]
) -> tuple[str, ...]:
    """链里的模型 id 跟着改名。

    先按 `mapping`（这次真的搬过去的模型）换；映射表里没有、但前缀是旧供应商的
    也按前缀换 —— 否则改名会留下指向已不存在供应商的链项。
    """
    old_prefix = f"{old_name}/"
    new_prefix = f"{new_name}/"
    renamed: list[str] = []
    for model_id in chain:
        if model_id in mapping:
            renamed.append(mapping[model_id])
        elif model_id.startswith(old_prefix):
            renamed.append(new_prefix + model_id[len(old_prefix) :])
        else:
            renamed.append(model_id)
    return tuple(renamed)


def _rewrite_chain_for_migration(
    raw: str, target: str, models: Sequence[ModelMapping]
) -> tuple[str, ...]:
    text = (raw or "").strip()
    if not text:
        return (models[0].id,) if models else ()
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError("LLM_MODEL_CHAIN 不是合法 JSON") from exc
    if not isinstance(parsed, list):
        raise ValueError("LLM_MODEL_CHAIN 必须是 JSON 数组")
    result: list[str] = []
    seen: set[str] = set()
    for item in parsed:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("LLM_MODEL_CHAIN 只能放非空字符串")
        model_id = item.strip()
        if model_id == "llm/default":
            raise ValueError("LLM_MODEL_CHAIN 不能包含 llm/default")
        if model_id.startswith("llm/"):
            model_id = f"{target}/{model_id[4:]}"
        elif "/" not in model_id:
            model_id = f"{target}/{model_id}"
        if model_id in seen:
            raise ValueError(f"LLM_MODEL_CHAIN 里模型重复：{model_id}")
        seen.add(model_id)
        result.append(model_id)
    # 旧配置写了空数组 = 没设过默认档；与「没写这个键」同口径，取第一项。
    if not result and models:
        return (models[0].id,)
    # 与运行时/保存共用同一份语法：超长、重复、旧前缀都在落盘前拒绝。
    return normalize_model_chain(result)


def _slug_upstream(upstream: str) -> str:
    """把上游模型名派生成平台 id 的一段：MiniMax-M3.1-Flash → minimax-m3.1-flash。"""
    slug = re.sub(r"[^a-z0-9.]+", "-", upstream.lower()).strip("-")
    return slug or "model"


async def _fresh_values() -> Mapping[str, str]:
    """改名/迁移都基于最新快照；库不可用时抛 `ConfigUnavailable`（router 转 503）。"""
    resolver = get_resolver()
    await resolver.refresh()
    return resolver.values()


async def rename_provider(
    session: AsyncSession, old_name: str, new_name: str, actor: str
) -> RenameResult:
    """给具名供应商改名，并迁移键、模型前缀和降级链（单事务）。"""
    old_name = normalize_provider_name(old_name)
    new_name = normalize_provider_name(new_name)
    if old_name == new_name:
        raise ValueError("新供应商名与原名相同")
    values = await _fresh_values()
    # 按**精确键名**取，不能用 `LLM_<OLD>_` 前缀：`alpha` 与 `alpha_two`
    # 共享前缀，前缀匹配会把兄弟供应商整组搬走（含密钥）。
    old_keys = set(all_keys_of(old_name))
    # 先判环境变量：只在进程环境里注入的供应商不在快照里，先查存在性会把它
    # 误报成「不存在」，用户照着去页面上找会发现它明明在（`discover_provider_names`
    # 也把 env 键算作供应商）。
    overridden = [key for key in old_keys if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能改名：" + "、".join(sorted(overridden)))
    if not any(key in values for key in old_keys):
        raise ValueError(f"供应商 {old_name} 不存在")
    conflicts = [
        key for key in all_keys_of(new_name) if key in values or key in os.environ
    ]
    if conflicts:
        raise ValueError("目标供应商名已存在：" + new_name)
    if MODEL_CHAIN_KEY in os.environ:
        raise ValueError(f"模型优先链由进程环境变量提供，无法随供应商改名：{MODEL_CHAIN_KEY}")

    old_url, old_key, old_models = keys_of(old_name)
    if old_url not in values:
        raise ValueError(f"供应商 {old_name} 缺少网关配置")
    models = parse_models(values.get(old_models, ""), old_name)
    renamed_models, mapping = _renamed_models(old_name, new_name, models)
    new_url, new_key, new_models = keys_of(new_name)
    changes: dict[str, str] = {
        new_url: values[old_url],
        new_models: encode_models(renamed_models),
    }
    secret_keys: set[str] = set()
    if old_key in values:
        # 快照里是解密后的明文：写新键时重新加密（`store.write` 的 secret_keys）。
        changes[new_key] = values[old_key]
        secret_keys.add(new_key)
    # `_TIMEOUT_SEC` 等可选键跟着搬；`_MODEL` 已废弃，不带到新名字上。
    old_prefix = f"LLM_{old_name.upper()}_"
    for key in old_keys:
        suffix = key[len(old_prefix) :]
        if suffix in ("MODEL", "MODELS", "API_KEY", "BASE_URL") or key not in values:
            continue
        changes[f"LLM_{new_name.upper()}_{suffix}"] = values[key]

    chain = read_model_chain(values)
    renamed_chain = _renamed_chain(old_name, new_name, chain, mapping)
    changes[MODEL_CHAIN_KEY] = encode_model_chain(renamed_chain)

    await runtime_store.write(
        session, changes, secret_keys=secret_keys, actor=actor, removals=old_keys
    )
    await get_resolver().refresh(force=True)
    return RenameResult(
        provider=_provider_out(new_name, get_resolver().values()),
        model_ids=mapping,
        chain=renamed_chain,
    )


async def sync_random_settings_after_rename(
    session: AsyncSession,
    old_name: str,
    result: RenameResult,
    *,
    actor: str,
) -> str:
    """把 `app_meta.llm.random_rewrite.model` 里的旧前缀改到新供应商。"""
    entry = await get_json(session, RANDOM_REWRITE_META_KEY)
    if not isinstance(entry, dict):
        return ""
    model = entry.get("model")
    if not isinstance(model, str):
        return ""
    renamed = renamed_model_reference(model, old_name, result.provider.name)
    if renamed is None:
        return ""
    written = await set_json(
        session,
        RANDOM_REWRITE_META_KEY,
        {**entry, "model": renamed},
        actor=actor,
        detail=f"供应商 {old_name} 改名为 {result.provider.name}",
    )
    if not written:
        # 改名已经落库（`rename_provider` 自己提交过），这里的模型引用没同步上
        # → 随机改写会拿着一个已经不存在的模型 id 去调用。不能悄悄放过：
        # 抛出去，让调用方知道这次改名只做了一半。
        raise Conflict(
            "供应商改名已生效，但运行期随机改写配置的模型引用没能同步（写入冲突）；"
            "请手工核对 app_meta.llm.random_rewrite"
        )
    await session.commit()
    return renamed


async def migrate_legacy_default(
    session: AsyncSession, target_name: str = "primary", *, actor: str = _CLI_ACTOR
) -> RenameResult:
    """把旧 default 的 LLM_* / llm/* 迁到具名供应商（写数据库，不写回 `.env`）。"""
    target = normalize_provider_name(target_name)
    # 旧键只在 `.env` 文件里：这是一次性迁移，运行时路径不读文件。
    file_values = read_file_values()
    values = await _fresh_values()
    conflicts = [
        key
        for key in all_keys_of(target)
        if key in values or key in os.environ or key in file_values
    ]
    if conflicts:
        raise ValueError("目标供应商名已存在：" + target)

    legacy_base = (
        "LLM_DEFAULT_BASE_URL" if "LLM_DEFAULT_BASE_URL" in file_values else "LLM_BASE_URL"
    )
    legacy_prefix = "LLM_DEFAULT_" if legacy_base == "LLM_DEFAULT_BASE_URL" else "LLM_"
    legacy_keys = (
        f"{legacy_prefix}BASE_URL",
        f"{legacy_prefix}API_KEY",
        f"{legacy_prefix}MODELS",
        f"{legacy_prefix}MODEL",
        f"{legacy_prefix}TIMEOUT_SEC",
    )
    if not any(key in file_values for key in legacy_keys):
        raise ValueError("没有可迁移的 default 配置")
    env_legacy = [key for key in legacy_keys if key in os.environ]
    if env_legacy:
        raise ValueError("这些项由进程环境变量提供，不能迁移：" + "、".join(sorted(env_legacy)))
    if MODEL_CHAIN_KEY in os.environ:
        raise ValueError(f"模型优先链由进程环境变量提供，不能迁移：{MODEL_CHAIN_KEY}")

    base_url = validate_base_url(
        validate_env_value("网关地址", file_values.get(legacy_keys[0], ""))
    )
    api_key = file_values.get(legacy_keys[1], "")
    entries = parse_model_entries(file_values.get(legacy_keys[2], ""))
    if not entries and file_values.get(legacy_keys[3], "").strip():
        # 旧 V1 只配了单值 LLM_MODEL：仅用它**派生**一条映射，不再把
        # `_MODEL` 写到新供应商（具名供应商的 `_MODEL` 已废弃）。
        upstream = file_values[legacy_keys[3]].strip()
        slug = re.sub(r"[^a-z0-9]+", "-", upstream.lower()).strip("-") or "default"
        entries = ((f"llm/{slug}", upstream),)
    new_models: list[ModelMapping] = []
    mapping: dict[str, str] = {}
    seen_ids: set[str] = set()
    for source_id, upstream in entries:
        model_id = source_id
        if model_id == "llm/default":
            # 旧默认档把「默认模型」本身也写进了映射表。迁移后没有叫
            # default 的普通模型，按上游名派生一个稳定 id。
            model_id = f"llm/{_slug_upstream(upstream)}"
        if model_id.startswith("llm/"):
            new_id = f"{target}/{model_id[4:]}"
        elif "/" not in model_id:
            new_id = f"{target}/{model_id}"
        else:
            raise ValueError(f"default 配置里出现其它供应商的模型：{model_id}")
        if new_id in seen_ids:
            raise ValueError(f"迁移后模型 id 重复：{new_id}")
        seen_ids.add(new_id)
        if source_id != "llm/default":
            # llm/default 是「走整条链」的别名，不能收窄成某个具体模型：
            # 运行期引用保持原样，只同步具体的 llm/* id。
            mapping[source_id] = new_id
        new_models.append(ModelMapping(new_id, upstream))
    if not new_models:
        raise ValueError("default 配置没有模型，无法确定默认模型")

    # 链以库里的为准；库里还没有就从文件里的旧键换算。
    raw_chain = values.get(MODEL_CHAIN_KEY, file_values.get(MODEL_CHAIN_KEY, ""))
    chain = _rewrite_chain_for_migration(raw_chain, target, new_models)
    new_url, new_key, new_models_key = keys_of(target)
    changes: dict[str, str] = {
        new_url: base_url,
        new_models_key: encode_models(tuple(new_models)),
        MODEL_CHAIN_KEY: encode_model_chain(chain),
    }
    secret_keys: set[str] = set()
    if api_key.strip():
        changes[new_key] = validate_env_value("密钥", api_key)
        secret_keys.add(new_key)
    if file_values.get(legacy_keys[4], "").strip():
        changes[f"LLM_{target.upper()}_TIMEOUT_SEC"] = file_values[legacy_keys[4]]
    overridden = [key for key in changes if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能迁移：" + "、".join(sorted(overridden)))

    # 库里若残留旧 default 键（曾导入过），一并清掉；`.env` 文件不动。
    removals = {key for key in (*legacy_keys, "LLM_MODEL") if key in values}
    await runtime_store.write(
        session, changes, secret_keys=secret_keys, actor=actor, removals=removals
    )
    await get_resolver().refresh(force=True)
    return RenameResult(
        provider=_provider_out(target, get_resolver().values()),
        model_ids=mapping,
        chain=chain,
    )


__all__ = [
    "RenameResult",
    "migrate_legacy_default",
    "rename_provider",
    "sync_random_settings_after_rename",
]
