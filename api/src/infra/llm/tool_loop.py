"""多轮工具调用回路（L2）：发请求 → 执行 tool_calls → 回填 tool 消息 → 直到无工具调用。

职责边界：
- 只认识「工具名 → 处理函数」和 OpenAI 兼容的 tools 定义，不认识业务语义；
- 工具只读/写入权限、参数校验、结果措辞由业务层的 handler 自己负责；
- 限额（轮次 / 时间 / token）超限时抛 `ToolLoopLimitError`，带累计用量与历史消息；
- 未知工具、参数不是合法 JSON、handler 抛异常都不中断回路，而是作为错误结果回喂模型。
"""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from core.logging import get_logger
from infra.llm.base import LlmMessage, LlmRequest, LlmResponse, LlmToolCall, LlmUsage
from infra.llm.client import complete

logger = get_logger(__name__)

#: 工具处理函数：入参是解析后的 JSON 对象；可返回 str（原样作为 tool 消息内容）
#: 或任意可 JSON 序列化的值（由本模块 json.dumps）。
ToolHandler = Callable[[dict[str, Any]], Any]


class CompleteFn(Protocol):
    """与 infra.llm.client.complete 同签名的调用函数，便于测试注入。"""

    async def __call__(
        self,
        request: LlmRequest,
        *,
        timeout_sec: float | None = None,
        deadline: float | None = None,
        fallback_models: Sequence[str] = (),
    ) -> LlmResponse: ...


@dataclass(frozen=True, slots=True)
class ToolLoopResult:
    """一次多轮工具调用结束后的结果（历史消息可整段落库/续聊）。"""

    text: str
    messages: tuple[LlmMessage, ...]
    model: str
    finish_reason: str
    usage: LlmUsage
    #: 实际发起的模型调用轮数（含最终无工具调用的那一轮）
    rounds: int
    tool_calls: tuple[LlmToolCall, ...]


class ToolLoopLimitError(RuntimeError):
    """超过轮次 / 时间 / token 限额。业务层据此给用户明确提示，并发/轮次由调用方传入。"""

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        usage: LlmUsage,
        rounds: int,
        messages: Sequence[LlmMessage],
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.usage = usage
        self.rounds = rounds
        self.messages = tuple(messages)


def _now() -> float:
    """可被测试替换的单调时钟。"""
    return time.monotonic()


def _add_usage(a: LlmUsage, b: LlmUsage) -> LlmUsage:
    return LlmUsage(
        prompt_tokens=a.prompt_tokens + b.prompt_tokens,
        completion_tokens=a.completion_tokens + b.completion_tokens,
        total_tokens=a.total_tokens + b.total_tokens,
    )


def used_tokens(usage: LlmUsage) -> int:
    """用于限额判断的累计 token：上游没给 total_tokens 时退回 prompt+completion。"""
    if usage.total_tokens > 0:
        return usage.total_tokens
    return usage.prompt_tokens + usage.completion_tokens


def _error_json(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


async def _execute_tool(call: LlmToolCall, handlers: Mapping[str, ToolHandler]) -> str:
    handler = handlers.get(call.name)
    if handler is None:
        return _error_json(f"未知工具：{call.name}")
    raw_arguments = (call.arguments or "").strip()
    if not raw_arguments:
        args: dict[str, Any] = {}
    else:
        try:
            parsed = json.loads(raw_arguments)
        except ValueError as exc:
            return _error_json(f"工具参数不是合法 JSON：{exc}")
        if not isinstance(parsed, dict):
            return _error_json("工具参数必须是 JSON 对象")
        args = parsed
    try:
        result = handler(args)
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:  # noqa: BLE001 - 工具失败回喂模型，不中断整轮对话
        logger.warning("LLM 工具 %s 执行失败：%s", call.name, str(exc)[:200])
        return _error_json(f"工具执行失败：{exc}")
    if isinstance(result, str):
        return result
    try:
        return json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:
        return _error_json(f"工具结果无法序列化为 JSON：{exc}")


async def run_tool_loop(
    request: LlmRequest,
    *,
    tools: Sequence[Mapping[str, Any]] = (),
    handlers: Mapping[str, ToolHandler] | None = None,
    max_rounds: int = 8,
    max_total_tokens: int | None = None,
    deadline: float | None = None,
    timeout_sec: float | None = None,
    fallback_models: Sequence[str] = (),
    tool_choice: Any = None,
    complete_fn: CompleteFn | None = None,
) -> ToolLoopResult:
    """跑多轮工具调用直到模型给出最终文本。

    每轮把完整历史（含 assistant tool_calls 与 tool 结果）原样发给模型；
    `tools` 非空时写入请求体 `tools`，`tool_choice` 非 None 时一并带上。
    `max_rounds` 是模型调用次数上限（不是工具调用次数）；
    `deadline` 是 `time.monotonic()` 绝对时间点，超时在发起下一次调用前拒绝。
    """
    if max_rounds < 1:
        raise ValueError("max_rounds 必须大于等于 1")
    if max_total_tokens is not None and max_total_tokens < 1:
        raise ValueError("max_total_tokens 必须大于等于 1")

    params: dict[str, Any] = dict(request.params)
    if tools:
        params["tools"] = [dict(tool) for tool in tools]
    if tool_choice is not None:
        params["tool_choice"] = tool_choice

    registry: Mapping[str, ToolHandler] = handlers or {}
    runner: CompleteFn = complete_fn or complete
    messages: list[LlmMessage] = list(request.messages)
    usage = LlmUsage(0, 0, 0)
    executed: list[LlmToolCall] = []
    rounds = 0
    model = ""
    finish_reason = ""

    while True:
        if rounds >= max_rounds:
            raise ToolLoopLimitError(
                f"工具调用超过最大轮次（{max_rounds} 轮模型调用）",
                reason="max_rounds",
                usage=usage,
                rounds=rounds,
                messages=messages,
            )
        if deadline is not None and _now() >= deadline:
            raise ToolLoopLimitError(
                "工具调用超过时间上限，已停止",
                reason="timeout",
                usage=usage,
                rounds=rounds,
                messages=messages,
            )
        current = LlmRequest(
            model=request.model,
            messages=tuple(messages),
            params=params,
            request_id=request.request_id,
        )
        rounds += 1
        response = await runner(
            current,
            timeout_sec=timeout_sec,
            deadline=deadline,
            fallback_models=fallback_models,
        )
        model = response.platform_model or response.model or model
        finish_reason = response.finish_reason
        usage = _add_usage(usage, response.usage)
        if max_total_tokens is not None and used_tokens(usage) > max_total_tokens:
            raise ToolLoopLimitError(
                f"工具调用累计 token 超过上限（{used_tokens(usage)} > {max_total_tokens}）",
                reason="max_tokens",
                usage=usage,
                rounds=rounds,
                messages=messages,
            )
        if not response.tool_calls:
            messages.append(LlmMessage(role="assistant", content=response.text))
            return ToolLoopResult(
                text=response.text,
                messages=tuple(messages),
                model=model,
                finish_reason=finish_reason,
                usage=usage,
                rounds=rounds,
                tool_calls=tuple(executed),
            )
        messages.append(
            LlmMessage(
                role="assistant",
                content=response.text,
                tool_calls=response.tool_calls,
            )
        )
        for call in response.tool_calls:
            executed.append(call)
            content = await _execute_tool(call, registry)
            messages.append(
                LlmMessage(
                    role="tool",
                    content=content,
                    name=call.name,
                    tool_call_id=call.id,
                )
            )


__all__ = [
    "CompleteFn",
    "ToolHandler",
    "ToolLoopLimitError",
    "ToolLoopResult",
    "run_tool_loop",
    "used_tokens",
]
