"""随机档的模型改写：把作者的「未选时文案」交给大模型换一套措辞。

## 这个模块负责什么

1. 选出**可改写**的可选槽位（判据见 `rewritable_slot_keys`）；
2. 拼一次改写请求（system + 一份 JSON 数据，不把整段提示词发出去）；
3. 调 LLM（`complete` 可注入，测试不碰网络）；
4. 严格解析 JSON，再走与作者/使用者**同一条**闸门
   （`slot_text_overrides.apply_slot_text_overrides`）；
5. 转成 `{slot_key: 新文案}`，交给 `compile_for` 填回规格。

## 为什么在这里把上游错误转成 AppError

`infra.llm.complete` 会把上游 401/403 映射成 `Unauthorized/Forbidden`。这两个
异常一旦漏出模板编译接口，前端会把 401 当成「会话失效」，续期后**重放**原请求
—— 续期成功就再调一次模型、重复计费；续期失败直接把用户踢下线。所以随机档
必须在边界把供应商的认证/权限错误、传输错误收口成 `UpstreamError`；模型稿
格式/引用错误仍按 `BadRequest`（400）报，让使用者知道该改的是文案。

## 为什么复用 `apply_slot_text_overrides`

模型稿与使用者改写的检查必须完全一致：存在性、必填/固定、插入点、空值、长度、
自引用、只能引用必定有素材的槽位、残留占位符。另写一套迟早漂移。
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Protocol

import httpx

from core.exceptions import AppError, BadRequest, Forbidden, Unauthorized, UpstreamError
from core.logging import get_logger
from core.template_spec import (
    InputSlot,
    TemplateSpec,
    is_always_filled,
    is_rewritable_slot,
    normalize_text_refs,
    ordered_slots,
    slot_ref_modes,
    slot_refs,
)
from infra.llm import LlmMessage, LlmRequest, LlmResponse
from infra.llm import complete as llm_complete
from infra.llm.json_fence import strip_json_fence
from modules.template_pack.random_config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_SYSTEM_PROMPT,
    DEFAULT_TEMPERATURE,
    RandomRewriteSettings,
    effective_budgets,
)
from modules.template_pack.slot_text_overrides import (
    MAX_SLOT_TEXT_OVERRIDE,
    apply_slot_text_overrides,
)

logger = get_logger(__name__)

#: 可改写原文的总长上限。原文再长，一次请求的输入/输出都会不可控；
#: 正常模板的槽位文案远低于这个数（提示词执行上限本身只有 2000/7000）。
MAX_REWRITE_SOURCE_CHARS = 6000
#: 输出 token 预算的下限 / 上限。按原文总字符数动态算，见 `_token_budget`。
MIN_REWRITE_TOKENS = 800
MAX_REWRITE_TOKENS = DEFAULT_MAX_TOKENS

_TRUNCATED_FINISH_REASONS = frozenset({"length", "max_tokens"})
#: 模型稿不许出现的写法：作者写法、文本编号、带修饰符的引用、编辑器锚点。
_FORBIDDEN_PLACEHOLDER = re.compile(
    r"\{\{\s*(?:Mixed|Text)\b"
    r"|\{\{\s*slot:[a-z0-9_]+\s*[*.]"
    r"|[⟦⟧]",
    re.I,
)


class Completer(Protocol):
    """测试注入的最小接口；生产用 `infra.llm.complete`。"""

    async def __call__(
        self,
        request: LlmRequest,
        *,
        timeout_sec: float | None = None,
        deadline: float | None = None,
    ) -> LlmResponse: ...


@dataclass(frozen=True, slots=True)
class RewriteTarget:
    """一条要改写的兜底文案。"""

    key: str
    label: str
    text: str
    max_chars: int
    refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RewriteTrace:
    """一次改写的完整轨迹。生产只取 overrides，调试台还要展示请求/原文/错误。"""

    spec: TemplateSpec | None
    request: LlmRequest | None
    response: LlmResponse | None
    overrides: Mapping[str, str]
    latency_ms: int
    error: BaseException | None = None





# --------------------------------------------------------------------------- #
# 可改写集合
# --------------------------------------------------------------------------- #
def _normalized_for_rewrite(spec: TemplateSpec) -> TemplateSpec:
    """把提示词与槽位兜底文案里的 `{{Mixed N}}` 换成 `{{slot:key}}`。

    只归一随机档真正会读的字段，**不碰 `random_prompt`**：那是死字段，里面的
    旧写法不该再让随机档失败。`compile_for` 入口已经归一过一次，这里幂等。
    """
    def fix(text: str, where: str) -> str:
        return normalize_text_refs(text, spec, where=where)

    slots = tuple(
        replace(
            slot,
            empty_text=fix(
                slot.empty_text,
                f"槽位「{slot.label.strip() or slot.key}」的未选时文案",
            ),
        )
        for slot in spec.slots
    )
    return replace(spec, prompt=fix(spec.prompt, "提示词"), slots=slots)


def _ordered_slots(spec: TemplateSpec) -> tuple[InputSlot, ...]:
    # 顺序口径只留一份：`position` 相同时按 key，与编译编号一致。
    return ordered_slots(spec)


def _ref_tokens(text: str) -> tuple[str, ...]:
    """把文案里的引用 key 还原成发给模型看的 token 形状。"""
    return tuple(
        sorted(f"{{{{slot:{key}}}}}" for key in slot_refs(text))
    )


def _rewrite_targets(spec: TemplateSpec) -> tuple[RewriteTarget, ...]:
    """按 §4.2 五条判据选可改写槽位，并算出单格长度上限。"""
    modes = slot_ref_modes(spec.prompt)
    targets: list[RewriteTarget] = []
    for slot in _ordered_slots(spec):
        # 五条判据只在 core 定义一次（与前端可用性判据同源）。
        if not is_rewritable_slot(slot, modes):
            continue
        text = slot.empty_text.strip()
        label = slot.label.strip() or slot.key
        targets.append(
            RewriteTarget(
                key=slot.key,
                label=label,
                text=text,
                max_chars=_max_chars(text),
                refs=_ref_tokens(text),
            )
        )
    return tuple(targets)


def rewritable_slot_keys(spec: TemplateSpec) -> tuple[str, ...]:
    """这份模板能交给模型改写的槽位 key（前端可用性判据的后端真值）。

    传进来的 spec 可以还是作者写法（`{{Mixed N}}`）；函数内部先归一。
    """
    return tuple(target.key for target in _rewrite_targets(_normalized_for_rewrite(spec)))


def _max_chars(text: str) -> int:
    return min(
        MAX_SLOT_TEXT_OVERRIDE,
        max(len(text) + 80, math.ceil(len(text) * 1.25)),
    )


def _token_budget(total_chars: int) -> int:
    return min(MAX_REWRITE_TOKENS, max(MIN_REWRITE_TOKENS, math.ceil(total_chars * 1.3) + 200))


# --------------------------------------------------------------------------- #
# 请求与解析
# --------------------------------------------------------------------------- #
def _allowed_refs(spec: TemplateSpec) -> list[str]:
    return [
        f"{{{{slot:{slot.key}}}}}"
        for slot in _ordered_slots(spec)
        if is_always_filled(slot)
    ]


def _build_request(
    targets: tuple[RewriteTarget, ...],
    allowed_refs: list[str],
    *,
    settings: RandomRewriteSettings,
) -> LlmRequest:
    total_chars = sum(len(target.text) for target in targets)
    data = {
        "slots": [
            {
                "key": target.key,
                "label": target.label,
                "text": target.text,
                "refs": list(target.refs),
                "maxChars": target.max_chars,
            }
            for target in targets
        ],
        "allowedRefs": allowed_refs,
    }
    params: dict[str, Any] = dict(settings.extra_params)
    params["temperature"] = settings.temperature
    if settings.max_tokens is not None:
        params["max_tokens"] = settings.max_tokens
    elif "max_tokens" not in params:
        params["max_tokens"] = _token_budget(total_chars)
    return LlmRequest(
        model=settings.model,
        messages=(
            LlmMessage("system", settings.system_prompt),
            LlmMessage(
                "user",
                json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            ),
        ),
        params=params,
        request_id="template-random",
    )


def _parse_response(
    response: LlmResponse,
    targets: tuple[RewriteTarget, ...],
) -> dict[str, str]:
    if response.finish_reason in _TRUNCATED_FINISH_REASONS:
        raise BadRequest("模型输出被截断：请重试，或缩短槽位的未选时文案")
    if response.finish_reason == "content_filter":
        raise BadRequest("模型输出被内容安全策略拦截：请调整槽位的未选时文案")
    if response.finish_reason not in ("", "stop"):
        raise BadRequest(f"模型未正常完成（finish_reason={response.finish_reason}），请重试")

    try:
        data = json.loads(strip_json_fence(response.text))
    except ValueError as exc:
        raise BadRequest("模型改写出来的结果格式不对：不是 JSON") from exc
    if not isinstance(data, dict):
        raise BadRequest("模型改写出来的结果格式不对：顶层不是对象")

    raw_slots = data.get("slots")
    if not isinstance(raw_slots, list):
        raise BadRequest("模型改写出来的结果格式不对：缺少 slots 数组")

    expected = {target.key for target in targets}
    overrides: dict[str, str] = {}
    for item in raw_slots:
        if not isinstance(item, dict):
            raise BadRequest("模型改写出来的结果格式不对：slots 里有非对象")
        key = item.get("key")
        text = item.get("text")
        if not isinstance(key, str) or not isinstance(text, str):
            raise BadRequest("模型改写出来的结果格式不对：key/text 必须是字符串")
        if key in overrides:
            raise BadRequest(f"模型改写出来的结果里槽位重复：{key}")
        if key not in expected:
            raise BadRequest(f"模型改写出来的结果里多出槽位：{key}")
        if _FORBIDDEN_PLACEHOLDER.search(text):
            raise BadRequest(
                f"模型改写出来的槽位「{key}」含有不允许的写法："
                "只能使用 allowedRefs 里的 {{slot:key}} 引用"
            )
        overrides[key] = text.strip()

    missing = sorted(expected - overrides.keys())
    if missing:
        raise BadRequest(f"模型漏改了槽位：{'、'.join(missing)}")
    return overrides


def _check_refs_preserved(
    targets: tuple[RewriteTarget, ...],
    overrides: Mapping[str, str],
) -> None:
    """引用必须与原文**多重集合**一致：key 不变、数量不变。

    只看集合不够：模型把 `{{slot:hero}}` 写两次，集合仍然相同，但编译时会把
    同一张素材插两次。所以按排序后的列表比。
    """
    for target in targets:
        before = tuple(sorted(slot_refs(target.text)))
        after = tuple(sorted(slot_refs(overrides[target.key])))
        if before != after:
            raise BadRequest(
                f"「{target.label}」改写后的槽位引用与原文不一致："
                "必须原样保留原引用，不新增、不删除、不重复"
            )


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def _translate_upstream_error(exc: BaseException) -> UpstreamError:
    if isinstance(exc, Unauthorized):
        return UpstreamError("LLM 供应商认证失败：请检查 LLM 配置页的密钥与模型权限")
    if isinstance(exc, Forbidden):
        return UpstreamError("LLM 供应商无权访问：请检查 LLM 配置页的密钥与模型权限")
    if isinstance(exc, (httpx.ConnectTimeout, httpx.PoolTimeout)):
        return UpstreamError("LLM 连接超时：请求未送达供应商，请稍后重试")
    if isinstance(exc, httpx.TimeoutException):
        return UpstreamError(
            "LLM 响应超时：上游可能已受理并计费，重试前请先确认结果"
        )
    return UpstreamError("LLM 调用失败：无法连接供应商，请稍后重试")


def _prepare_rewrite(spec: TemplateSpec) -> tuple[TemplateSpec, tuple[RewriteTarget, ...]]:
    normalized = _normalized_for_rewrite(spec)
    targets = _rewrite_targets(normalized)
    if not targets:
        raise BadRequest("该模板没有可随机的槽位：请用均衡档，或给可选槽位写未选时文案")

    total_chars = sum(len(target.text) for target in targets)
    if total_chars > MAX_REWRITE_SOURCE_CHARS:
        raise BadRequest(
            f"随机档可改写的文案共 {total_chars} 字，超过上限 "
            f"{MAX_REWRITE_SOURCE_CHARS} 字；请缩短文案，或改用均衡档"
        )
    return normalized, targets


def _elapsed_ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def _success_trace(
    spec: TemplateSpec,
    targets: tuple[RewriteTarget, ...],
    request: LlmRequest,
    response: LlmResponse,
    overrides: Mapping[str, str],
    started: float,
) -> RewriteTrace:
    logger.info(
        "随机档改写完成 template=%s slots=%d model=%s latency_ms=%d "
        "prompt_tokens=%d completion_tokens=%d finish=%s",
        spec.key,
        len(targets),
        response.platform_model,
        _elapsed_ms(started),
        response.usage.prompt_tokens,
        response.usage.completion_tokens,
        response.finish_reason,
    )
    return RewriteTrace(
        spec=spec,
        request=request,
        response=response,
        overrides=dict(overrides),
        latency_ms=_elapsed_ms(started),
    )


async def _run_rewrite(
    spec: TemplateSpec,
    *,
    settings: RandomRewriteSettings,
    complete: Completer,
) -> RewriteTrace:
    """执行一次改写并返回完整轨迹。错误也记录在 trace 里，由调用方决定抛还是展示。

    主模型这一轮失败（调用异常或输出不可用）且配置了备用模型时，用备用模型再试一次；
    两次尝试共用同一份总预算。
    """
    started = time.monotonic()
    call_timeout, total_budget = effective_budgets(settings)
    normalized: TemplateSpec | None = None
    request: LlmRequest | None = None
    response: LlmResponse | None = None
    overrides: Mapping[str, str] = {}
    targets: tuple[RewriteTarget, ...] = ()
    try:
        normalized, targets = _prepare_rewrite(spec)
        candidates = [settings.model]
        if settings.fallback_model and settings.fallback_model != settings.model:
            candidates.append(settings.fallback_model)
        allowed_refs = _allowed_refs(normalized)
        for index, target_model in enumerate(candidates):
            is_last = index == len(candidates) - 1
            call_settings = (
                settings
                if target_model == settings.model
                else replace(settings, model=target_model)
            )
            request = _build_request(targets, allowed_refs, settings=call_settings)
            try:
                response = await complete(
                    request,
                    timeout_sec=call_timeout,
                    deadline=started + total_budget,
                )
            except (Unauthorized, Forbidden, httpx.HTTPError) as exc:
                if not is_last:
                    logger.warning(
                        "随机改写主模型调用失败，改用备用模型 %s：%s: %s",
                        candidates[index + 1],
                        type(exc).__name__,
                        str(exc)[:200],
                    )
                    continue
                raise _translate_upstream_error(exc) from exc
            except AppError as exc:
                if not is_last:
                    logger.warning(
                        "随机改写主模型调用失败，改用备用模型 %s：%s",
                        candidates[index + 1],
                        str(exc)[:200],
                    )
                    continue
                raise
            try:
                overrides = _parse_response(response, targets)
                # 与使用者改写的唯一闸门：长度 / 空值 / 自引用 / 非法引用 / 残留占位符。
                apply_slot_text_overrides(normalized, overrides, {})
                _check_refs_preserved(targets, overrides)
            except AppError as exc:
                if not is_last:
                    logger.warning(
                        "随机改写主模型输出不可用，改用备用模型 %s：%s",
                        candidates[index + 1],
                        str(exc)[:200],
                    )
                    continue
                raise
            return _success_trace(
                normalized, targets, request, response, overrides, started
            )
        raise AssertionError("随机改写候选模型为空")  # pragma: no cover - 至少主模型一项
    except AppError as exc:
        # 成功有 info，失败也必须留痕：生产随机档连续 400 时，只有用户贴前端
        # 文案才能排查，等于没有服务端证据。不打 spec 正文，只打可定位的键与原因。
        logger.warning(
            "随机改写失败 key=%s slots=%s error=%s: %s",
            (normalized or spec).key,
            [target.key for target in targets],
            type(exc).__name__,
            exc,
        )
        return RewriteTrace(
            spec=normalized,
            request=request,
            response=response,
            overrides=dict(overrides),
            latency_ms=_elapsed_ms(started),
            error=exc,
        )


async def rewrite_slot_texts(
    spec: TemplateSpec,
    *,
    settings: RandomRewriteSettings | None = None,
    complete: Completer = llm_complete,
) -> dict[str, str]:
    """调一次模型，返回 `{槽位key: 改写后的未选时文案}`。

    只返回通过校验的 overrides；不修改 spec，不落库。调用方（`compile_for`）
    再用同一条闸门把它填回规格。失败一律抛业务异常，不回退作者原文案。
    """
    trace = await _run_rewrite(
        spec,
        settings=settings or RandomRewriteSettings(),
        complete=complete,
    )
    if trace.error is not None:
        raise trace.error
    return dict(trace.overrides)


async def rewrite_slot_texts_trace(
    spec: TemplateSpec,
    *,
    settings: RandomRewriteSettings | None = None,
    complete: Completer = llm_complete,
) -> RewriteTrace:
    """调试用：带请求、原文、错误与耗时，不落库、不建任务。"""
    return await _run_rewrite(
        spec,
        settings=settings or RandomRewriteSettings(),
        complete=complete,
    )

__all__ = [
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_SYSTEM_PROMPT",
    "DEFAULT_TEMPERATURE",
    "MAX_REWRITE_SOURCE_CHARS",
    "RandomRewriteSettings",
    "RewriteTrace",
    "rewritable_slot_keys",
    "rewrite_slot_texts",
    "rewrite_slot_texts_trace",
]