"""LLM 供应商配置的持久化：解析 / 写回 `api/.env` 里的扁平键。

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

为什么不用一张 JSON 大键：`runtime_config.apply_updates` 的密钥脱敏、
`.env.example` 对齐、运维页字段发现全按「一个键一个值」工作。

读取逻辑在 `infra/llm/providers/source.py`：页面与运行时必须读同一份解析，
否则就是又一次断链。读取用运行时快照（数据库，env 优先），本文件只负责**写**
（目前仍写 `.env`）与页面侧校验。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from infra.atomic_file import atomic_write_text
from infra.env_lock import env_write_lock
from infra.llm.providers import source as provider_source
from infra.llm.providers.openai_compatible import get_llm_settings
from infra.llm.providers.source import (
    MAX_CHAIN,
    MAX_MODELS,
    all_keys_of,
    discover_provider_names,
    effective,
    encode_model_chain,
    keys_of,
    normalize_model_chain,
    normalize_model_id,
    normalize_provider_name,
    parse_model_chain,
    parse_model_entries,
    provider_keys,
    provider_of,
    read_file_values,
    read_lines,
)

ENV_LINE_RE = provider_source.LINE_RE
_MAX_VALUE_LEN = 2048
#: 模型表允许更长：100 个映射的 JSON 很容易超过 2048，不能一边说最多 100 个
#: 一边在 20 个时因行长拒绝。
_MAX_MODELS_VALUE_LEN = 32 * 1024
_MASK_EDGE = 2

#: 默认模型 + 降级链的全局键。
MODEL_CHAIN_KEY = "LLM_MODEL_CHAIN"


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


@dataclass(frozen=True, slots=True)
class ModelMapping:
    """平台 id → 上游 model 名。"""

    id: str
    upstream: str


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
    entries = parse_model_entries(raw)
    result: list[ModelMapping] = []
    seen: set[str] = set()
    for raw_id, upstream in entries:
        model_id = normalize_model_id(provider_name, raw_id)
        if model_id in seen:
            raise ValueError(f"模型 id 重复：{model_id}")
        seen.add(model_id)
        result.append(ModelMapping(model_id, upstream))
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
        result.append(ModelMapping(model_id, upstream))
    return tuple(result)


def credentials_of(
    name: str, values: Mapping[str, str] | None = None
) -> tuple[str, str]:
    """取某个供应商的 (base_url, api_key) 明文，仅供服务端内部调用。

    明文不进任何出参 —— 页面拿到的只有掩码与指纹。`values` 语义同
    `provider_source.credentials_of`：`None` = 当前运行时快照。
    """
    return provider_source.credentials_of(normalize_name(name), values)


def list_providers(values: Mapping[str, str] | None = None) -> ProviderListOut:
    """列出所有供应商的生效配置（env > 快照 > 默认）。

    `values` 是运行时配置快照；`None` 表示当前进程快照。写成显式参数是为了
    让「读页面的值」与「读运行时的值」在测试里能用同一个 dict 钉死，而不是
    各自去摸进程状态。
    """
    source = provider_source.snapshot() if values is None else values
    providers: list[ProviderOut] = []
    for name in discover_provider_names(source):
        url_key, key_key, models_key = provider_keys(name)
        base_url, origin = effective(url_key, source)
        api_key, _ = effective(key_key, source)
        models_raw, _ = effective(models_key, source)
        try:
            models = parse_models(models_raw, name)
            config_error = ""
        except ValueError as exc:
            # 一个供应商的坏模型列表不能把整个页面变成 500；运行时加载
            # 该供应商时会明确 400（见 load_provider）。
            models = ()
            config_error = f"{models_key}：{exc}"
        providers.append(
            ProviderOut(
                name=name,
                base_url=base_url,
                api_key_configured=bool(api_key),
                api_key_masked=mask_secret(api_key),
                api_key_fingerprint=secret_fingerprint(api_key) if api_key else "",
                models=models,
                source=origin,
                config_error=config_error,
            )
        )
    return ProviderListOut(tuple(providers))


def read_model_chain(values: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """读取全局默认模型/降级链；坏 JSON 抛 `ValueError`。"""
    raw, _ = effective(MODEL_CHAIN_KEY, values)
    return parse_model_chain(raw)


def _safe_read_chain() -> tuple[str, ...]:
    """写供应商时剪链用：链坏了不该阻断本次供应商保存。

    写入路径仍落在 `.env`（Task 7 才切数据库），所以这里显式读文件值，
    不能跟着 `read_model_chain()` 的默认快照走 —— 否则剪的是库里的链、
    写的是文件里的链，两边越来越不一致。
    """
    try:
        return read_model_chain(read_file_values())
    except ValueError:
        return ()




def encode_models(models: Sequence[ModelMapping]) -> str:
    return json.dumps(
        [{"id": model.id, "upstream": model.upstream} for model in models],
        ensure_ascii=False,
        separators=(",", ":"),
    )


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


def _prune_chain(changes: dict[str, str], name: str, models: Sequence[ModelMapping]) -> None:
    """供应商的模型变了/被删了，链里不能再留着它。

    环境变量提供的链改不了，跳过；链本身坏了也不阻断本次供应商保存。
    """
    if MODEL_CHAIN_KEY in os.environ:
        return
    chain = _safe_read_chain()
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


def save_provider(
    name: str,
    *,
    base_url: str,
    api_key: str,
    models: tuple[ModelMapping, ...],
) -> ProviderOut:
    """新增或更新一个供应商。api_key 留空 = 不改已有的密钥。"""
    name = normalize_name(name)
    if len(models) > MAX_MODELS:
        raise ValueError(f"模型最多 {MAX_MODELS} 个")
    models = _normalize_models(name, models)
    clean_url = validate_base_url(validate_env_value("网关地址", base_url))
    # 读-改-写整段加锁：另一个页面/进程同时保存时不能丢更新。
    with env_write_lock():
        return _save_provider_locked(
            name=name, clean_url=clean_url, api_key=api_key, models=models
        )


def _save_provider_locked(
    *,
    name: str,
    clean_url: str,
    api_key: str,
    models: tuple[ModelMapping, ...],
) -> ProviderOut:
    lines = read_lines()
    before = read_file_values()
    url_key, key_key, models_key = keys_of(name)

    changes: dict[str, str] = {url_key: clean_url}

    if api_key.strip():
        changes[key_key] = validate_env_value("密钥", api_key)
    elif key_key in before and not os.environ.get(key_key):
        # 留空 = 不改；但只有 .env 里有值、且不被环境变量覆盖时才成立
        pass

    changes[models_key] = validate_env_value(
        "模型列表", encode_models(models), max_len=_MAX_MODELS_VALUE_LEN
    )
    _prune_chain(changes, name, models)

    # 环境变量提供的项写了也不生效，明确拒绝，不骗用户。
    overridden = [k for k in changes if k in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能在页面改：" + "、".join(sorted(overridden)))

    write_env_file(replace_env_lines(lines, changes))
    from infra.env_settings import clear_cache

    clear_cache()

    # 状态要给的是**生效值**：环境变量优先于 `.env`。只看 changes 会把
    # 「页面没改、但 env 注入了一把新 key」显示成旧指纹，运维据此误判没换密钥。
    final_key, key_source = provider_source.effective(key_key, before)
    return ProviderOut(
        name=name,
        base_url=clean_url,
        api_key_configured=bool(final_key),
        api_key_masked=mask_secret(final_key),
        api_key_fingerprint=secret_fingerprint(final_key) if final_key else "",
        models=models,
        source=key_source,
        config_error="",
    )


def _normalize_chain(models: Sequence[str]) -> tuple[str, ...]:
    # 语法只留一处（`normalize_model_chain`）：保存、运行时解析、迁移同口径。
    return normalize_model_chain([str(raw) for raw in models], label="模型优先链")


def save_model_chain(models: Sequence[str]) -> tuple[str, ...]:
    """保存默认模型/降级顺序；每个 id 必须已存在于某个供应商的模型映射里。

    校验与写入在同一把锁内完成：否则「列表里还有 → 另一个页面删掉供应商 →
    链写入」会留下指向不存在模型的链。
    """
    chain = _normalize_chain(models)
    if MODEL_CHAIN_KEY in os.environ:
        raise ValueError(f"这些项由进程环境变量提供，不能在页面改：{MODEL_CHAIN_KEY}")

    with env_write_lock():
        current = {
            model.id
            for provider in list_providers(read_file_values()).providers
            for model in provider.models
        }
        unknown = [model_id for model_id in chain if model_id not in current]
        if unknown:
            raise ValueError("这些模型不在任何供应商的模型映射里：" + "、".join(unknown))
        lines = read_lines()
        changes = {MODEL_CHAIN_KEY: validate_env_value("模型优先链", encode_model_chain(chain))}
        write_env_file(replace_env_lines(lines, changes))
        from infra.env_settings import clear_cache

        clear_cache()
    return chain


def delete_provider(name: str) -> None:
    name = normalize_name(name)
    keys = set(all_keys_of(name))
    with env_write_lock():
        lines = read_lines()
        values = read_file_values()
        overridden = [k for k in keys if k in os.environ]
        if overridden:
            raise ValueError(
                "这些项由进程环境变量提供，不能删除：" + "、".join(sorted(overridden))
            )
        if not any(k in values for k in keys):
            raise ValueError(f"供应商 {name} 不存在")
        kept = [
            line
            for line in lines
            if not ((match := ENV_LINE_RE.match(line)) is not None and match.group(1) in keys)
        ]
        changes: dict[str, str] = {}
        _prune_chain(changes, name, ())
        write_env_file(replace_env_lines(kept, changes) if changes else kept)
        from infra.env_settings import clear_cache

        clear_cache()


def replace_env_lines(lines: list[str], changes: dict[str, str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for line in lines:
        match = ENV_LINE_RE.match(line)
        if match is None or match.group(1) not in changes:
            result.append(line)
            continue
        key = match.group(1)
        seen.add(key)
        prefix = "export " if line.lstrip().startswith("export ") else ""
        result.append(f"{prefix}{key}={changes[key]}")
    for key, value in changes.items():
        if key not in seen:
            result.append(f"{key}={value}")
    return result


def write_env_file(lines: list[str]) -> None:
    atomic_write_text(provider_source.env_path(), "\n".join(lines) + "\n")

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
]