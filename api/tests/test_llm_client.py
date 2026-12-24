"""LLM 客户端守卫（设计文档 §8 W3 的 G1–G4）。

用 `httpx.MockTransport` 接在真实 `AsyncClient` 上，测的是真实请求构造路径
（URL / 头 / JSON 体），不是把 `client.post` 替换成假函数。

为什么这些守卫不能省：
- G3 钉死「不自动重试」——chat 是 POST，重复提交等于重复计费；
  将来有人「顺手加个重试」，这里会变红。
- G2 钉死平台 id → 上游 model 名的翻译，未知 id 一律 400，不静默回落。
- G1 钉死 messages 原样按序发出——agent 将来靠完整历史推进会话。
- 多模态段钉死「文本仍是字符串、视频走 video_url data URL、不支持就报错」，
  免得哪天有人加个「顺手 base64 一下 / 顺手抽帧降级」。
"""

from __future__ import annotations

import base64
import json
import os

import httpx
import pytest

from core.exceptions import BadRequest, Forbidden, RateLimited, Unauthorized, UpstreamError
from infra.llm import (
    LlmMessage,
    LlmRequest,
    LlmResponse,
    LlmTextPart,
    LlmUsage,
    LlmVideoPart,
)
from infra.llm import client as client_module
from infra.llm.client import OpenAICompatibleClient
from infra.llm.client import complete as complete_via_chain
from infra.llm.providers.openai_compatible import LLMSettings

PRIMARY_MODEL = "primary/qwen-plus"
PRIMARY_MODELS = '[{"id":"primary/qwen-plus","upstream":"qwen-plus"}]'

#: 一段假的视频字节：只验证「原样编码进 data URL 并能解回来」，不要求真解码。
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload"


def settings(*, base_url: str = "https://llm.example.com/compatible-mode/v1") -> LLMSettings:
    return LLMSettings(
        base_url=base_url,
        api_key="sk-test",
        timeout_sec=7.0,
        models=PRIMARY_MODELS,
    )


def client_recording(
    handler,
    *,
    base_url: str = "https://llm.example.com/compatible-mode/v1",
) -> tuple[OpenAICompatibleClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return (
        OpenAICompatibleClient(settings(base_url=base_url), transport=httpx.MockTransport(record)),
        seen,
    )


def ok_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "model": "qwen-plus",
            "choices": [
                {
                    "message": {"role": "assistant", "content": "你好"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
    )


def request_with_history() -> LlmRequest:
    return LlmRequest(
        model=PRIMARY_MODEL,
        messages=(
            LlmMessage("system", "你是助手", name="system-a"),
            LlmMessage("user", "第一轮"),
            LlmMessage("assistant", "回复"),
            LlmMessage("tool", '{"ok":true}', name="get_weather", tool_call_id="call_1"),
        ),
        params={"temperature": 0.2, "max_tokens": 64},
        request_id="req-1",
    )


@pytest.mark.asyncio
async def test_g1_messages_原样按序发出且参数透传() -> None:
    client, seen = client_recording(lambda _: ok_response())
    response = await client.complete(request_with_history())

    assert len(seen) == 1
    req = seen[0]
    assert req.method == "POST"
    assert str(req.url) == "https://llm.example.com/compatible-mode/v1/chat/completions"
    assert req.headers["Authorization"] == "Bearer sk-test"

    body = json.loads(req.content)
    assert body["messages"] == [
        {"role": "system", "content": "你是助手", "name": "system-a"},
        {"role": "user", "content": "第一轮"},
        {"role": "assistant", "content": "回复"},
        {
            "role": "tool",
            "content": '{"ok":true}',
            "name": "get_weather",
            "tool_call_id": "call_1",
        },
    ]
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == 64
    assert response.text == "你好"
    assert response.finish_reason == "stop"


@pytest.mark.asyncio
async def test_g2_平台id翻译成上游model且未知id报400() -> None:
    client, seen = client_recording(lambda _: ok_response())

    # 直接构造的 client 只认识自己这家的映射；旧 llm/* 不再直连上游名。
    with pytest.raises(BadRequest, match="未知的 LLM 模型 id"):
        await client.complete(
            LlmRequest(model="bailian/qwen-plus", messages=(LlmMessage("user", "hi"),))
        )
    with pytest.raises(BadRequest, match="未知的 LLM 模型 id"):
        await client.complete(
            LlmRequest(model="primary/deepseek-v3", messages=(LlmMessage("user", "hi"),))
        )


@pytest.mark.asyncio
async def test_llm_default_只能走完整入口的模型链() -> None:
    """客户端本身不再把 llm/default 翻译成某个供应商模型。"""
    configured = LLMSettings(base_url="https://x.example/v1", api_key="sk-x")
    client = OpenAICompatibleClient(
        configured, transport=httpx.MockTransport(lambda _: ok_response())
    )
    with pytest.raises(BadRequest, match="complete"):
        await client.complete(
            LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),))
        )


@pytest.mark.asyncio
async def test_超大响应体被中止而不是吃进内存(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """上游回一个超大正文 → 明确报错，不是把整份读进内存。

    timeout 只限时间不限字节：网关回一个超大 200 正文时，进程直接被吃满，
    而日志里一句错都没有（与 `infra/http.py` 下载链的「大小上限」纪律不一致）。
    """
    from infra.llm import client as llm_client

    monkeypatch.setattr(llm_client, "MAX_RESPONSE_BYTES", 1024)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 4096)

    client, _ = client_recording(handler)
    with pytest.raises(UpstreamError, match="正文过大") as excinfo:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )

    # 请求已经送达（上游回了东西，只是太大）→ 可能已计费：
    # **不许**被降级链当成「这家不行，换下一家」——再打一次就是第二笔账单。
    assert not client_module._should_fallback(excinfo.value)


@pytest.mark.asyncio
async def test_g3_五xx不自动重试() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={"error": "down"})

    client, seen = client_recording(handler)

    with pytest.raises(UpstreamError):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )

    assert calls == 1
    assert len(seen) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "exc"),
    [
        (401, Unauthorized),
        (403, Forbidden),
        (429, RateLimited),
        (418, BadRequest),
        (500, Exception),  # 具体类型在下面单独断言
    ],
)
async def test_g4_错误分类映射正确(status: int, exc: type[Exception]) -> None:
    client, _ = client_recording(lambda _: httpx.Response(status, json={"error": "oops"}))
    with pytest.raises(exc):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )


@pytest.mark.asyncio
async def test_上游408保留原始状态码供降级判定() -> None:
    """UpstreamError 会抹平 408/5xx；降级链要靠 upstream_status 区分。"""
    client, _ = client_recording(lambda _: httpx.Response(408, json={"error": "timeout"}))
    with pytest.raises(UpstreamError) as caught:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    assert caught.value.upstream_status == 408


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("key", "value"),
    [("model", "x"), ("messages", []), ("stream", True)],
)
async def test_params不能覆盖结构字段(key: str, value: object) -> None:
    client, seen = client_recording(lambda _: ok_response())
    with pytest.raises(BadRequest, match=key):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(LlmMessage("user", "hi"),),
                params={key: value},
            )
        )
    assert seen == []


@pytest.mark.asyncio
async def test_200错误体不再当成功空文本() -> None:
    client, _ = client_recording(
        lambda _: httpx.Response(200, json={"error": {"message": "quota exhausted"}})
    )
    with pytest.raises(UpstreamError, match="quota exhausted") as caught:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    assert caught.value.upstream_status == 200


@pytest.mark.asyncio
async def test_200缺少choices报上游错误() -> None:
    client, _ = client_recording(lambda _: httpx.Response(200, json={"choices": []}))
    with pytest.raises(UpstreamError, match="缺少 choices"):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )


@pytest.mark.asyncio
async def test_content片段数组只取文本片段() -> None:
    client, _ = client_recording(
        lambda _: httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "你"},
                                {"type": "image_url", "image_url": {"url": "x"}},
                                {"type": "text", "text": "好"},
                            ]
                        },
                        "finish_reason": "stop",
                    }
                ]
            },
        )
    )
    response = await client.complete(
        LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
    )
    assert response.text == "你好"


@pytest.mark.asyncio
async def test_content结构异常报上游错误() -> None:
    client, _ = client_recording(
        lambda _: httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": {"bad": "shape"}}, "finish_reason": "stop"}
                ]
            },
        )
    )
    with pytest.raises(UpstreamError, match="content"):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )


@pytest.mark.asyncio
async def test_上游错误正文里的密钥被脱敏() -> None:
    key = "sk-secret-abcdef123456"
    configured = LLMSettings(base_url="https://x.example/v1", api_key=key, models=PRIMARY_MODELS)
    client = OpenAICompatibleClient(
        configured,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                401, json={"error": {"message": f"Incorrect API key provided: {key}"}}
            )
        ),
    )
    with pytest.raises(Unauthorized) as caught:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    assert key not in caught.value.message
    assert key not in str(caught.value)
    assert key not in str(caught.value.args)
    assert "***" in caught.value.message


@pytest.mark.asyncio
async def test_200错误体里的密钥也被脱敏() -> None:
    key = "sk-secret-abcdef123456"
    configured = LLMSettings(base_url="https://x.example/v1", api_key=key, models=PRIMARY_MODELS)
    client = OpenAICompatibleClient(
        configured,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"error": {"message": f"bad key {key}"}}
            )
        ),
    )
    with pytest.raises(UpstreamError, match="上游响应异常") as caught:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    assert key not in caught.value.message
    assert "***" in caught.value.message


@pytest.mark.asyncio
async def test_tool_calls_解析但不执行() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-2",
                "model": "qwen-plus",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_9",
                                    "type": "function",
                                    "function": {
                                        "name": "lookup",
                                        "arguments": '{"q":"雪原"}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            },
        )

    client, _ = client_recording(handler)
    response = await client.complete(
        LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "查雪原"),))
    )
    assert response.finish_reason == "tool_calls"
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].id == "call_9"
    assert response.tool_calls[0].name == "lookup"
    # arguments 是 OpenAI 原样 JSON 字符串，不在这里 loads
    assert response.tool_calls[0].arguments == '{"q":"雪原"}'
    assert response.usage.total_tokens == 3


@pytest.mark.asyncio
async def test_usage_缺失时给全零不乱猜() -> None:
    client, _ = client_recording(
        lambda _: httpx.Response(
            200,
            json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]},
        )
    )
    response = await client.complete(
        LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
    )
    assert (response.usage.prompt_tokens, response.usage.completion_tokens) == (0, 0)


@pytest.mark.asyncio
async def test_缺base_url或缺key都是4xx不是5xx() -> None:
    no_url = OpenAICompatibleClient(
        LLMSettings(base_url="", api_key="sk-x", models=PRIMARY_MODELS)
    )
    with pytest.raises(BadRequest, match="LLM_BASE_URL"):
        await no_url.complete(LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)))

    no_key = OpenAICompatibleClient(
        LLMSettings(base_url="https://x.example/v1", api_key="", models=PRIMARY_MODELS)
    )
    with pytest.raises(BadRequest, match="LLM_API_KEY"):
        await no_key.complete(LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)))


@pytest.mark.asyncio
async def test_缺base_url或缺key标记为供应商侧失败() -> None:
    """这两项不是请求错：同一份请求换一家供应商完全可能成功。"""
    no_url = OpenAICompatibleClient(
        LLMSettings(base_url="", api_key="sk-x", models=PRIMARY_MODELS)
    )
    with pytest.raises(BadRequest) as no_url_exc:
        await no_url.complete(LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)))
    assert getattr(no_url_exc.value, "provider_scoped", False) is True

    no_key = OpenAICompatibleClient(
        LLMSettings(base_url="https://x.example/v1", api_key="", models=PRIMARY_MODELS)
    )
    with pytest.raises(BadRequest) as no_key_exc:
        await no_key.complete(LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)))
    assert getattr(no_key_exc.value, "provider_scoped", False) is True


def error_response(status: int, message: str, *, code: str | None = None) -> httpx.Response:
    body: dict[str, object] = {"error": {"message": message}}
    if code is not None:
        body["code"] = code
    return httpx.Response(status, json=body)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "message", "code"),
    [
        (404, "Model not exist.", None),
        (400, "invalid params, unknown model 'x' (2013)", None),
        (400, "model_not_found", "model_not_found"),
        (422, "不支持的模型", None),
    ],
    ids=["404", "minimax-400", "code-400", "chinese-422"],
)
async def test_供应商没有该模型标记为可降级(
    status: int, message: str, code: str | None
) -> None:
    """404 与 400/422 里明确指向模型的失败：请求没被受理，换下一家安全。"""
    client, _ = client_recording(lambda _: error_response(status, message, code=code))
    with pytest.raises(BadRequest) as exc:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    assert getattr(exc.value, "provider_scoped", False) is True


@pytest.mark.asyncio
async def test_通用400参数错不标记为可降级() -> None:
    """参数错换哪家都一样，标了会让链白白重试一遍。"""
    client, _ = client_recording(
        lambda _: error_response(400, "temperature must be <= 2")
    )
    with pytest.raises(BadRequest) as exc:
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    assert getattr(exc.value, "provider_scoped", False) is False


@pytest.mark.asyncio
async def test_文本消息的content仍然是字符串_纯文本调用不回归() -> None:
    """template_pack 之类的纯文本调用方照旧：请求体里 content 就是一个字符串。"""
    client, seen = client_recording(lambda _: ok_response())
    await client.complete(
        LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "第一轮"),))
    )
    body = json.loads(seen[0].content)
    assert body["messages"] == [{"role": "user", "content": "第一轮"}]


@pytest.mark.asyncio
async def test_视频段按video_url加base64_data_url发出() -> None:
    """视频段的 wire 形状只有一种：`video_url` + `data:video/mp4;base64,...`。"""
    client, seen = client_recording(lambda _: ok_response())
    await client.complete(
        LlmRequest(
            model=PRIMARY_MODEL,
            messages=(
                LlmMessage("system", "你是分类器"),
                LlmMessage(
                    "user",
                    (LlmTextPart("只从给定类别里选"), LlmVideoPart(VIDEO_BYTES)),
                ),
            ),
        )
    )

    body = json.loads(seen[0].content)
    assert body["messages"][0] == {"role": "system", "content": "你是分类器"}
    content = body["messages"][1]["content"]
    assert content == [
        {"type": "text", "text": "只从给定类别里选"},
        {
            "type": "video_url",
            "video_url": {
                "url": "data:video/mp4;base64,"
                + base64.b64encode(VIDEO_BYTES).decode("ascii")
            },
        },
    ]
    # 发出去的 base64 解回来必须还是原字节：不能悄悄换内容或截断
    sent = content[1]["video_url"]["url"].removeprefix("data:video/mp4;base64,")
    assert base64.b64decode(sent) == VIDEO_BYTES


@pytest.mark.asyncio
async def test_视频格式不在白名单时明确报错且不发请求() -> None:
    """不支持的格式不静默降级（不抽帧、不转码、不改字段），直接 400。"""
    client, seen = client_recording(lambda _: ok_response())
    with pytest.raises(BadRequest, match="不支持的视频格式"):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(LlmMessage("user", (LlmVideoPart(b"x", "video/webm"),)),),
            )
        )
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("part", "match"),
    [
        # 最常见的误用：调用方自己先 base64 了，b64encode 会直接 TypeError
        (LlmVideoPart("QUJD", "video/mp4"), "不能是已 base64 的字符串"),
        # 页面/JSON 透传回来的是 null 或 bytes：`.strip()` 会 AttributeError
        (LlmVideoPart(VIDEO_BYTES, None), "视频媒体类型必须是字符串"),
        (LlmVideoPart(VIDEO_BYTES, b"video/mp4"), "视频媒体类型必须是字符串"),
        # 数字/路径之类：b64encode 同样 TypeError
        (LlmVideoPart(1234, "video/mp4"), "必须是 bytes/bytearray/memoryview"),
    ],
    ids=["str-data", "none-media-type", "bytes-media-type", "int-data"],
)
async def test_视频段类型不对时400且不发请求(part: LlmVideoPart, match: str) -> None:
    """形状错是调用方的错：必须 400 说明原因，不能穿成 500。"""
    client, seen = client_recording(lambda _: ok_response())
    with pytest.raises(BadRequest, match=match):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", (part,)),))
        )
    assert seen == []


@pytest.mark.asyncio
async def test_视频段bytearray与memoryview可按原字节编码() -> None:
    """守卫只挡「形状不对」，合法的字节视图仍然能发（bytearray/memoryview 免拷贝）。"""
    client, seen = client_recording(lambda _: ok_response())
    await client.complete(
        LlmRequest(
            model=PRIMARY_MODEL,
            messages=(
                LlmMessage(
                    "user", (LlmVideoPart(bytearray(VIDEO_BYTES), "video/mp4"),)
                ),
                LlmMessage("user", (LlmVideoPart(memoryview(VIDEO_BYTES)),)),
            ),
        )
    )
    content = json.loads(seen[0].content)["messages"]
    for message in content:
        url = message["content"][0]["video_url"]["url"]
        assert base64.b64decode(url.removeprefix("data:video/mp4;base64,")) == VIDEO_BYTES


@pytest.mark.asyncio
async def test_不认识的内容段类型明确报错且不发请求() -> None:
    client, seen = client_recording(lambda _: ok_response())
    with pytest.raises(BadRequest, match="不支持的 LLM 内容段类型"):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                # 裸字符串段是最容易误用的形状：它不会被当成文本段
                messages=(LlmMessage("user", ("裸字符串段",)),),
            )
        )
    assert seen == []


@pytest.mark.asyncio
async def test_空内容段与空视频都明确报错() -> None:
    client, seen = client_recording(lambda _: ok_response())
    with pytest.raises(BadRequest, match="至少一段"):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", ()),))
        )
    with pytest.raises(BadRequest, match="视频内容为空"):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(LlmMessage("user", (LlmVideoPart(b""),)),),
            )
        )
    assert seen == []


@pytest.mark.asyncio
async def test_多模态请求同样不自动重试() -> None:
    """带视频的请求更不能重试：一次 50MB 的重复提交等于重复计费。"""
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={"error": "down"})

    client, seen = client_recording(handler)
    with pytest.raises(UpstreamError):
        await client.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(LlmMessage("user", (LlmVideoPart(VIDEO_BYTES),)),),
            )
        )
    assert calls == 1
    assert len(seen) == 1


# --------------------------------------------------------------------------- #
# 默认模型/降级链：只对 llm/default 生效，且只对「明确失败」降级。
# --------------------------------------------------------------------------- #
class _FakeClient:
    """替换 OpenAICompatibleClient：按 base_url 决定成功还是抛错。"""

    behavior: dict[str, BaseException | None] = {}
    calls: list[str] = []
    base_urls: list[str] = []
    timeouts: list[float | None] = []

    def __init__(
        self,
        settings: LLMSettings,
        *,
        model_map: dict[str, str] | None = None,
        api_key_env: str = "",
        vendor: str = "",
        model_specs: dict[str, object] | None = None,
    ) -> None:
        self.base_url = settings.base_url
        self.model_map = model_map or {}
        self.model_specs = model_specs or {}

    async def complete(
        self,
        request: LlmRequest,
        *,
        timeout_sec: float | None = None,
    ) -> LlmResponse:
        _FakeClient.calls.append(request.model)
        _FakeClient.base_urls.append(self.base_url)
        _FakeClient.timeouts.append(timeout_sec)
        outcome = _FakeClient.behavior.get(self.base_url)
        if isinstance(outcome, BaseException):
            raise outcome
        return LlmResponse(
            text="ok",
            model=request.model,
            finish_reason="stop",
            usage=LlmUsage(1, 1, 2),
            platform_model=request.model,
        )


@pytest.fixture
def llm_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """隔离 LLM_* 环境与 .env，并替换掉真实客户端。"""
    import infra.env_settings as env_settings
    import infra.llm.providers.source as source

    env_file = tmp_path / ".env"
    env_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(source, "_ENV_PATH", env_file)
    for key in list(os.environ):
        if key.startswith("LLM_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_MODEL_CHAIN", "[]")
    monkeypatch.setattr(client_module, "OpenAICompatibleClient", _FakeClient)
    env_settings.clear_cache()
    _FakeClient.behavior = {}
    _FakeClient.calls = []
    _FakeClient.base_urls = []
    _FakeClient.timeouts = []
    yield
    env_settings.clear_cache()


def _set_provider(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    base_url: str,
    models: str,
) -> None:
    prefix = f"LLM_{name.upper()}"
    monkeypatch.setenv(f"{prefix}_BASE_URL", base_url)
    monkeypatch.setenv(f"{prefix}_API_KEY", "sk-test")
    monkeypatch.setenv(f"{prefix}_MODELS", models)


async def _ask_default() -> LlmResponse:
    return await complete_via_chain(
        LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),))
    )


@pytest.mark.asyncio
async def test_单次超时覆盖客户端默认() -> None:
    """per-request timeout 必须真的落到请求上，而不是只存在函数签名里。"""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok_response()

    client = OpenAICompatibleClient(
        settings(),
        transport=httpx.MockTransport(record),
    )
    await client.complete(
        LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
        timeout_sec=3.5,
    )
    assert seen[0].extensions["timeout"]["read"] == 3.5


@pytest.mark.asyncio
async def test_超时为零或负数直接400() -> None:
    client, seen = client_recording(lambda _: ok_response())
    with pytest.raises(BadRequest, match="必须大于 0"):
        await client.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),)),
            timeout_sec=0,
        )
    assert seen == []


@pytest.mark.asyncio
async def test_总预算耗尽后不再发请求(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    monkeypatch.setattr(client_module, "_now", lambda: 100.0)

    with pytest.raises(UpstreamError, match="总预算"):
        await complete_via_chain(
            LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),)),
            deadline=99.0,
        )
    assert _FakeClient.calls == []


@pytest.mark.asyncio
async def test_总预算在降级前用尽时抛当前错误且不调下一个(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": RateLimited("busy")}
    ticks = iter([0.0, 100.0])
    monkeypatch.setattr(client_module, "_now", lambda: next(ticks))

    with pytest.raises(RateLimited, match="busy"):
        await complete_via_chain(
            LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),)),
            deadline=50.0,
        )
    assert _FakeClient.calls == ["minimax/flash"]


@pytest.mark.asyncio
async def test_降级时每次尝试都拿到不超过剩余预算的超时(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": RateLimited("busy")}
    ticks = iter([0.0, 5.0])
    monkeypatch.setattr(client_module, "_now", lambda: next(ticks))

    response = await complete_via_chain(
        LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),)),
        timeout_sec=20.0,
        deadline=15.0,
    )
    assert response.platform_model == "primary/qwen"
    # 第一次 min(20, 15-0)=15s、第二次 min(20, 15-5)=10s
    assert _FakeClient.timeouts == [15.0, 10.0]


@pytest.mark.asyncio
async def test_默认模型_429时按链降级(
    monkeypatch: pytest.MonkeyPatch,
    llm_runtime: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": RateLimited("busy")}

    response = await _ask_default()
    assert response.platform_model == "primary/qwen"
    assert _FakeClient.calls == ["minimax/flash", "primary/qwen"]
    assert _FakeClient.base_urls == [
        "https://minimax.example/v1",
        "https://primary.example/v1",
    ]
    # 降级日志要带原因：只有异常类名的话，401 与 5xx 长得一样
    assert any("busy" in record.message for record in caplog.records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    [
        Unauthorized("bad key"),
        Forbidden("denied"),
        UpstreamError("upstream 503"),
        httpx.ConnectTimeout("connect timeout"),
    ],
    ids=["401", "403", "5xx", "connect-timeout"],
)
async def test_默认模型_其它明确失败也会降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None, outcome: BaseException
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    if isinstance(outcome, UpstreamError):
        outcome.upstream_status = 503
    _FakeClient.behavior = {"https://minimax.example/v1": outcome}

    response = await _ask_default()
    assert response.platform_model == "primary/qwen"
    assert _FakeClient.calls == ["minimax/flash", "primary/qwen"]


@pytest.mark.asyncio
async def test_默认模型_400不降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": BadRequest("bad params")}

    with pytest.raises(BadRequest):
        await _ask_default()
    assert _FakeClient.calls == ["minimax/flash"]


@pytest.mark.asyncio
async def test_视频段类型错误在默认链上不换供应商(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    """视频段形状错是请求本身的错：换一家只会得到同样的 400，不能重打一遍。

    错误对象取自真实适配层（不走测试手捏），保证「不降级」的结论来自生产路径。
    """
    real, seen = client_recording(
        lambda _: ok_response(), base_url="https://minimax.example/v1"
    )
    with pytest.raises(BadRequest, match="不能是已 base64 的字符串") as bad:
        await real.complete(
            LlmRequest(
                model=PRIMARY_MODEL,
                messages=(LlmMessage("user", (LlmVideoPart("QUJD"),)),),
            )
        )
    assert seen == []  # 适配层拦在发请求之前
    assert getattr(bad.value, "provider_scoped", False) is False

    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": bad.value}

    with pytest.raises(BadRequest, match="不能是已 base64 的字符串"):
        await _ask_default()
    assert _FakeClient.calls == ["minimax/flash"]


@pytest.mark.asyncio
async def test_默认模型_供应商没有该模型时降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    """「这家没有这个模型」是供应商侧配置问题，不是请求错：链要换下一家。

    2026-11-28 实测：qwen 返回 404 Model not exist，MiniMax 返回 400
    unknown model；两种都必须降级，否则默认模型选错一个名字就整条链停住。
    """
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')

    # 用真实客户端走一遍 404 分类，保证标记来自生产路径而不是测试手捏。
    real = OpenAICompatibleClient(
        settings(base_url="https://minimax.example/v1"),
        transport=httpx.MockTransport(
            lambda _: error_response(404, "Model not exist.")
        ),
    )
    with pytest.raises(BadRequest) as missing:
        await real.complete(
            LlmRequest(model=PRIMARY_MODEL, messages=(LlmMessage("user", "hi"),))
        )
    _FakeClient.behavior = {"https://minimax.example/v1": missing.value}

    response = await _ask_default()
    assert response.platform_model == "primary/qwen"
    assert _FakeClient.calls == ["minimax/flash", "primary/qwen"]


@pytest.mark.asyncio
async def test_默认模型_读超时不降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    """读超时 = 请求已发出，上游可能已受理；降级会重复计费。"""
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": httpx.ReadTimeout("slow")}

    with pytest.raises(httpx.ReadTimeout):
        await _ask_default()
    assert _FakeClient.calls == ["minimax/flash"]


@pytest.mark.asyncio
async def test_默认模型_408不降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    timeout = UpstreamError("upstream timeout")
    timeout.upstream_status = 408
    _FakeClient.behavior = {"https://minimax.example/v1": timeout}

    with pytest.raises(UpstreamError):
        await _ask_default()
    assert _FakeClient.calls == ["minimax/flash"]


@pytest.mark.asyncio
async def test_默认模型_连接失败会降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": httpx.ConnectError("refused")}

    response = await _ask_default()
    assert response.platform_model == "primary/qwen"
    assert _FakeClient.calls == ["minimax/flash", "primary/qwen"]


@pytest.mark.asyncio
async def test_默认模型_整条链失败时抛最后一个错误(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {
        "https://minimax.example/v1": RateLimited("a"),
        "https://primary.example/v1": RateLimited("b"),
    }

    with pytest.raises(RateLimited, match="b"):
        await _ask_default()
    assert _FakeClient.calls == ["minimax/flash", "primary/qwen"]


@pytest.mark.asyncio
async def test_显式模型不走降级(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')
    _FakeClient.behavior = {"https://minimax.example/v1": RateLimited("busy")}

    with pytest.raises(RateLimited):
        await complete_via_chain(
            LlmRequest(model="minimax/flash", messages=(LlmMessage("user", "hi"),))
        )
    assert _FakeClient.calls == ["minimax/flash"]
    assert _FakeClient.base_urls == ["https://minimax.example/v1"]


@pytest.mark.asyncio
async def test_具名供应商路由到自己的网关(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )

    response = await complete_via_chain(
        LlmRequest(model="minimax/flash", messages=(LlmMessage("user", "hi"),))
    )
    assert response.platform_model == "minimax/flash"
    assert _FakeClient.base_urls == ["https://minimax.example/v1"]


@pytest.mark.asyncio
async def test_链为空时llm_default直接400(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    with pytest.raises(BadRequest, match="没有可用模型"):
        await _ask_default()
    assert _FakeClient.calls == []


@pytest.mark.asyncio
async def test_具名供应商未配置时是400而不是静默回落(
    llm_runtime: None,
) -> None:
    with pytest.raises(BadRequest, match="LLM_MINIMAX_BASE_URL"):
        await complete_via_chain(
            LlmRequest(model="minimax/flash", messages=(LlmMessage("user", "hi"),))
        )
    assert _FakeClient.calls == []


def test_provider_of与load_provider按前缀取配置(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    from infra.llm.providers.openai_compatible import load_provider, resolve_model
    from infra.llm.providers.source import provider_of

    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        # 手工/环境变量配置的旧形状：具名供应商仍写 llm/*；运行时也要迁到前缀下。
        '[{"id":"minimax/flash","upstream":"MiniMax"}]',
    )
    assert provider_of("primary/qwen") == "primary"
    assert provider_of("minimax/flash") == "minimax"
    with pytest.raises(ValueError, match="停用|前缀"):
        provider_of("llm/qwen")

    runtime = load_provider("minimax")
    assert runtime.settings.base_url == "https://minimax.example/v1"
    assert runtime.api_key_env == "LLM_MINIMAX_API_KEY"
    assert resolve_model("minimax/flash", runtime.settings, runtime.model_map) == "MiniMax"


def test_invalid_platform_id_is_a_bad_request_not_a_500() -> None:
    """无前缀 / `llm/*` 的模型 id 是用户配置错误，不能穿成 500。"""
    import asyncio

    from infra.llm.client import complete as complete_once

    with pytest.raises(BadRequest, match="模型 id|前缀"):
        asyncio.run(
            complete_once(
                LlmRequest(model="gpt-4", messages=(LlmMessage("user", "hi"),))
            )
        )


def test_malformed_usage_does_not_fail_a_paid_response() -> None:
    """usage 畸形时按 0 处理：请求已送达并可能计费，不能因此 500。"""
    from infra.llm.client import OpenAICompatibleClient

    usage = OpenAICompatibleClient._parse_usage(
        {
            "usage": {
                "prompt_tokens": "n/a",
                "completion_tokens": {"n": 1},
                "total_tokens": -5,
            }
        }
    )
    assert usage == LlmUsage(0, 0, 0)


@pytest.mark.asyncio
async def test_chain_skips_a_provider_with_broken_config(
    monkeypatch: pytest.MonkeyPatch, llm_runtime: None
) -> None:
    """链里某家缺配置/坏模型表：跳过它，不要整条链停住。"""
    # minimax 只有 MODELS，没有 BASE_URL
    monkeypatch.setenv(
        "LLM_MINIMAX_MODELS", '[{"id":"minimax/flash","upstream":"MiniMax"}]'
    )
    _set_provider(
        monkeypatch,
        "primary",
        "https://primary.example/v1",
        '[{"id":"primary/qwen","upstream":"qwen"}]',
    )
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["minimax/flash","primary/qwen"]')

    response = await _ask_default()

    assert response.platform_model == "primary/qwen"
    assert _FakeClient.calls == ["primary/qwen"]


def test_fetch_upstream_models_shares_error_classification() -> None:
    """`/models` 拉取走统一适配层：非 JSON 是上游 502，HTTP 4xx 是 400。"""
    import asyncio

    import httpx

    from infra.llm.client import fetch_upstream_models

    def transport(status: int, body: object = None, text: str | None = None):
        def handle(request: httpx.Request) -> httpx.Response:
            if text is None:
                return httpx.Response(status, json=body)
            return httpx.Response(status, text=text)

        return httpx.MockTransport(handle)

    ids = asyncio.run(
        fetch_upstream_models(
            "https://x.example/v1",
            "sk",
            transport=transport(200, {"data": [{"id": "a"}, {"id": "b"}]}),
        )
    )
    assert ids == ["a", "b"]

    with pytest.raises(UpstreamError):
        asyncio.run(
            fetch_upstream_models(
                "https://x.example/v1",
                "sk",
                transport=transport(200, text="<html>"),
            )
        )
    with pytest.raises(BadRequest):
        asyncio.run(
            fetch_upstream_models("https://x.example/v1", "sk", transport=transport(500, {"x": 1}))
        )


# --------------------------------------------------------------------------- #
# 压缩响应：httpx 已在 aiter_bytes() 解压，重建 response 不能保留传输头
# （否则 .json() 二次解压 → zlib -3）
# --------------------------------------------------------------------------- #


def _compressed_json(payload: object, encoding: str) -> bytes:
    import gzip
    import json
    import zlib

    raw = json.dumps(payload).encode("utf-8")
    if encoding == "gzip":
        return gzip.compress(raw)
    return zlib.compress(raw)


def _compressed_response(status: int, payload: object, encoding: str) -> httpx.Response:
    return httpx.Response(
        status,
        content=_compressed_json(payload, encoding),
        headers={"content-encoding": encoding, "content-type": "application/json"},
    )


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_fetch_upstream_models_handles_compressed_json(encoding: str) -> None:
    import asyncio

    from infra.llm.client import fetch_upstream_models

    transport = httpx.MockTransport(
        lambda _request: _compressed_response(
            200, {"data": [{"id": "qwen-max"}, {"id": "qwen-plus"}]}, encoding
        )
    )

    ids = asyncio.run(
        fetch_upstream_models("https://x.example/v1", "sk", transport=transport)
    )

    assert ids == ["qwen-max", "qwen-plus"]


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_chat_completion_handles_compressed_json(encoding: str) -> None:
    import asyncio

    payload = {
        "id": "chatcmpl-gzip",
        "model": "qwen-plus",
        "choices": [
            {"message": {"role": "assistant", "content": "压缩回复"}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
    }
    client, _ = client_recording(
        lambda _request: _compressed_response(200, payload, encoding)
    )

    response = asyncio.run(client.complete(request_with_history()))

    assert response.text == "压缩回复"


def test_compressed_error_body_keeps_upstream_detail() -> None:
    """错误响应也走重建：gzip 的 429 正文仍要能读出上游 message。"""
    import asyncio

    client, _ = client_recording(
        lambda _request: _compressed_response(
            429, {"error": {"message": "quota gzip exceeded"}}, "gzip"
        )
    )

    with pytest.raises(RateLimited) as exc_info:
        asyncio.run(client.complete(request_with_history()))

    assert "quota gzip exceeded" in str(exc_info.value)


def test_decoded_response_drops_transport_headers() -> None:
    import gzip

    from infra.llm.client import _decoded_response

    raw = httpx.Response(
        200,
        headers={
            "content-encoding": "gzip",
            "content-length": "999",
            "transfer-encoding": "chunked",
            "content-type": "application/json; charset=utf-8",
        },
        content=gzip.compress(b'{"ok": true}'),
        request=httpx.Request("GET", "https://x.example/v1/models"),
    )

    rebuilt = _decoded_response(raw, b'{"ok": true}')

    assert rebuilt.headers.get("content-encoding") is None
    # 原值 999 不能保留（过滤掉；httpx 视实现可能补一个正确值）
    assert rebuilt.headers.get("content-length") in {
        None,
        str(len(b'{"ok": true}')),
    }
    assert rebuilt.headers.get("transfer-encoding") is None
    assert rebuilt.headers.get("content-type", "").startswith("application/json")
    assert rebuilt.json() == {"ok": True}


@pytest.mark.asyncio
async def test_显式模型可按候选链降级(llm_runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/a","upstream":"A"}]',
    )
    _set_provider(
        monkeypatch,
        "qwen",
        "https://qwen.example/v1",
        '[{"id":"qwen/b","upstream":"B"}]',
    )
    bottleneck = UpstreamError("LLM minimax 上游异常（HTTP 529）")
    bottleneck.upstream_status = 529
    _FakeClient.behavior = {"https://minimax.example/v1": bottleneck}
    response = await complete_via_chain(
        LlmRequest(model="minimax/a", messages=(LlmMessage("user", "hi"),)),
        fallback_models=("qwen/b",),
    )
    assert response.text == "ok"
    assert _FakeClient.calls == ["minimax/a", "qwen/b"]


@pytest.mark.asyncio
async def test_显式模型不降级通用400错误(llm_runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    _set_provider(
        monkeypatch,
        "minimax",
        "https://minimax.example/v1",
        '[{"id":"minimax/a","upstream":"A"}]',
    )
    _set_provider(
        monkeypatch,
        "qwen",
        "https://qwen.example/v1",
        '[{"id":"qwen/b","upstream":"B"}]',
    )
    _FakeClient.behavior = {"https://minimax.example/v1": BadRequest("参数不合法")}
    with pytest.raises(BadRequest):
        await complete_via_chain(
            LlmRequest(model="minimax/a", messages=(LlmMessage("user", "hi"),)),
            fallback_models=("qwen/b",),
        )
    assert _FakeClient.calls == ["minimax/a"]
