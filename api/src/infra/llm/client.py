"""OpenAI 兼容协议的唯一 wire-format 实现（L2）。

职责边界：把 `LlmRequest` 发出去、把响应解析回 `LlmResponse`。
提示词模板永远由调用方拼 —— infra 不认识业务语义。

**自建 httpx client，不复用 `infra/http.get_http()`**：那个共享 client 是为
产物下载造的（GET stream + 逐跳 SSRF 校验 + 大小上限），全仓只有下载链路用它，
没有 POST 调用点。供应商 POST 一律自建，理由见设计文档 §7 —— 尤其是测试
要注入 `transport`，复用共享 client 就得在生产里留一个全局注入后门。
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import httpx

from core.exceptions import (
    AppError,
    BadRequest,
    Forbidden,
    RateLimited,
    Unauthorized,
    UpstreamError,
)
from core.logging import get_logger
from infra.credentials import require_api_key
from infra.http_errors import classify_http_error, extract_code, extract_detail
from infra.llm.base import (
    LlmMessage,
    LlmRequest,
    LlmResponse,
    LlmToolCall,
    LlmUsage,
)
from infra.llm.providers.openai_compatible import (
    LLMSettings,
    get_llm_settings,
    load_provider,
    resolve_model,
    wire_message,
)
from infra.llm.providers.source import (
    MODEL_CHAIN_KEY,
    ModelSpec,
    effective,
    parse_model_chain,
    provider_of,
)
from infra.runtime_settings.resolve import get_resolver

logger = get_logger(__name__)

#: 默认模型 id：表示「用页面配置的优先链」。
DEFAULT_MODEL = "llm/default"

#: 结构由 LlmRequest 字段决定的参数，不允许从 params 再传一遍把它覆盖掉。
_RESERVED_PARAMS = frozenset({"model", "messages", "stream"})

#: 状态映射是 LLM 自己声明的数据（不抹平各家的业务码）。
#: `classify_http_error` 默认 4xx→BadRequest / 5xx→UpstreamError，
#: 401/403/429 要显式给表才落到正确异常类。
_STATUS_MAP: dict[int, type[AppError]] = {
    401: Unauthorized,
    403: Forbidden,
    429: RateLimited,
}

#: 400/422 里表示「该供应商没有这个模型」的业务码（各家命名不同）。
_MODEL_MISSING_CODES = frozenset(
    {
        "model_not_found",
        "modelnotfound",
        "invalid_model",
        "unknown_model",
        "model_not_exist",
        "modelnotexist",
    }
)

#: 没有稳定业务码的网关（如 MiniMax 的 2013）只能看正文。只认明确指向
#: 模型的关键词，避免把「温度越界」这类普通参数错当成「换一家就能成功」。
_MODEL_MISSING_HINTS = (
    "unknown model",
    "model not exist",
    "model does not exist",
    "model not found",
    "invalid model",
    "model not supported",
    "model is not supported",
    "unsupported model",
    "模型不存在",
    "不支持的模型",
)


def _model_missing(status: int, detail: str, code: str) -> bool:
    """这次失败是不是「该供应商没有这个模型 / 端点」。

    这类失败由供应商的配置决定：请求没被受理、也没计费，换下一项是安全的。
    通用的 400/422（参数非法、上下文超长等）不在此列 —— 换模型只会得到同样的错。
    """
    if status == 404:
        return True
    if status not in (400, 422):
        return False
    if (code or "").strip().lower() in _MODEL_MISSING_CODES:
        return True
    text = (detail or "").lower()
    return any(hint in text for hint in _MODEL_MISSING_HINTS)


def _provider_scoped(error: AppError) -> AppError:
    """标记「这项配置在该供应商上不可用，换下一项可能就好了」。

    `_should_fallback` 只认这个标记，不与「请求本身有错」的 4xx 混在一起。
    """
    error.provider_scoped = True
    return error


def _checked_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """params 只透传业务参数；结构字段不能被它覆盖。"""
    reserved = sorted(_RESERVED_PARAMS.intersection(params))
    if reserved:
        raise BadRequest(
            "LLM params 不能包含保留键："
            + "、".join(reserved)
            + "（model/messages 由请求字段决定；V1 不支持 stream）"
        )
    return dict(params)


class OpenAICompatibleClient:
    """一次调用一个实例；`transport` 仅供测试注入，生产恒为 None。"""

    def __init__(
        self,
        settings: LLMSettings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        model_map: dict[str, str] | None = None,
        api_key_env: str = "LLM_API_KEY",
        vendor: str = "LLM",
        model_specs: Mapping[str, ModelSpec] | None = None,
    ) -> None:
        self.settings = settings or get_llm_settings()
        self.transport = transport
        # 页面配的「平台 id → 上游模型名」映射；不进 LLMSettings（那是 env 字段）
        self.model_map = model_map
        # 平台 id → 模型规格；模型映射里关闭了思考时，请求自动带 enable_thinking=false。
        self.model_specs = dict(model_specs or {})
        # 具名供应商的密钥键不同；错误文案必须指向用户真正要配的那个键。
        self.api_key_env = api_key_env
        self.vendor = vendor

    def _client(self) -> httpx.AsyncClient:
        # trust_env=False 与驱动一致：不吃系统代理，避免容器里的 HTTP_PROXY
        # 把供应商请求劫到别处，还让「换网关」变成改环境变量的隐形依赖。
        return httpx.AsyncClient(
            transport=self.transport,
            timeout=self.settings.request_timeout(),
            trust_env=False,
        )

    def _headers(self) -> dict[str, str]:
        try:
            key = require_api_key(
                self.settings.bearer_token(),
                vendor=self.vendor,
                env_name=self.api_key_env,
                note="OpenAI 兼容端点",
            )
        except BadRequest as exc:
            # 缺密钥是这一家没配好，不是这次请求有问题：链里可以换下一家。
            raise _provider_scoped(exc) from None
        return {"Authorization": f"Bearer {key}"}

    def _url(self) -> str:
        if not self.settings.base_url.strip():
            # 与 require_api_key 同一口径：配置缺失是 4xx，不是 5xx。
            raise _provider_scoped(
                BadRequest("LLM 未配置：请设置 LLM_BASE_URL（OpenAI 兼容端点）")
            )
        return self.settings.chat_completions_url()

    async def list_models(self, *, timeout_sec: float = 20.0) -> list[str]:
        """拉取供应商 `/models`。

        配置页不直接拼 httpx：网关/密钥、超时与 transport 注入都由 adapter 统一，
        与 `/test` 的连通性检查同一层错误分类。
        """
        base_url = self.settings.base_url.strip()
        if not base_url:
            raise _provider_scoped(
                BadRequest("LLM 未配置：请设置 LLM_BASE_URL（OpenAI 兼容端点）")
            )
        key = self.settings.bearer_token()
        if not key:
            raise _provider_scoped(
                BadRequest(f"LLM 未配置：请设置 {self.api_key_env}")
            )
        return await fetch_upstream_models(
            base_url,
            key,
            timeout_sec=timeout_sec,
            transport=self.transport,
        )

    def _wire_message(self, message: LlmMessage) -> dict[str, Any]:
        """LlmMessage → OpenAI message。

        wire 形状由供应商适配层决定（`wire_message`）：文本段原样发字符串，
        视频段翻译成 `video_url` + base64 data URL；不支持的格式在那里报 400。
        """
        return wire_message(message)

    def _redact(self, text: str) -> str:
        """上游错误正文可能回显 key；出站前必须抹掉。"""
        key = self.settings.bearer_token()
        return text.replace(key, "***") if key else text

    def _bad_response(self, detail: str) -> UpstreamError:
        error = UpstreamError(f"{self.vendor} 上游响应异常：{detail}")
        # 200 但结构不对：保留原始状态供降级链判断（不是 408，可降级）。
        error.upstream_status = 200
        return error

    @staticmethod
    def _body_error_detail(body: dict[str, Any]) -> str:
        error = body.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()
        try:
            text = json.dumps(error, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(error)
        return text.strip()[:300] or "（上游没有给错误正文）"

    def _content_text(self, content: Any) -> str:
        """把 content 收敛为文本。

        OpenAI 兼容端点的 content 可能是字符串，也可能是多模态片段数组；
        后者只取 text 片段。其它结构不能 str() 成 Python repr 透出去。
        """
        if content is None:
            return ""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            return "".join(parts)
        raise self._bad_response("message.content 既不是字符串也不是片段数组")

    @staticmethod
    def _parse_usage(body: dict[str, Any]) -> LlmUsage:
        raw = body.get("usage")
        if not isinstance(raw, dict):
            # 某些兼容端点不回 usage：给全 0，不猜。将来 agent 记账看到 0
            # 就知道上游没给，比编一个数字诚实。
            return LlmUsage(0, 0, 0)
        return LlmUsage(
            prompt_tokens=_int_or_zero(raw.get("prompt_tokens")),
            completion_tokens=_int_or_zero(raw.get("completion_tokens")),
            total_tokens=_int_or_zero(raw.get("total_tokens")),
        )

    @staticmethod
    def _parse_tool_calls(message: dict[str, Any]) -> tuple[LlmToolCall, ...]:
        raw = message.get("tool_calls")
        if not isinstance(raw, list):
            return ()
        calls: list[LlmToolCall] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            fn = item.get("function")
            if not isinstance(fn, dict):
                continue
            # arguments 保持 OpenAI 原样的 JSON 字符串，不在这里 loads。
            calls.append(
                LlmToolCall(
                    id=str(item.get("id") or ""),
                    name=str(fn.get("name") or ""),
                    arguments=str(fn.get("arguments") or ""),
                )
            )
        return tuple(calls)

    def _parse_response(self, body: dict[str, Any]) -> LlmResponse:
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            # 200 + {"error": ...} 是网关常见的"假成功"；当成功空文本会把
            # 上游故障伪装成"模型什么都没说"。
            if body.get("error") is not None:
                detail = self._redact(self._body_error_detail(body))
                raise self._bad_response(f"HTTP 200 里返回了错误：{detail}")
            raise self._bad_response("缺少 choices")
        first = choices[0]
        if not isinstance(first, dict):
            raise self._bad_response("choices[0] 不是对象")
        message = first.get("message")
        if not isinstance(message, dict):
            raise self._bad_response("choices[0].message 不是对象")
        return LlmResponse(
            text=self._content_text(message.get("content")),
            model=str(body.get("model") or ""),
            finish_reason=str(first.get("finish_reason") or ""),
            usage=self._parse_usage(body),
            tool_calls=self._parse_tool_calls(message),
            raw_id=str(body.get("id") or ""),
        )

    async def complete(
        self,
        request: LlmRequest,
        *,
        timeout_sec: float | None = None,
        deadline: float | None = None,
    ) -> LlmResponse:
        """发一次调用。`timeout_sec` 覆盖默认超时，`deadline` 是总预算截止点。"""
        timeout_sec = _timeout_for(timeout_sec, deadline)
        if timeout_sec is not None and timeout_sec <= 0:
            raise BadRequest("LLM 单次超时必须大于 0 秒")
        # 平台 id → 上游 model 名：未知 id 抛 BadRequest（G2），不静默回落。
        try:
            upstream_model = resolve_model(request.model, self.settings, self.model_map)
        except ValueError as exc:
            # 平台 id 不在这一家的映射里：配置问题，链里可以跳过这项。
            raise _provider_scoped(BadRequest(str(exc))) from exc

        payload: dict[str, Any] = {
            "model": upstream_model,
            # G1：messages 原样按序发出去，role/content/name/tool_call_id 都不丢。
            "messages": [self._wire_message(m) for m in request.messages],
        }
        # params 透传（temperature / max_tokens / tools / ...），与生图一致；
        # 但 model/messages/stream 是结构字段，不允许从 params 覆盖。
        params = _checked_params(request.params)
        spec = self.model_specs.get(request.model)
        if spec is not None and not spec.thinking:
            # 模型映射里关闭了思考：统一在这里下发 enable_thinking=false，并去掉
            # reasoning_effort（两者同时出现可能被部分上游拒绝）。
            params["enable_thinking"] = False
            params.pop("reasoning_effort", None)
        payload.update(params)

        async with self._client() as client:
            # 不重试：chat 是 POST，重复提交等于重复计费（infra/http.py 同一纪律）。
            # `timeout` 是 per-request 覆盖；传 None 会变成「永不超时」，
            # 所以只有显式给了才放进请求参数。
            post_kwargs: dict[str, Any] = {
                "json": payload,
                "headers": self._headers(),
            }
            if timeout_sec is not None:
                post_kwargs["timeout"] = timeout_sec
            async with client.stream("POST", self._url(), **post_kwargs) as raw:
                content = await _read_capped(raw, MAX_RESPONSE_BYTES, what="LLM 响应")
            # 用已读出来的字节重建一个 response：错误分类那几个 helper
            # （extract_detail / extract_code）要的是 response.text 与 response.json()。
            response = _decoded_response(raw, content)
            if response.status_code >= 400:
                # 上游错误正文可能回显 key；先脱敏再构造异常，args/message 都不带明文。
                detail = self._redact(extract_detail(response))
                error = classify_http_error(
                    response,
                    vendor=self.vendor,
                    status_map=_STATUS_MAP,
                    detail=detail,
                )
                if _model_missing(
                    response.status_code, detail, extract_code(response)
                ):
                    # 404 或「模型不存在」的 400：换下一家是安全的。
                    _provider_scoped(error)
                raise error
            try:
                body = response.json()
            except ValueError as exc:
                raise BadRequest("LLM 上游返回的不是 JSON") from exc
            if not isinstance(body, dict):
                raise BadRequest("LLM 上游返回的 JSON 结构不对")
            parsed = self._parse_response(body)
            return replace(parsed, platform_model=request.model)


#: LLM 响应体的上限（字节）。非流式路径的正文会整份进内存 ——
#: 网关回一个超大 200 正文时，进程直接被吃满，而 timeout 只限时间不限字节。
#: 取 8MB：随机改写的响应是 KB 级、模型列表是 MB 级，8MB 宽松到不会挡正常请求。
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class ResponseTooLarge(UpstreamError):
    """上游响应体超过上限。

    **请求已经送达**（上游回了东西，只是太大）—— 可能已经计费。所以它**不许**被
    降级链当成「这家不行，换下一家」：再打一次就是第二笔账单。
    """


async def _read_capped(response: httpx.Response, limit: int, *, what: str) -> bytes:
    """读响应体，超过上限就中止（不是把整份吃进内存）。

    两道闸：先看 `Content-Length`（超了直接拒，不下载），再按字节累计
    （防 chunked / 没有 Content-Length 的响应）。
    """
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise ResponseTooLarge(
            f"{what}正文过大（{int(declared)} 字节 > 上限 {limit} 字节），已中止读取"
        )
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > limit:
            raise ResponseTooLarge(
                f"{what}正文过大（超过上限 {limit} 字节），已中止读取"
            )
        chunks.append(chunk)
    return b"".join(chunks)


_TRANSPORT_HEADERS = frozenset({"content-encoding", "content-length", "transfer-encoding"})


def _decoded_response(raw: httpx.Response, content: bytes) -> httpx.Response:
    """用已解压的字节重建响应：丢掉传输层头，避免 `.json()` 二次解压。

    `aiter_bytes()` 返回的是 httpx **已按 content-encoding 解码**的字节；
    原 headers 仍带 `content-encoding: gzip`，重建后 `.json()` 会再解一次
    （zlib -3 / httpx.DecodingError）。content-length / transfer-encoding
    对已读出的字节同样失真，一起去掉；content-type 等保留。
    """
    headers = [
        (key, value)
        for key, value in raw.headers.multi_items()
        if key.lower() not in _TRANSPORT_HEADERS
    ]
    return httpx.Response(
        raw.status_code,
        headers=headers,
        content=content,
        request=raw.request,
    )


def _int_or_zero(value: object) -> int:
    """usage 字段畸形时按 0 处理：请求已经送达并可能计费，不能因此 500。

    网关回 `"n/a"`、对象、负数都见过；只有 int 才采信，其余一律 0。
    """
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 0
    return max(0, number)


async def fetch_upstream_models(
    base_url: str,
    api_key: str,
    *,
    timeout_sec: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[str]:
    """拉供应商的 `/models`：与 `/test` 共用同一层错误分类。

    以前配置页直接裸 `httpx`：超时写死 20 秒、错误分类与 `/test` 分叉，
    测试也只能靠全局打桩。把 transport 作为参数留出来，单测不需要真网络。
    """
    url = base_url.rstrip("/") + "/models"
    try:
        async with httpx.AsyncClient(
            timeout=timeout_sec, trust_env=False, transport=transport
        ) as client:
            async with client.stream(
                "GET", url, headers={"Authorization": f"Bearer {api_key}"}
            ) as raw:
                content = await _read_capped(raw, MAX_RESPONSE_BYTES, what="模型列表响应")
            response = _decoded_response(raw, content)
    except httpx.HTTPError as exc:
        raise UpstreamError(f"拉取模型列表失败：{exc}") from exc
    if response.status_code >= 400:
        raise BadRequest(f"供应商拒绝拉取模型列表（HTTP {response.status_code}）")
    try:
        body = response.json()
    except ValueError as exc:
        raise UpstreamError("供应商返回的模型列表不是 JSON") from exc
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise BadRequest("供应商返回的模型列表格式不对")
    return [
        str(item.get("id") or "")
        for item in body["data"]
        if isinstance(item, dict) and item.get("id")
    ]


def _should_fallback(exc: BaseException) -> bool:
    """这个失败是否允许换下一个模型。

    只降级「明确失败」：

    - 供应商侧不可用（`provider_scoped`）：缺 key / 缺网关地址、平台 id 不在
      该供应商映射里、上游 404 或「模型不存在」的 400 —— 请求没送出去或没被
      受理，换下一项安全；
    - 429 / 401 / 403 / 5xx：上游明确拒绝或不可用；
    - 连接失败（``ConnectError`` / ``ConnectTimeout``）：请求根本没送出去。

    不降级：通用 400/422（参数/请求错，换模型只会得到同样的错）、408 与读写
    超时（请求已发出，上游**可能已受理并计费**，再打一次是重复计费）。
    """
    if isinstance(exc, ResponseTooLarge):
        # 请求已送达、可能已计费：再打一次就是第二笔账单，不许降级。
        return False
    if getattr(exc, "provider_scoped", False):
        return True
    if isinstance(exc, (Unauthorized, Forbidden, RateLimited)):
        return True
    if isinstance(exc, UpstreamError):
        return getattr(exc, "upstream_status", None) != 408
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


def _now() -> float:
    """可被测试替换的单调时钟。"""
    return time.monotonic()


def _timeout_for(timeout_sec: float | None, deadline: float | None) -> float | None:
    """这次尝试实际能用的超时。

    - 没给 deadline：原样返回 `timeout_sec`（`None` = 用客户端默认）。
    - 给了 deadline：返回 `min(timeout_sec, 剩余预算)`；剩余 ≤ 0 返回 0，
      调用方据此**不再发请求**，而不是发一个 0 秒超时的请求。

    必须把 deadline 压进单次 timeout，否则一个 20s 的请求可以越过 45s 总预算
    才失败 —— 总预算就只是「下一轮不再发起」，挡不住正在跑的那一轮。
    """
    if deadline is None:
        return timeout_sec
    remaining = deadline - _now()
    if remaining <= 0:
        return 0.0
    if timeout_sec is None:
        return remaining
    return min(timeout_sec, remaining)


async def _complete_one(
    request: LlmRequest,
    platform_id: str,
    *,
    timeout_sec: float | None = None,
) -> LlmResponse:
    try:
        provider_name = provider_of(platform_id)
    except ValueError as exc:
        # 配置里写了无前缀 / `llm/*` 的模型 id：这是**用户配置错误**，不是
        # 服务端故障。裸 ValueError 会穿成 500，把「必须带供应商前缀」埋掉。
        raise BadRequest(f"模型 id 不合法：{exc}") from exc
    try:
        runtime = load_provider(provider_name)
    except BadRequest as exc:
        # 配置缺失 / 坏模型表是**这一家**的问题，链里应跳过它而不是整条停住；
        # 与 base.py 路径的 provider-scoped 结论保持一致。
        raise _provider_scoped(BadRequest(str(exc))) from exc
    client = OpenAICompatibleClient(
        runtime.settings,
        model_map=runtime.model_map,
        api_key_env=runtime.api_key_env,
        vendor=runtime.label,
        model_specs=runtime.model_specs,
    )
    return await client.complete(
        replace(request, model=platform_id),
        timeout_sec=timeout_sec,
    )


async def complete(
    request: LlmRequest,
    *,
    timeout_sec: float | None = None,
    deadline: float | None = None,
    fallback_models: Sequence[str] = (),
) -> LlmResponse:
    """默认入口：用运维页配置的 OpenAI 兼容端点发一次调用。

    只有 ``llm/default`` 会走 ``LLM_MODEL_CHAIN``（第一项为默认模型）并按
    失败类型降级；显式模型 id 默认精确调用，不静默换模型。业务方（如拆解的
    自动选模型）需要沿链降级时，可显式传 ``fallback_models``：先打
    ``request.model``，失败且属于 ``_should_fallback`` 允许的类型时，按顺序
    尝试候选。链为空直接 400，不再回落到某个名叫 default 的供应商。

    `timeout_sec` / `deadline` 是给「一次业务操作只能等 N 秒」的调用方用的：
    - `timeout_sec` 覆盖该次请求的客户端默认超时；
    - `deadline` 是**单调时钟的绝对时间点**（`time.monotonic()`），降级链在
      每次尝试前检查，且单次 timeout 不超过剩余预算。不给就沿用旧行为。
    """
    if timeout_sec is not None and timeout_sec <= 0:
        raise BadRequest("LLM 单次超时必须大于 0 秒")

    is_default_chain = request.model == DEFAULT_MODEL
    if is_default_chain:
        # 链与配置页同源：都读 resolver 的运行时快照（env > 数据库 > 默认）。
        # 以前读 `get_llm_settings().model_chain_ids()`，那是 pydantic 的 `.env`
        # 字段——页面写进库的链要等重启、且两处解析迟早漂移。
        try:
            raw, _ = effective(MODEL_CHAIN_KEY, get_resolver().values())
            candidates: tuple[str, ...] = parse_model_chain(raw)
        except ValueError as exc:
            raise BadRequest(f"LLM 模型优先链配置有误：{exc}") from exc
        if not candidates:
            raise BadRequest(
                "LLM 没有可用模型：请先在 LLM 配置页设置默认模型与降级链"
            )
    else:
        ordered: list[str] = [request.model]
        for model_id in fallback_models:
            if model_id and model_id != request.model and model_id not in ordered:
                ordered.append(model_id)
        candidates = tuple(ordered)
    chain = candidates

    last_exc: BaseException | None = None
    for index, platform_id in enumerate(chain):
        attempt_timeout = _timeout_for(timeout_sec, deadline)
        if attempt_timeout is not None and attempt_timeout <= 0:
            if last_exc is not None:
                raise last_exc
            raise UpstreamError("LLM 调用超过总预算：未发出请求")
        try:
            return await _complete_one(
                request,
                platform_id,
                timeout_sec=attempt_timeout,
            )
        except Exception as exc:
            last_exc = exc
            is_last = index == len(chain) - 1
            if is_last or not _should_fallback(exc):
                raise
            status = getattr(exc, "upstream_status", None)
            logger.warning(
                "LLM %s %s 调用失败（%s%s）：%s，降级到下一个模型",
                "默认模型" if is_default_chain else "模型",
                platform_id,
                type(exc).__name__,
                f" HTTP {status}" if status else "",
                str(exc)[:200],
            )
    raise AssertionError("LLM 降级链为空")  # pragma: no cover - 循环至少一项


__all__ = ["DEFAULT_MODEL", "OpenAICompatibleClient", "complete"]
