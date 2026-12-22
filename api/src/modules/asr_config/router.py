"""语音识别配置页 REST：供应商 CRUD + 默认/降级顺序。

配置读写落在运行时配置库（加密密钥、revision CAS），写后立即刷新快照，
下一次转写请求即生效。错误映射与 LLM 配置页一致：
- 校验失败 / 缺主密钥 / 解密失败 → 400
- 写入 CAS 冲突 → 409
- 快照不可用 → 503
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Annotated

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends

from api.deps import SessionDep, rate_limit, require
from core.audit import record as audit
from core.config import settings as app_settings
from core.context import CurrentUser
from core.exceptions import BadRequest, InvalidState, Unavailable
from core.response import ApiResponse
from infra.asr import recent_fallbacks, runtime_asr_status
from infra.asr.registry import local_provider_status, resolve_chain
from infra.runtime_settings.crypto import SecretKeyMissing
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver
from infra.runtime_settings.store import RuntimeConflict
from modules.asr_config.schema import (
    AsrChainIn,
    AsrFallbackOut,
    AsrHttpConfigIn,
    AsrLocalStatusOut,
    AsrProviderOut,
    AsrProviderSaveIn,
    AsrProvidersOut,
    AsrStatusOut,
)
from modules.asr_config.store import (
    ProviderRecord,
    delete_provider,
    list_providers,
    save_chain,
    save_provider,
)

router = APIRouter(prefix="/asr-config", tags=["语音识别配置"])

ReadDep = Annotated[CurrentUser, Depends(require("asr_config:read"))]
WriteDep = Annotated[CurrentUser, Depends(require("asr_config:write"))]


async def _snapshot() -> Mapping[str, str]:
    try:
        await get_resolver().refresh()
    except ConfigUnavailable as exc:
        raise Unavailable(str(exc)) from exc
    except (SecretKeyMissing, InvalidTag) as exc:
        raise Unavailable("运行时配置无法解密，请检查 CONFIG_SECRET_KEY") from exc
    return get_resolver().values()


@contextmanager
def _write_errors() -> Iterator[None]:
    try:
        yield
    except SecretKeyMissing as exc:
        raise BadRequest(str(exc)) from exc
    except InvalidTag as exc:
        raise BadRequest("密钥解密失败：CONFIG_SECRET_KEY 可能已变更") from exc
    except RuntimeConflict as exc:
        raise InvalidState(str(exc)) from exc
    except ConfigUnavailable as exc:
        raise Unavailable(str(exc)) from exc
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc


def _provider_out(record: ProviderRecord) -> AsrProviderOut:
    return AsrProviderOut(
        name=record.name,
        source=record.source,
        config=AsrHttpConfigIn(**record.config) if record.config is not None else None,
        config_error=record.config_error,
        available=record.available,
        reason=record.reason,
        model=record.model,
        model_version=record.model_version,
        language=record.language,
        api_key_configured=record.api_key_configured,
        api_key_masked=record.api_key_masked,
        api_key_fingerprint=record.api_key_fingerprint,
    )


def _providers_out(values: Mapping[str, str]) -> AsrProvidersOut:
    chain, chain_error = resolve_chain(values, app_settings)
    status = runtime_asr_status()
    local = local_provider_status(app_settings)
    return AsrProvidersOut(
        providers=[_provider_out(item) for item in list_providers(values)],
        chain=list(chain),
        chain_error=chain_error,
        status=AsrStatusOut(
            provider=status.provider,
            available=status.available,
            reason=status.reason,
            model=status.model,
            model_version=status.model_version,
            language=status.language,
            chain=list(status.chain),
        ),
        local=AsrLocalStatusOut(
            available=local.available,
            reason=local.reason,
            model=local.model,
            model_version=local.model_version,
            language=local.language,
        ),
        recent_fallbacks=[AsrFallbackOut(**item) for item in recent_fallbacks()],
    )


@router.get("/providers", summary="列出语音识别供应商与降级链（密钥脱敏）")
async def get_providers(actor: ReadDep) -> ApiResponse[AsrProvidersOut]:
    values = await _snapshot()
    return ApiResponse.ok(_providers_out(values))


@router.put("/providers", summary="新增或更新语音识别供应商，下一次转写即生效")
async def put_provider(
    payload: AsrProviderSaveIn,
    session: SessionDep,
    actor: WriteDep,
    _: None = Depends(
        rate_limit("asr_config.write", limit=app_settings.rate_limit_default_per_min)
    ),
) -> ApiResponse[AsrProviderOut]:
    with _write_errors():
        record = await save_provider(
            session,
            payload.name,
            config=payload.config.model_dump(),
            api_key=payload.api_key,
            actor=actor.id,
        )
    await audit(
        "asr_config.provider.save",
        actor_id=actor.id,
        target_type="asr_provider",
        target_id=record.name,
        detail={
            "mode": payload.config.mode,
            "model": payload.config.model,
            "url": payload.config.url,
            "api_key_changed": bool(payload.api_key.strip()),
        },
    )
    return ApiResponse.ok(_provider_out(record))


@router.delete("/providers/{name}", summary="删除语音识别供应商配置")
async def remove_provider(
    name: str,
    session: SessionDep,
    actor: WriteDep,
    _: None = Depends(
        rate_limit("asr_config.write", limit=app_settings.rate_limit_default_per_min)
    ),
) -> ApiResponse[AsrProvidersOut]:
    with _write_errors():
        await delete_provider(session, name, actor=actor.id)
    await audit(
        "asr_config.provider.delete",
        actor_id=actor.id,
        target_type="asr_provider",
        target_id=name,
    )
    values = get_resolver().values()
    return ApiResponse.ok(_providers_out(values))


@router.put("/chain", summary="保存默认供应商与降级顺序（第一项为默认）")
async def put_chain(
    payload: AsrChainIn,
    session: SessionDep,
    actor: WriteDep,
    _: None = Depends(
        rate_limit("asr_config.write", limit=app_settings.rate_limit_default_per_min)
    ),
) -> ApiResponse[AsrProvidersOut]:
    with _write_errors():
        chain = await save_chain(session, payload.providers, actor.id)
    await audit(
        "asr_config.chain.save",
        actor_id=actor.id,
        target_type="asr_provider_chain",
        detail={"providers": len(chain), "default": chain[0] if chain else ""},
    )
    values = get_resolver().values()
    return ApiResponse.ok(_providers_out(values))
