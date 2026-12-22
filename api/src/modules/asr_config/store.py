"""语音识别供应商配置的读写：运行时快照（`runtime_settings` 表）。

键形状（与 `infra/asr/registry` 共用同一组常量）：

```
ASR_<NAME>_CONFIG   供应商配置 JSON（非密钥）
ASR_<NAME>_API_KEY  API Key（密钥，加密落库）
ASR_PROVIDER_CHAIN  全局降级顺序（JSON 数组，第一项默认）
```

写入走 `infra.runtime_settings.store.write`（密钥加密、revision CAS、upsert /
删除同事务），写后强制刷新快照，下一次转写请求即生效。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings, get_settings
from infra.asr.registry import (
    LOCAL_PROVIDER,
    MAX_CHAIN,
    PROVIDER_CHAIN_KEY,
    api_key_key,
    config_key,
    configured_provider_names,
    discover_provider_names,
    encode_http_config,
    http_config_to_dict,
    normalize_provider_name,
    parse_chain,
    parse_http_config,
    provider_status,
    read_raw_provider,
    resolve_chain,
)
from infra.runtime_settings import store as runtime_store
from infra.runtime_settings.resolve import get_resolver

_MAX_SECRET_LEN = 2048
_MASK_EDGE = 2

__all__ = [
    "ProviderRecord",
    "delete_provider",
    "effective_chain",
    "list_providers",
    "save_chain",
    "save_provider",
]


@dataclass(frozen=True, slots=True)
class ProviderRecord:
    name: str
    source: str
    config: dict[str, Any] | None
    config_error: str
    available: bool
    reason: str
    model: str
    model_version: str
    language: str
    api_key_configured: bool
    api_key_masked: str
    api_key_fingerprint: str


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:_MASK_EDGE]}***{value[-_MASK_EDGE:]}"


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8] if value else ""


def _validate_secret(value: str) -> str:
    if len(value) > _MAX_SECRET_LEN:
        raise ValueError(f"密钥超过 {_MAX_SECRET_LEN} 字符")
    if any(ch in value for ch in ("\n", "\r", "\x00")):
        raise ValueError("密钥不能包含换行或空字符")
    return value.strip()


def _settings() -> Settings:
    return get_settings()


def list_providers(
    values: Mapping[str, str],
    settings: Settings | None = None,
    *,
    include_environment: bool = False,
) -> list[ProviderRecord]:
    """列出供应商的生效配置（env > 快照）；坏配置只影响自己，不抛异常。"""
    settings = settings or _settings()
    names = (
        configured_provider_names(values)
        if include_environment
        else discover_provider_names(values)
    )
    records: list[ProviderRecord] = []
    for name in names:
        raw_config, raw_key, source = read_raw_provider(name, values)
        status = provider_status(name, values, settings)
        cfg_data: dict[str, Any] | None = None
        config_error = status.config_error
        if raw_config.strip():
            try:
                cfg = parse_http_config(name, raw_config)
                cfg_data = http_config_to_dict(cfg)
            except ValueError as exc:
                config_error = config_error or str(exc)
                cfg_data = None
        records.append(
            ProviderRecord(
                name=name,
                source=source,
                config=cfg_data,
                config_error=config_error,
                available=status.available,
                reason=status.reason,
                model=status.model,
                model_version=status.model_version,
                language=status.language,
                api_key_configured=bool(raw_key),
                api_key_masked=_mask_secret(raw_key),
                api_key_fingerprint=_fingerprint(raw_key),
            )
        )
    return records


def _record_of(name: str, values: Mapping[str, str], settings: Settings) -> ProviderRecord:
    for record in list_providers(values, settings, include_environment=True):
        if record.name == name:
            return record
    raise ValueError(f"语音识别供应商 {name} 不存在")


async def _fresh_values() -> Mapping[str, str]:
    resolver = get_resolver()
    await resolver.refresh()
    return resolver.values()


def _overridden(changes: Mapping[str, str]) -> list[str]:
    return sorted(key for key in changes if key in os.environ)


async def save_provider(
    session: AsyncSession,
    name: str,
    *,
    config: Mapping[str, Any],
    api_key: str,
    actor: str,
) -> ProviderRecord:
    """新增或更新一个云端 ASR 供应商；api_key 留空 = 不改已有密钥。"""
    clean_name = normalize_provider_name(name)
    cfg = parse_http_config(clean_name, dict(config))
    c_key = config_key(clean_name)
    k_key = api_key_key(clean_name)
    changes: dict[str, str] = {c_key: encode_http_config(cfg)}
    secret_keys: set[str] = set()
    if api_key.strip():
        changes[k_key] = _validate_secret(api_key)
        secret_keys.add(k_key)
    overridden = _overridden(changes)
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能在页面改：" + "、".join(overridden))
    await _fresh_values()
    await runtime_store.write(session, changes, secret_keys=secret_keys, actor=actor)
    await get_resolver().refresh(force=True)
    return _record_of(clean_name, get_resolver().values(), _settings())


def _prune_chain(changes: dict[str, str], name: str, values: Mapping[str, str]) -> None:
    """删除供应商时把它从降级链里摘掉；链来自环境变量或本来就坏则不动。"""
    if PROVIDER_CHAIN_KEY in os.environ:
        return
    raw = values.get(PROVIDER_CHAIN_KEY, "")
    if not raw.strip():
        return
    try:
        chain = parse_chain(raw)
    except ValueError:
        return
    if name not in chain:
        return
    remaining = [item for item in chain if item != name]
    changes[PROVIDER_CHAIN_KEY] = json.dumps(remaining, ensure_ascii=False, separators=(",", ":"))


async def delete_provider(session: AsyncSession, name: str, actor: str) -> None:
    clean_name = normalize_provider_name(name)
    keys = {config_key(clean_name), api_key_key(clean_name)}
    overridden = sorted(key for key in keys if key in os.environ)
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能删除：" + "、".join(overridden))
    values = await _fresh_values()
    if not any(key in values for key in keys):
        raise ValueError(f"语音识别供应商 {clean_name} 不存在")
    changes: dict[str, str] = {}
    _prune_chain(changes, clean_name, values)
    await runtime_store.write(
        session, changes, secret_keys=set(), actor=actor, removals=keys
    )
    await get_resolver().refresh(force=True)


async def save_chain(
    session: AsyncSession, providers: Sequence[str], actor: str
) -> tuple[str, ...]:
    """保存默认供应商与降级顺序（第一项默认）；每一项必须是 local 或已配置供应商。

    local 永远在末尾兜底：云端全挂时还能回到本地；传入顺序里没有 local 时自动补上。
    """
    if PROVIDER_CHAIN_KEY in os.environ:
        raise ValueError(f"这些项由进程环境变量提供，不能在页面改：{PROVIDER_CHAIN_KEY}")
    raw = json.dumps([str(item) for item in providers], ensure_ascii=False)
    chain = parse_chain(raw)
    # 本地永远垫底：云端全部失败时还有最后兜底；传入顺序里无论有没有/在什么位置都收尾。
    chain = (*(name for name in chain if name != LOCAL_PROVIDER), LOCAL_PROVIDER)
    if len(chain) > MAX_CHAIN:
        raise ValueError(f"降级链最多 {MAX_CHAIN} 个供应商")
    values = await _fresh_values()
    known = {LOCAL_PROVIDER, *configured_provider_names(values)}
    unknown = [name for name in chain if name not in known]
    if unknown:
        raise ValueError("这些供应商还没有配置：" + "、".join(unknown))
    await runtime_store.write(
        session,
        {PROVIDER_CHAIN_KEY: json.dumps(chain, ensure_ascii=False, separators=(",", ":"))},
        secret_keys=set(),
        actor=actor,
    )
    await get_resolver().refresh(force=True)
    return chain


def effective_chain(values: Mapping[str, str], settings: Settings) -> tuple[tuple[str, ...], str]:
    return resolve_chain(values, settings)
