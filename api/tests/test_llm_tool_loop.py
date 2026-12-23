"""infra/llm tool calling 守卫：消息序列化 + 多轮工具循环（mock provider，不发真实网络）。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx
import pytest

from core.exceptions import BadRequest
from infra.llm import (
    LlmMessage,
    LlmRequest,
    LlmResponse,
    LlmToolCall,
    LlmUsage,
    run_tool_loop,
    tool_loop,
)
from infra.llm.client import OpenAICompatibleClient
from infra.llm.providers.openai_compatible import LLMSettings, wire_message

PRIMARY_MODEL = "primary/qwen-plus"
PRIMARY_MODELS = '[{"id":"primary/qwen-plus","upstream":"qwen-plus"}]'
TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_videos",
            "description": "列出拆解视频",
            "parameters": {"type": "object", "properties": {"limit": {"type": "integer"}}},
        },
    }
]


def _settings() -> LLMSettings:
    return LLMSettings(
        base_url="https://llm.example.com/compatible-mode/v1",
        api_key="sk-test",
        timeout_sec=7.0,
        models=PRIMARY_MODELS,
    )


def _ok_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-tool",
            "model": "qwen-plus",
            "choices": [
                {
                    "message": {"role": "assistant", "content": "好的"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
    )


def _resp(
    *,
    text: str = "",
    calls: Sequence[LlmToolCall] = (),
    usage: tuple[int, int, int] = (1, 2, 3),
    finish: str = "",
) -> LlmResponse:
    return LlmResponse(
        text=text,
        model="qwen-plus",
        finish_reason=finish or ("tool_calls" if calls else "stop"),
        usage=LlmUsage(*usage),
        tool_calls=tuple(calls),
        platform_model=PRIMARY_MODEL,
    )


class FakeComplete:
    """按脚本返回响应，并记录每轮请求与透传参数。"""

    def __init__(self, responses: Sequence[LlmResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[LlmRequest] = []
        self.calls: list[tuple[float | None, float | None, tuple[str, ...]]] = []

    async def __call__(
        self,
        request: LlmRequest,
        *,
        timeout_sec: float | None = None,
        deadline: float | None = None,
        fallback_models: Sequence[str] = (),
    ) -> LlmResponse:
        self.requests.append(request)
        self.calls.append((timeout_sec, deadline, tuple(fallback_models)))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_工具调用历史按_openai_格式序列化且普通消息不变() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok_response()

    client = OpenAICompatibleClient(_settings(), transport=httpx.MockTransport(handler))
    request = LlmRequest(
        model=PRIMARY_MODEL,
        messages=(
            LlmMessage("user", "查视频"),
            LlmMessage(
                "assistant",
                "",
                tool_calls=(
                    LlmToolCall("call_1", "list_videos", '{"limit":5}'),
                    LlmToolCall("call_2", "read_report", "{}"),
                ),
            ),
            LlmMessage(
                "tool", '{"videos":[]}', name="list_videos", tool_call_id="call_1"
            ),
            LlmMessage("tool", '{"error":"x"}', name="read_report", tool_call_id="call_2"),
            LlmMessage("assistant", "普通回复"),
        ),
        params={"temperature": 0.1, "tools": TOOLS, "tool_choice": "auto"},
    )
    response = await client.complete(request)
    assert response.text == "好的"

    body = json.loads(seen[0].content)
    assert body["tools"] == TOOLS
    assert body["tool_choice"] == "auto"
    assert body["messages"] == [
        {"role": "user", "content": "查视频"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "list_videos", "arguments": '{"limit":5}'},
                },
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {"name": "read_report", "arguments": "{}"},
                },
            ],
        },
        {
            "role": "tool",
            "content": '{"videos":[]}',
            "name": "list_videos",
            "tool_call_id": "call_1",
        },
        {
            "role": "tool",
            "content": '{"error":"x"}',
            "name": "read_report",
            "tool_call_id": "call_2",
        },
        {"role": "assistant", "content": "普通回复"},
    ]
    # 无工具调用的消息不会凭空多出 tool_calls 字段
    assert "tool_calls" not in body["messages"][0]
    assert "tool_calls" not in body["messages"][4]


@pytest.mark.asyncio
async def test_非_assistant_消息或非法_tool_call_在发请求前报_400() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok_response()

    client = OpenAICompatibleClient(_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(BadRequest, match="只有 assistant"):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(
                    LlmMessage("user", "hi", tool_calls=(LlmToolCall("c1", "x", "{}"),)),
                ),
            )
        )
    with pytest.raises(BadRequest, match="LlmToolCall"):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(
                    LlmMessage("assistant", "", tool_calls=("bad",)),  # type: ignore[arg-type]
                ),
            )
        )
    assert seen == []
    # wire_message 直接调用同样守住
    with pytest.raises(BadRequest, match="LlmToolCall"):
        wire_message(
            LlmMessage("assistant", "", tool_calls=({"id": "x"},))  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_多轮工具循环_执行工具回填结果并累计用量() -> None:
    calls_seen: list[tuple[str, dict[str, Any]]] = []

    async def list_videos(args: dict[str, Any]) -> dict[str, Any]:
        calls_seen.append(("list_videos", args))
        return {"videos": [{"id": "r1"}], "limit": args.get("limit")}

    def read_report(args: dict[str, Any]) -> str:
        calls_seen.append(("read_report", args))
        return '{"ok":true}'

    fake = FakeComplete(
        [
            _resp(
                calls=(
                    LlmToolCall("call_1", "list_videos", '{"limit":5}'),
                    LlmToolCall("call_2", "read_report", "{}"),
                ),
                usage=(1, 2, 3),
            ),
            _resp(text="共 1 条", usage=(2, 3, 5)),
        ]
    )
    deadline = tool_loop._now() + 30
    request = LlmRequest(
        model=PRIMARY_MODEL,
        messages=(LlmMessage("user", "查视频"),),
        params={"temperature": 0.1},
        request_id="req-9",
    )
    result = await run_tool_loop(
        request,
        tools=TOOLS,
        handlers={"list_videos": list_videos, "read_report": read_report},
        max_rounds=4,
        deadline=deadline,
        timeout_sec=12,
        fallback_models=("backup/other",),
        tool_choice="auto",
        complete_fn=fake,
    )
    assert result.text == "共 1 条"
    assert result.rounds == 2
    assert result.finish_reason == "stop"
    assert result.model == PRIMARY_MODEL
    assert result.usage == LlmUsage(3, 5, 8)
    assert [c.id for c in result.tool_calls] == ["call_1", "call_2"]
    assert calls_seen == [("list_videos", {"limit": 5}), ("read_report", {})]
    assert fake.calls == [(12, deadline, ("backup/other",)), (12, deadline, ("backup/other",))]

    first = fake.requests[0]
    assert first.params == {"temperature": 0.1, "tools": TOOLS, "tool_choice": "auto"}
    assert first.request_id == "req-9"
    second = fake.requests[1]
    assert second.params["tools"] == TOOLS
    assert second.params["tool_choice"] == "auto"
    messages = second.messages
    assert [m.role for m in messages] == ["user", "assistant", "tool", "tool"]
    assert messages[1].content == ""
    assert [c.id for c in messages[1].tool_calls] == ["call_1", "call_2"]
    assert messages[2].name == "list_videos" and messages[2].tool_call_id == "call_1"
    assert json.loads(str(messages[2].content)) == {"videos": [{"id": "r1"}], "limit": 5}
    assert messages[3].name == "read_report" and messages[3].tool_call_id == "call_2"
    assert messages[3].content == '{"ok":true}'

    assert [m.role for m in result.messages] == [
        "user",
        "assistant",
        "tool",
        "tool",
        "assistant",
    ]
    assert result.messages[-1].content == "共 1 条"
    assert result.messages[-1].tool_calls == ()


@pytest.mark.asyncio
async def test_不传工具时请求参数不增加_tools_且单轮返回() -> None:
    fake = FakeComplete([_resp(text="直接回答")])
    request = LlmRequest(
        model=PRIMARY_MODEL,
        messages=(LlmMessage("user", "hi"),),
        params={"max_tokens": 64},
    )
    result = await run_tool_loop(
        request,
        handlers={},
        tool_choice=None,
        complete_fn=fake,
    )
    assert result.text == "直接回答"
    assert result.rounds == 1
    assert result.tool_calls == ()
    assert fake.requests[0].params == {"max_tokens": 64}
    assert result.messages[-1] == LlmMessage("assistant", "直接回答")


@pytest.mark.asyncio
async def test_未知工具非法参数与工具异常都回喂模型不中断() -> None:
    async def boom(_: dict[str, Any]) -> str:
        raise RuntimeError("炸了")

    def calc(_: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    fake = FakeComplete(
        [
            _resp(
                calls=(
                    LlmToolCall("c1", "missing_tool", "{}"),
                    LlmToolCall("c2", "calc", "{bad json"),
                    LlmToolCall("c3", "calc", "[1,2]"),
                    LlmToolCall("c4", "calc", ""),
                    LlmToolCall("c5", "boom", "{}"),
                ),
                usage=(1, 1, 2),
            ),
            _resp(text="已处理", usage=(1, 1, 2)),
        ]
    )
    result = await run_tool_loop(
        LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "试试"),)),
        handlers={"calc": calc, "boom": boom},
        max_rounds=3,
        complete_fn=fake,
    )
    assert result.text == "已处理"
    tool_messages = [m for m in fake.requests[1].messages if m.role == "tool"]
    assert [m.tool_call_id for m in tool_messages] == ["c1", "c2", "c3", "c4", "c5"]
    contents = [json.loads(str(m.content)) for m in tool_messages]
    assert "未知工具：missing_tool" in contents[0]["error"]
    assert "不是合法 JSON" in contents[1]["error"]
    assert contents[2]["error"] == "工具参数必须是 JSON 对象"
    assert contents[3] == {"ok": True}
    assert "工具执行失败：炸了" in contents[4]["error"]
    assert [m.name for m in tool_messages] == ["missing_tool", "calc", "calc", "calc", "boom"]


@pytest.mark.asyncio
async def test_超过最大轮次抛出明确限额错误() -> None:
    def noop(_: dict[str, Any]) -> str:
        return "ok"

    fake = FakeComplete(
        [
            _resp(calls=(LlmToolCall("c1", "noop", "{}"),), usage=(1, 2, 3)),
            _resp(calls=(LlmToolCall("c2", "noop", "{}"),), usage=(1, 2, 3)),
            _resp(calls=(LlmToolCall("c3", "noop", "{}"),), usage=(1, 2, 3)),
        ]
    )
    with pytest.raises(tool_loop.ToolLoopLimitError, match="超过最大轮次") as caught:
        await run_tool_loop(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
            handlers={"noop": noop},
            max_rounds=2,
            complete_fn=fake,
        )
    exc = caught.value
    assert exc.reason == "max_rounds"
    assert exc.rounds == 2
    assert len(fake.requests) == 2
    assert exc.usage == LlmUsage(2, 4, 6)
    assert [m.role for m in exc.messages] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "tool",
    ]


@pytest.mark.asyncio
async def test_超过时间上限在发起下一轮前拒绝(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeComplete([])
    with pytest.raises(tool_loop.ToolLoopLimitError, match="时间上限") as caught:
        await run_tool_loop(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
            handlers={},
            deadline=tool_loop._now() - 1,
            complete_fn=fake,
        )
    assert caught.value.reason == "timeout"
    assert caught.value.rounds == 0
    assert fake.requests == []

    # 第一轮结束后超时：工具已执行，但不再发起第二轮
    def noop(_: dict[str, Any]) -> str:
        return "ok"

    ticks = iter([10.0, 61.0])
    monkeypatch.setattr(tool_loop, "_now", lambda: next(ticks))
    fake2 = FakeComplete([_resp(calls=(LlmToolCall("c1", "noop", "{}"),), usage=(1, 1, 2))])
    with pytest.raises(tool_loop.ToolLoopLimitError, match="时间上限") as caught2:
        await run_tool_loop(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
            handlers={"noop": noop},
            deadline=60.0,
            complete_fn=fake2,
        )
    assert caught2.value.reason == "timeout"
    assert caught2.value.rounds == 1
    assert len(fake2.requests) == 1


@pytest.mark.asyncio
async def test_累计_token_超过上限被拒绝并兼容_total_为_0() -> None:
    fake = FakeComplete([_resp(calls=(LlmToolCall("c1", "noop", "{}"),), usage=(3, 4, 7))])
    with pytest.raises(tool_loop.ToolLoopLimitError, match="token 超过上限") as caught:
        await run_tool_loop(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
            handlers={"noop": lambda _: "ok"},
            max_total_tokens=5,
            complete_fn=fake,
        )
    assert caught.value.reason == "max_tokens"
    assert caught.value.usage == LlmUsage(3, 4, 7)
    assert caught.value.rounds == 1
    assert "7 > 5" in str(caught.value)

    fake_zero = FakeComplete([_resp(text="done", usage=(4, 3, 0))])
    with pytest.raises(tool_loop.ToolLoopLimitError, match="token 超过上限"):
        await run_tool_loop(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
            max_total_tokens=5,
            complete_fn=fake_zero,
        )
    assert tool_loop.used_tokens(LlmUsage(4, 3, 0)) == 7
    assert tool_loop.used_tokens(LlmUsage(1, 1, 9)) == 9


def test_非法限额参数直接_ValueError() -> None:
    import asyncio

    req = LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
    with pytest.raises(ValueError, match="max_rounds"):
        asyncio.run(run_tool_loop(req, max_rounds=0))
    with pytest.raises(ValueError, match="max_total_tokens"):
        asyncio.run(run_tool_loop(req, max_total_tokens=0))
