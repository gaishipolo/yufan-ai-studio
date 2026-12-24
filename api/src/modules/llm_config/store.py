"""LLM 供应商配置的读写：运行时快照（`runtime_settings` 表）。

形状（每个供应商一组，名字由用户在页面上定，必须是 `[a-z][a-z0-9_]*`）：

```
LLM_<NAME>_BASE_URL=https://.../v1
LLM_<NAME>_API_KEY=...
LLM_<NAME>_MODELS=[{"id":"<name>/flash","upstream":"..."}]
```

所有供应商都带名字，不再有特殊的 `default` 供应商。历史 `LLM_*` / `llm/*`
通过一次性迁移命令转成具名供应商（默认 `primary`）。

平台模型 id 必须带供应商前缀：`<name>/*`。运行时按前缀路由到
`LLM_<NAME>_*`。另有一个**全局**键 `LLM_MODEL_CHAIN`：平台模型 id 的有序
数组，第一项为默认模型，`llm/default` 调用失败时按顺序降级。

为什么不用一张 JSON 大键：运维页的密钥脱敏、字段发现、`runtime_settings` 的
逐键加密都按「一个键一个值」工作。

## 读与写

读取走 `infra/llm/providers/source.py`（页面与运行时共用一份解析）；本文件只做
**页面侧**的组装与校验、以及**写入**。

写入 = `infra.runtime_settings.store.write`：密钥按 `secret_keys` 加密、revision
CAS、upsert 与删除在同一事务。因此这里不再有「整份文件读-改-写」的锁，也不
再写 `.env` —— `.env` 只在 `llm-migrate-default` 一次性迁移里被**读**。

读取函数一律要求显式的 `values`（`get_resolver().values()`）：不传就摸进程
状态的默认值会让页面、运行时、写路径各读一份快照。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm.providers import source as provider_source
from infra.llm.providers.openai_compatible import get_llm_settings
from infra.llm.providers.source import (
    DEFAULT_CAPABILITIES,
    MAX_CHAIN,
    MAX_MODELS,
    MODEL_CHAIN_KEY,
    ModelSpec,
    all_keys_of,
    discover_provider_names,
    effective,
    encode_model_chain,
    keys_of,
    normalize_model_chain,
    normalize_model_id,
    normalize_provider_name,
    parse_model_chain,
    parse_model_specs,
    provider_of,
)
from infra.runtime_settings import store as runtime_store
from infra.runtime_settings.resolve import get_resolver

_MAX_VALUE_LEN = 2048
_MASK_EDGE = 2

__all__ = [
    "MAX_CHAIN",
    "MAX_MODELS",
    "MODEL_CHAIN_KEY",
    "ModelMapping",
    "ProviderListOut",
    "ProviderOut",
    "credentials_of",
    "delete_provider",
    "keys_of",
    "list_providers",
    "normalize_model_id",
    "normalize_name",
    "read_model_chain",
    "save_model_chain",
    "save_provider",
    "validate_base_url",
    "validate_env_value",
]


def normalize_name(raw: str) -> str:
    return normalize_provider_name(raw)


def secret_fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:_MASK_EDGE]}***{value[-_MASK_EDGE:]}"


#: 平台 id → 上游 model 名 + 能力标记。形状只有一份（`ModelSpec`）：能力的
#: 校验与收敛在构造时做一次，页面读写、落盘与运行时加载不会各解释一套。
#: 页面侧沿用历史名字 `ModelMapping`，既有调用点不必跟着改。
ModelMapping = ModelSpec


@dataclass(frozen=True, slots=True)
class ProviderOut:
    name: str
    base_url: str
    api_key_configured: bool
    api_key_masked: str
    api_key_fingerprint: str
    models: tuple[ModelMapping, ...]
    source: str  # environment / database / default
    #: 该供应商自己的配置错误（目前只有模型列表解析）。页面展示它，
    #: 但其它供应商照常返回——一个坏键不能把整个配置页变成 500。
    config_error: str = ""


@dataclass(frozen=True, slots=True)
class ProviderListOut:
    providers: tuple[ProviderOut, ...]


def parse_models(raw: str, provider_name: str) -> tuple[ModelMapping, ...]:
    if not raw.strip():
        return ()
    if not raw.lstrip().startswith("["):
        raise ValueError(f"供应商 {provider_name} 的模型列表必须是 JSON 数组")
    specs = parse_model_specs(raw)
    result: list[ModelMapping] = []
    seen: set[str] = set()
    for spec in specs:
        model_id = normalize_model_id(provider_name, spec.id)
        if model_id in seen:
            raise ValueError(f"模型 id 重复：{model_id}")
        seen.add(model_id)
        result.append(
            ModelMapping(
                model_id,
                spec.upstream,
                spec.capabilities,
                spec.input_price_per_mtok,
                spec.output_price_per_mtok,
                spec.thinking,
            )
        )
    return tuple(result)


def _normalize_models(
    provider_name: str, models: Sequence[ModelMapping]
) -> tuple[ModelMapping, ...]:
    result: list[ModelMapping] = []
    seen: set[str] = set()
    for model in models:
        model_id = normalize_model_id(provider_name, model.id)
        upstream = model.upstream.strip()
        if not upstream:
            raise ValueError(f"模型 {model_id} 的上游名不能为空")
        if model_id in seen:
            raise ValueError(f"模型 id 重复：{model_id}")
        seen.add(model_id)
        # 能力、单价与思考开关已在 `ModelSpec` 构造时校验过；这里只保留它们，别在保存路径丢掉。
        result.append(
            ModelMapping(
                model_id,
                upstream,
                model.capabilities,
                model.input_price_per_mtok,
                model.output_price_per_mtok,
                model.thinking,
            )
        )
    return tuple(result)


def credentials_of(name: str, values: Mapping[str, str]) -> tuple[str, str]:
    """取某个供应商的 (base_url, api_key) 明文，仅供服务端内部调用。

    明文不进任何出参 —— 页面拿到的只有掩码与指纹。
    """
    return provider_source.credentials_of(normalize_name(name), values)


def _provider_out(name: str, values: Mapping[str, str]) -> ProviderOut:
    """按生效值组装一个供应商。来源取**网关**那一项：它决定这家从哪来。"""
    url_key, key_key, models_key = keys_of(name)
    base_url, source = effective(url_key, values)
    api_key, _ = effective(key_key, values)
    models_raw, _ = effective(models_key, values)
    try:
        models = parse_models(models_raw, name)
        config_error = ""
    except ValueError as exc:
        # 一个供应商的坏模型列表不能把整个页面变成 500；运行时加载
        # 该供应商时会明确 400（见 load_provider）。
        models = ()
        config_error = f"{models_key}：{exc}"
    return ProviderOut(
        name=name,
        base_url=base_url,
        api_key_configured=bool(api_key),
        api_key_masked=mask_secret(api_key),
        api_key_fingerprint=secret_fingerprint(api_key) if api_key else "",
        models=models,
        source=source,
        config_error=config_error,
    )


def list_providers(values: Mapping[str, str]) -> ProviderListOut:
    """列出所有供应商的生效配置（env > 快照 > 默认）。

    纯函数：只读传进来的快照。页面读 `get_resolver().values()`，测试喂一个
    dict 即可，不必起数据库。
    """
    return ProviderListOut(
        tuple(_provider_out(name, values) for name in discover_provider_names(values))
    )


def read_model_chain(values: Mapping[str, str]) -> tuple[str, ...]:
    """读取全局默认模型/降级链；坏 JSON 抛 `ValueError`。"""
    raw, _ = effective(MODEL_CHAIN_KEY, values)
    return parse_model_chain(raw)


def encode_models(models: Sequence[ModelMapping]) -> str:
    """模型表落盘形状：``[{id, upstream, capabilities?, 单价字段?, thinking?}]``。

    单价字段为 ``input_price_per_mtok`` / ``output_price_per_mtok``。

    能力就是默认的「文本」时不写这个字段、单价未配置时不写、思考开关为默认开启
    时不写，历史配置与默认配置落盘后字节不变，页面保存一次也不会因为补了个默认值
    而产生无意义的 diff。
    """
    items: list[dict[str, object]] = []
    for model in models:
        item: dict[str, object] = {"id": model.id, "upstream": model.upstream}
        if model.capabilities != DEFAULT_CAPABILITIES:
            item["capabilities"] = list(model.capabilities)
        if model.input_price_per_mtok is not None:
            item["input_price_per_mtok"] = model.input_price_per_mtok
        if model.output_price_per_mtok is not None:
            item["output_price_per_mtok"] = model.output_price_per_mtok
        if not model.thinking:
            item["thinking"] = False
        items.append(item)
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


def validate_env_value(label: str, value: str, *, max_len: int = _MAX_VALUE_LEN) -> str:
    if len(value) > max_len:
        raise ValueError(f"{label} 超过 {max_len} 字符")
    if any(ch in value for ch in ("\n", "\r", "\x00")):
        raise ValueError(f"{label} 不能包含换行或空字符")
    return value.strip()


def validate_base_url(url: str) -> str:
    """必须公网 http(s) 地址，带版本路径。

    复用 `infra.http.validate_public_url`（与运维页网关字段同一口径），
    不在这里另写一份 SSRF 判断 —— 两处规则漂移过一次就够。
    """
    from urllib.parse import urlparse

    from infra.http import validate_public_url

    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("网关地址必须是完整的 http(s) URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("网关地址不能带账号、查询串或片段")

    host = (parts.hostname or "").lower()
    netloc = parts.netloc.rsplit("@", 1)[-1].lower()
    # `LLM_ALLOWED_HOSTS` 是 bootstrap 级配置：允许保留 `.env` 兜底（见
    # `LLMSettings.allowed_host_set`），不必进数据库。
    allowed = get_llm_settings().allowed_host_set()
    # 白名单是**额外**放行，不是替换公网校验：没登记的主机仍按公网规则校验。
    if host not in allowed and netloc not in allowed:
        try:
            validate_public_url(url)
        except ValueError as exc:
            raise ValueError(
                f"{exc}；如果这是私网/本机网关，请把主机加入 LLM_ALLOWED_HOSTS"
            ) from exc
    return url.rstrip("/")


async def _fresh_values() -> Mapping[str, str]:
    """写入前对齐一次快照。

    剪链、校验都基于快照；拿一份旧快照写回会覆盖别人的新改动（CAS 只守
    revision，不守我们读到的内容）。库不可用时这里抛 `ConfigUnavailable`，
    由 router 转 503 —— 不写、也不假装写成功。
    """
    resolver = get_resolver()
    await resolver.refresh()
    return resolver.values()


def _prune_chain(
    changes: dict[str, str],
    name: str,
    models: Sequence[ModelMapping],
    values: Mapping[str, str],
) -> None:
    """供应商的模型变了/被删了，链里不能再留着它。

    环境变量提供的链改不了，跳过；链本身坏了也不阻断本次供应商保存。
    """
    if MODEL_CHAIN_KEY in os.environ:
        return
    try:
        chain = read_model_chain(values)
    except ValueError:
        return
    if not chain:
        return
    available = {model.id for model in models}
    kept: list[str] = []
    for model_id in chain:
        try:
            owner = provider_of(model_id)
        except ValueError:
            # 旧 llm/* 等无效 id 不归本次保存处理；留给迁移命令统一处理。
            kept.append(model_id)
            continue
        if not (owner == name and model_id not in available):
            kept.append(model_id)
    remaining = tuple(kept)
    if remaining != chain:
        changes[MODEL_CHAIN_KEY] = encode_model_chain(remaining)


async def save_provider(
    session: AsyncSession,
    name: str,
    *,
    base_url: str,
    api_key: str,
    models: tuple[ModelMapping, ...],
    actor: str,
) -> ProviderOut:
    """新增或更新一个供应商。api_key 留空 = 不改已有的密钥。"""
    name = normalize_name(name)
    if len(models) > MAX_MODELS:
        raise ValueError(f"模型最多 {MAX_MODELS} 个")
    models = _normalize_models(name, models)
    clean_url = validate_base_url(validate_env_value("网关地址", base_url))
    url_key, key_key, models_key = keys_of(name)
    changes: dict[str, str] = {url_key: clean_url, models_key: encode_models(models)}
    secret_keys: set[str] = set()
    if api_key.strip():
        changes[key_key] = validate_env_value("密钥", api_key)
        secret_keys.add(key_key)
    # 环境变量提供的项写了也不生效，明确拒绝，不骗用户。
    overridden = [key for key in changes if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能在页面改：" + "、".join(sorted(overridden)))

    values = await _fresh_values()
    _prune_chain(changes, name, models, values)
    await runtime_store.write(session, changes, secret_keys=secret_keys, actor=actor)
    await get_resolver().refresh(force=True)
    # 状态要给的是**生效值**：环境变量优先于数据库。只看 changes 会把
    # 「页面没改、但 env 注入了一把新 key」显示成旧指纹，运维据此误判没换密钥。
    return _provider_out(name, get_resolver().values())


async def delete_provider(session: AsyncSession, name: str, actor: str) -> None:
    """删除一个供应商的全部键（含已废弃的 `_MODEL` / `_TIMEOUT_SEC`）。

    按**精确键名**清，不能用 `LLM_<NAME>_` 前缀：`alpha` 与 `alpha_two`
    共享前缀，前缀删除会把兄弟供应商一起搬走。剪链与删除同一事务。
    """
    name = normalize_name(name)
    keys = set(all_keys_of(name))
    overridden = [key for key in keys if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能删除：" + "、".join(sorted(overridden)))
    values = await _fresh_values()
    if not any(key in values for key in keys):
        raise ValueError(f"供应商 {name} 不存在")
    changes: dict[str, str] = {}
    _prune_chain(changes, name, (), values)
    await runtime_store.write(
        session, changes, secret_keys=set(), actor=actor, removals=keys
    )
    await get_resolver().refresh(force=True)


def _normalize_chain(models: Sequence[str]) -> tuple[str, ...]:
    # 语法只留一处（`normalize_model_chain`）：保存、运行时解析、迁移同口径。
    return normalize_model_chain([str(raw) for raw in models], label="模型优先链")


async def save_model_chain(
    session: AsyncSession, models: Sequence[str], actor: str
) -> tuple[str, ...]:
    """保存默认模型/降级顺序；每个 id 必须已存在于某个供应商的模型映射里。

    校验与写入都在数据库之上：读到旧快照会误拒刚存进来的模型，所以先对齐
    一次 revision。
    """
    chain = _normalize_chain(models)
    if MODEL_CHAIN_KEY in os.environ:
        raise ValueError(f"这些项由进程环境变量提供，不能在页面改：{MODEL_CHAIN_KEY}")
    values = await _fresh_values()
    current = {
        model.id for provider in list_providers(values).providers for model in provider.models
    }
    unknown = [model_id for model_id in chain if model_id not in current]
    if unknown:
        raise ValueError("这些模型不在任何供应商的模型映射里：" + "、".join(unknown))
    await runtime_store.write(
        session,
        {MODEL_CHAIN_KEY: validate_env_value("模型优先链", encode_model_chain(chain))},
        secret_keys=set(),
        actor=actor,
    )
    await get_resolver().refresh(force=True)
    return chain
