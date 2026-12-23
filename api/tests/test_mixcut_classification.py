"""素材分类测试接口：只读、视频限制、模型能力与解析失败。

这些用例不打通真实模型：`modules.mixcut.classification.llm_complete` 被替换成
记录请求的假函数，`get_resolver` 返回一份假的 LLM 供应商快照。断言的是
HTTP 外部行为 + 真正发给 LLM 的请求形状（原始字节、提示词、参数、预算）。

网关错误那几条走真实链路（`infra.llm.complete` → 供应商加载 → 客户端），
只把客户端的 `httpx` 传输换成 `MockTransport`：验的是「4xx/413/429 原样透传」，
不是「把假异常再抛一次」。
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from library_support import (
    insert_asset,
    make_user,
    put_blob,
)

from core import audit
from infra.llm import LlmResponse, LlmUsage
from modules.mixcut import classification, classification_config
from modules.mixcut.schema import MixcutClassifyTestIn

API = "/api/v1"
PROVIDER = "clsfy"
VIDEO_MODEL = f"{PROVIDER}/vlm"
TEXT_MODEL = f"{PROVIDER}/text"
#: 网关错误用例用的供应商：走环境变量（真实 resolver 路径），与假快照互不干扰。
GATEWAY_PROVIDER = "gwtest"
GATEWAY_MODEL = f"{GATEWAY_PROVIDER}/vlm"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-classification"


class _Call:
    def __init__(
        self,
        request: Any,
        timeout_sec: float | None,
        deadline: float | None,
    ) -> None:
        self.request = request
        self.timeout_sec = timeout_sec
        self.deadline = deadline


def _admin(client: TestClient) -> tuple[dict[str, str], str]:
    response = client.post(
        f"{API}/identity/login",
        json={"username": "admin", "password": "admin@12345"},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    return {"Authorization": f"Bearer {body['accessToken']}"}, str(body["user"]["id"])


def _install_provider(
    monkeypatch,
    *,
    models: list[dict[str, Any]] | None = None,
) -> None:
    table = models or [
        {
            "id": VIDEO_MODEL,
            "upstream": "vlm",
            "capabilities": ["text", "video"],
        },
        {"id": TEXT_MODEL, "upstream": "text-small", "capabilities": ["text"]},
    ]
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(table),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )


def _install_completion(
    monkeypatch,
    *,
    text: str,
    usage: tuple[int, int, int] = (11, 7, 18),
    finish_reason: str = "stop",
) -> list[_Call]:
    seen: list[_Call] = []

    async def fake(
        request: Any, *, timeout_sec: float | None = None, deadline: float | None = None
    ) -> LlmResponse:
        seen.append(_Call(request, timeout_sec, deadline))
        prompt, completion, total = usage
        return LlmResponse(
            text=text,
            model="vlm",
            finish_reason=finish_reason,
            usage=LlmUsage(prompt, completion, total),
            platform_model=VIDEO_MODEL,
        )

    monkeypatch.setattr(classification, "llm_complete", fake)
    return seen


def _create_tag(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        f"{API}/mixcut/tags",
        json={
            "categoryId": "cat_front",
            "name": f"分类标签-{uuid.uuid4().hex[:8]}",
            "sortOrder": 90,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _insert_non_video_reference(owner_id: str, library_asset_id: str) -> str:
    """非视频引用不能再走加入接口（那里现在直接 422）；直接落一行引用，
    保留「分类入口自己也要拒绝非视频」的防线测试。"""
    from core.ports.library_lookup import get_library_lookup
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAsset
    from modules.mixcut.service import refresh_asset_projections

    async def run() -> str:
        async with get_session_factory()() as session:
            row = MixcutAsset(
                library_asset_id=library_asset_id,
                product_id="",
                folder_id="",
                category_id=None,
                created_by=owner_id,
            )
            session.add(row)
            await session.flush()
            await refresh_asset_projections(
                session, get_library_lookup(), [library_asset_id]
            )
            await session.commit()
            return row.id

    return asyncio.run(run())


def _video_reference(
    client: TestClient,
    headers: dict[str, str],
    owner_id: str,
    *,
    data: bytes = VIDEO_BYTES,
    duration: float = 12.0,
    size_bytes: int | None = None,
    kind: str = "video",
    mime_type: str = "video/mp4",
    visibility: str = "personal",
    storage_key: str | None = None,
) -> tuple[str, str]:
    key = storage_key or put_blob(
        f"mixcut-classify/{uuid.uuid4().hex}.mp4", data, mime_type
    )
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind=kind,
        mime_type=mime_type,
        storage_key=key,
        duration=duration,
        size_bytes=len(data) if size_bytes is None else size_bytes,
        visibility=visibility,
        name=f"分类素材-{uuid.uuid4().hex[:6]}.mp4",
    )
    if kind != "video":
        return _insert_non_video_reference(owner_id, library_asset_id), library_asset_id
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [library_asset_id]},
        headers=headers,
    )
    assert added.status_code == 201, added.text
    items = client.get(
        f"{API}/mixcut/assets",
        params={"libraryAssetId": library_asset_id},
        headers=headers,
    ).json()["data"]["items"]
    assert len(items) == 1, items
    return str(items[0]["id"]), library_asset_id


def _payload(reference_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "assetId": reference_id,
        "modelId": VIDEO_MODEL,
        "systemPrompt": "自定义分类提示词",
        "temperature": 0.3,
        "maxTokens": 256,
        "timeoutSec": 45,
        "budgetSec": 60,
        "extraParams": {"top_p": 0.9},
    }
    body.update(overrides)
    return body


def _answer(category_id: str, tag_ids: list[str], confidence: float = 0.82) -> str:
    return (
        "```json\n"
        + json.dumps(
            {
                "categoryId": category_id,
                "tagIds": tag_ids,
                "confidence": confidence,
                "reason": "画面与类别描述一致",
            },
            ensure_ascii=False,
        )
        + "\n```"
    )


def test_global_limits_are_the_business_limits() -> None:
    """50MB / 30 秒是全局业务上限，测试与生产分类共用同一份常量。"""
    assert classification.MAX_VIDEO_BYTES == 50 * 1024 * 1024
    assert classification.MAX_VIDEO_DURATION_SEC == 30.0


def test_classification_test_returns_parsed_result_and_sends_raw_video(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    tag_id = _create_tag(client, headers)
    seen = _install_completion(monkeypatch, text=_answer("cat_front", [tag_id]))
    reference_id, _ = _video_reference(client, headers, owner_id, duration=12.0)

    started = time.monotonic()
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert data["ok"] is True
    assert data["error"] == ""
    assert data["model"] == VIDEO_MODEL
    assert data["rawResponse"].startswith("```json")
    assert data["finishReason"] == "stop"
    assert data["usage"] == {
        "promptTokens": 11,
        "completionTokens": 7,
        "totalTokens": 18,
    }
    assert data["elapsedMs"] >= 0
    assert data["result"] == {
        "categoryId": "cat_front",
        "categoryName": "前段",
        "tagIds": [tag_id],
        "tagNames": [next(
            item["name"]
            for item in client.get(f"{API}/mixcut/taxonomy", headers=headers)
            .json()["data"]["tags"]
            if item["id"] == tag_id
        )],
        "confidence": 0.82,
        "reason": "画面与类别描述一致",
    }

    # 一次请求只调用一次、只带一个视频段，且任务层交的是原始字节（不是 base64）。
    assert len(seen) == 1
    call = seen[0]
    assert call.request.model == VIDEO_MODEL
    assert call.request.params == {
        "temperature": 0.3,
        "max_tokens": 256,
        "top_p": 0.9,
    }
    assert call.timeout_sec == 45
    assert call.deadline is not None
    assert started < call.deadline <= started + 60.5

    system, user = call.request.messages
    assert system.role == "system"
    assert system.content == "自定义分类提示词"
    text_part, video_part = user.content
    assert text_part.text.startswith("任务：判断这条短视频")
    assert "现有类别与标签" in text_part.text
    assert "categoryId=cat_front" in text_part.text
    assert f"tagId={tag_id}" in text_part.text
    assert "素材文件名：分类素材-" in text_part.text
    assert "素材时长：12.0 秒" in text_part.text
    assert '"categoryId": "..."' in text_part.text
    assert video_part.data == VIDEO_BYTES
    assert not isinstance(video_part.data, str)
    assert video_part.media_type == "video/mp4"


def test_blank_system_prompt_uses_builtin_default(client: TestClient, monkeypatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(
        monkeypatch,
        text=json.dumps(
            {"categoryId": "", "tagIds": [], "confidence": 0.1, "reason": "看不出"}
        ),
    )
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, systemPrompt="   "),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert seen[0].request.messages[0].content == classification.DEFAULT_SYSTEM_PROMPT


def test_non_video_model_is_rejected_before_reading_bytes(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(
        client,
        headers,
        owner_id,
        # 存储键故意不存在：如果能力校验没先拦住，就会变成 502 而不是 400。
        storage_key="mixcut-classify/does-not-exist.mp4",
    )

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, modelId=TEXT_MODEL),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "未标记「视频」能力" in response.json()["message"]
    assert seen == []


def test_unknown_model_is_rejected(client: TestClient, monkeypatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, modelId=f"{PROVIDER}/missing"),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "模型映射" in response.json()["message"]
    assert seen == []


def test_oversize_metadata_is_rejected_before_reading(client: TestClient, monkeypatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(
        client,
        headers,
        owner_id,
        size_bytes=classification.MAX_VIDEO_BYTES + 1,
        storage_key="mixcut-classify/does-not-exist.mp4",
    )

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "50MB" in response.json()["message"]
    assert "自动压缩" in response.json()["message"]
    assert seen == []


def test_real_bytes_over_limit_is_rejected_after_reading(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    monkeypatch.setattr(classification, "MAX_VIDEO_BYTES", 16)
    reference_id, _ = _video_reference(
        client, headers, owner_id, data=b"x" * 32, size_bytes=0
    )

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "上限" in response.json()["message"]
    assert seen == []


def test_overlong_and_unknown_duration_are_rejected(client: TestClient, monkeypatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))

    overlong, _ = _video_reference(client, headers, owner_id, duration=30.5)
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(overlong),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "30 秒上限" in response.json()["message"]

    unknown, _ = _video_reference(client, headers, owner_id, duration=0.0)
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(unknown),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "无法确认素材时长" in response.json()["message"]
    assert seen == []


def test_non_video_asset_is_rejected(client: TestClient, monkeypatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(
        client, headers, owner_id, kind="image", mime_type="image/png"
    )

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "只支持视频素材" in response.json()["message"]
    assert seen == []


def test_extra_params_cannot_override_structural_fields(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, extraParams={"temperature": 0.9}),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "额外参数不能包含" in response.json()["message"]
    assert seen == []


def test_parse_failure_returns_raw_response_and_explicit_error(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    raw = "我觉得这是前段，但我不太确定。"
    _install_completion(monkeypatch, text=raw, finish_reason="stop")
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["ok"] is False
    assert data["result"] is None
    assert data["rawResponse"] == raw
    assert "JSON" in data["error"]
    assert data["usage"]["totalTokens"] == 18


def test_model_inventing_a_category_or_mismatching_tags_is_a_parse_failure(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    tag_id = _create_tag(client, headers)
    reference_id, _ = _video_reference(client, headers, owner_id)

    _install_completion(monkeypatch, text=_answer("cat_brand_new", []))
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ok"] is False
    assert "不在现有类别" in response.json()["data"]["error"]

    _install_completion(monkeypatch, text=_answer("cat_mid", [tag_id]))
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ok"] is False
    assert "不属于所选类别" in response.json()["data"]["error"]


def test_test_run_does_not_write_asset_or_tags(client: TestClient, monkeypatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    tag_id = _create_tag(client, headers)
    _install_completion(monkeypatch, text=_answer("cat_front", [tag_id]))
    reference_id, _ = _video_reference(client, headers, owner_id)

    before = client.get(f"{API}/mixcut/assets/{reference_id}", headers=headers)
    assert before.status_code == 200, before.text

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ok"] is True

    after = client.get(f"{API}/mixcut/assets/{reference_id}", headers=headers)
    assert after.status_code == 200, after.text
    assert after.json()["data"] == before.json()["data"]


def test_test_run_does_not_write_production_classification_settings(
    client: TestClient, monkeypatch
) -> None:
    """测试页的临时参数不落生产配置：只有显式保存接口才写。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(client, headers, owner_id)

    before = client.get(f"{API}/mixcut/classification/settings", headers=headers)
    assert before.status_code == 200, before.text

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, systemPrompt="临时提示词", temperature=0.9),
        headers=headers,
    )
    assert response.status_code == 200, response.text

    after = client.get(f"{API}/mixcut/classification/settings", headers=headers)
    assert after.status_code == 200, after.text
    assert after.json()["data"] == before.json()["data"]
    assert after.json()["data"]["customized"] is False


def test_permission_is_llm_config_write_not_classify(
    client: TestClient, monkeypatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _install_completion(monkeypatch, text=_answer("", []))
    # 团队可见：拿到 llm_config:write 的配置管理员不必额外拥有素材管理权限。
    reference_id, _ = _video_reference(
        client, admin, owner_id, visibility="team"
    )

    _, viewer = make_user(client, admin, ["llm_config:write"])
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=viewer,
    )
    assert response.status_code == 200, response.text

    _, other = make_user(client, admin, ["mixcut:asset:read"])
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=other,
    )
    assert response.status_code == 403, response.text
    assert "llm_config:write" in response.json()["message"]


def test_schema_defaults_match_the_contract() -> None:
    """入参默认值固定：页面不填这些字段时请求仍然可预期。"""
    payload = MixcutClassifyTestIn(asset_id="ref", model_id="p/m")
    assert payload.temperature == 0.2
    assert payload.max_tokens == 1024
    assert payload.timeout_sec == 120
    assert payload.budget_sec == 180
    assert payload.extra_params == {}


# --------------------------------------------------------------------------- #
# 网关拒绝：4xx / 413 / 429 原样透传，不重试、不换模型、不改写上游原因
# --------------------------------------------------------------------------- #


def _env_provider(monkeypatch) -> None:
    """用环境变量装一个真供应商：真实 resolver + 真实 `load_provider` 都能读到。

    错误透传必须验真实链路（加载供应商 → 适配层 → 客户端分类），只在
    `classification.llm_complete` 上抛假异常测不到「分类没被抹平」。
    """
    prefix = f"LLM_{GATEWAY_PROVIDER.upper()}"
    monkeypatch.setenv(f"{prefix}_BASE_URL", "https://gateway.example.com/v1")
    monkeypatch.setenv(f"{prefix}_API_KEY", "sk-gateway")
    monkeypatch.setenv(
        f"{prefix}_MODELS",
        json.dumps(
            [
                {
                    "id": GATEWAY_MODEL,
                    "upstream": "vlm",
                    "capabilities": ["text", "video"],
                }
            ]
        ),
    )


def _install_gateway(monkeypatch, status: int, *, detail: str) -> list[httpx.Request]:
    """把适配层的 httpx 客户端换成 MockTransport：不发真实请求。"""
    from infra.llm.client import OpenAICompatibleClient

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={"error": detail})

    def fake_client(self: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=10.0)

    monkeypatch.setattr(OpenAICompatibleClient, "_client", fake_client)
    return seen


@pytest.mark.parametrize(
    ("status", "http_status"),
    [
        (400, 400),  # 普通 4xx：原样 400，不重试
        (413, 400),  # 请求体过大：上游原因要看得见
        (429, 429),  # 限流：429 语义不能变
    ],
)
def test_gateway_rejection_is_passed_through(
    client: TestClient, monkeypatch, status: int, http_status: int
) -> None:
    headers, owner_id = _admin(client)
    _env_provider(monkeypatch)
    calls = _install_gateway(monkeypatch, status, detail="payload too large")
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, modelId=GATEWAY_MODEL),
        headers=headers,
    )
    assert response.status_code == http_status, response.text
    message = response.json()["message"]
    # 分类（异常类型 + 状态码）与上游原因都原样出来，不被包成 500 / 统一文案。
    assert f"HTTP {status}" in message
    assert "payload too large" in message
    # 显式模型 id 只发一次：网关拒绝不触发降级、不重试、不换模型。
    assert len(calls) == 1
    assert str(calls[0].url) == "https://gateway.example.com/v1/chat/completions"


def test_missing_asset_reference_is_404(client: TestClient, monkeypatch) -> None:
    headers, _ = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload("not-a-real-reference"),
        headers=headers,
    )
    assert response.status_code == 404, response.text
    assert response.json()["message"] == "剪辑素材不存在"
    assert seen == []


def test_classification_test_ignores_library_visibility(client: TestClient, monkeypatch) -> None:
    """不按资产库可读性拦截：仅持 llm_config:write 的账号也能做混剪素材分类测试（2026-12-17）。"""
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(client, admin, owner_id)

    _, viewer = make_user(client, admin, ["llm_config:write"])
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=viewer,
    )
    assert response.status_code == 200, response.text
    assert seen


def test_production_llm_config_is_not_modified(
    client: TestClient, monkeypatch
) -> None:
    """测试只调模型：生产配置（供应商、模型、能力、降级链）跑完一字不差。"""
    headers, owner_id = _admin(client)
    _env_provider(monkeypatch)
    _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(client, headers, owner_id)

    before = client.get(f"{API}/llm-config/providers", headers=headers)
    assert before.status_code == 200, before.text

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, modelId=GATEWAY_MODEL),
        headers=headers,
    )
    assert response.status_code == 200, response.text

    after = client.get(f"{API}/llm-config/providers", headers=headers)
    assert after.status_code == 200, after.text
    assert after.json()["data"] == before.json()["data"]


# --------------------------------------------------------------------------- #
# 付费调用留痕：模型、用量、耗时、是否成功；不记提示词与回复正文
# --------------------------------------------------------------------------- #


@pytest.fixture
def captured_audit() -> Iterator[list[audit.AuditEntry]]:
    """收集审计条目；用例结束后把写入端还原成 app 启动时注册的数据库实现。"""
    from db.audit_sink import write

    entries: list[audit.AuditEntry] = []

    async def sink(entry: audit.AuditEntry) -> None:
        entries.append(entry)

    audit.set_audit_sink(sink)
    yield entries
    audit.set_audit_sink(write)


def _classification_audits(entries: list[audit.AuditEntry]) -> list[audit.AuditEntry]:
    return [entry for entry in entries if entry.action == "mixcut.classification.test"]


def test_paid_call_is_audited_without_prompt_or_response(
    client: TestClient, monkeypatch, captured_audit: list[audit.AuditEntry]
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _install_completion(monkeypatch, text=_answer("", []), usage=(21, 9, 30))
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text

    entries = _classification_audits(captured_audit)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.target_type == "mixcut_asset"
    assert entry.target_id == reference_id
    assert entry.actor_id
    # 只记「花了多少」与「成没成」，不记提示词 / 回复正文 / 密钥。
    assert set(entry.detail) == {
        "model",
        "prompt_tokens",
        "completion_tokens",
        "elapsed_ms",
        "ok",
    }
    assert entry.detail["model"] == VIDEO_MODEL
    assert entry.detail["prompt_tokens"] == 21
    assert entry.detail["completion_tokens"] == 9
    assert entry.detail["elapsed_ms"] >= 0
    assert entry.detail["ok"] is True
    assert "自定义分类提示词" not in json.dumps(entry.detail, ensure_ascii=False)


def test_parse_failure_is_audited_as_not_ok(
    client: TestClient, monkeypatch, captured_audit: list[audit.AuditEntry]
) -> None:
    """解析失败也照实记：调用已计费，账要对得上，但 ok=false。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    raw = "我觉得这是前段，但我不太确定。"
    _install_completion(monkeypatch, text=raw)
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ok"] is False

    entries = _classification_audits(captured_audit)
    assert len(entries) == 1
    assert entries[0].detail["ok"] is False
    assert raw not in json.dumps(entries[0].detail, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# 预算与耗时：总预算从读盘前开始，elapsedMs 只算模型调用
# --------------------------------------------------------------------------- #


def test_budget_clock_starts_before_reading_the_video(
    client: TestClient, monkeypatch
) -> None:
    """总预算是「整次测试」的预算：读盘、查词表、拼提示词都算在里面。

    用假时钟把三个时刻固定下来：预算起点 1000、调用起点 1010、调用结束 1012。
    如果预算从调用前才开始（旧行为），deadline 会是 1070 而不是 1060。
    """
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("", []))
    reference_id, _ = _video_reference(client, headers, owner_id)

    stamps = [1000.0, 1010.0, 1012.0]
    monkeypatch.setattr(
        classification, "time", SimpleNamespace(monotonic=lambda: stamps.pop(0))
    )

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, budgetSec=60),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert seen[0].deadline == 1060.0
    # 读盘的 10 秒不算进「模型调用耗时」。
    assert response.json()["data"]["elapsedMs"] == 2000


# --------------------------------------------------------------------------- #
# 解析器：m3 reasoning / 多 JSON / 尾随文本
# --------------------------------------------------------------------------- #


def _parser_taxonomy() -> classification.ClassificationTaxonomy:
    categories = (("cat_front", "前段"), ("cat_mid", "中段"), ("cat_back", "后段"))
    return classification.ClassificationTaxonomy(
        categories=categories,
        tags_by_category={"cat_front": (("tag_vo", "E2E口播"),)},
        category_names=dict(categories),
        tag_names={"tag_vo": "E2E口播"},
        tag_category={"tag_vo": "cat_front"},
    )


def _fixed_answer(category_id: str = "cat_mid", confidence: float = 0.7) -> str:
    return json.dumps(
        {
            "categoryId": category_id,
            "tagIds": [],
            "confidence": confidence,
            "reason": "固定测试答案",
        },
        ensure_ascii=False,
    )


def test_parse_real_m3_reasoning_raw() -> None:
    raw = Path(__file__).with_name("fixtures").joinpath("mixcut_m3_reasoning_raw.txt").read_text(
        encoding="utf-8"
    )
    assert len(raw) == 3909
    parsed = classification.parse_classification_answer(raw, _parser_taxonomy())
    assert parsed.category_id == "cat_front"
    assert parsed.tag_ids == []
    assert parsed.confidence == 0.62
    assert parsed.reason.strip()


def test_parse_removes_reasoning_and_ignores_draft_object() -> None:
    raw = (
        "<think>\n草稿 {\"categoryId\":\"cat_front\",\"tagIds\":[],\"confidence\":0.1,"
        "\"reason\":\"draft\"}\n\n"
        + "</think>\n"
        + _fixed_answer("cat_mid")
    )
    parsed = classification.parse_classification_answer(raw, _parser_taxonomy())
    assert parsed.category_id == "cat_mid"


def test_parse_skips_invalid_object_and_takes_next_valid() -> None:
    raw = '{"foo": 1}\n' + _fixed_answer("cat_mid")
    parsed = classification.parse_classification_answer(raw, _parser_taxonomy())
    assert parsed.category_id == "cat_mid"


def test_parse_tolerates_trailing_text_after_json() -> None:
    parsed = classification.parse_classification_answer(
        _fixed_answer("cat_mid") + "\n以上是判断结果。",
        _parser_taxonomy(),
    )
    assert parsed.category_id == "cat_mid"


def test_parse_rejects_empty_and_prose_without_json() -> None:
    with pytest.raises(classification.ClassificationParseError):
        classification.parse_classification_answer("", _parser_taxonomy())
    with pytest.raises(classification.ClassificationParseError):
        classification.parse_classification_answer("我觉得是前段。", _parser_taxonomy())


def test_parse_rejects_unclosed_reasoning_even_with_draft_json() -> None:
    raw = "<think>\n" + _fixed_answer("cat_front")
    with pytest.raises(classification.ClassificationParseError):
        classification.parse_classification_answer(raw, _parser_taxonomy())


def test_parse_rejects_invented_category_and_cross_category_tag() -> None:
    with pytest.raises(classification.ClassificationParseError, match="不在现有类别"):
        classification.parse_classification_answer(
            _fixed_answer("cat_unknown"), _parser_taxonomy()
        )
    bad_tag = json.dumps(
        {
            "categoryId": "cat_mid",
            "tagIds": ["tag_vo"],
            "confidence": 0.7,
            "reason": "固定测试答案",
        },
        ensure_ascii=False,
    )
    with pytest.raises(classification.ClassificationParseError, match="不属于所选类别"):
        classification.parse_classification_answer(bad_tag, _parser_taxonomy())


def test_qwen_empty_category_raw_still_parses_but_is_not_usable() -> None:
    raw = json.dumps(
        {
            "categoryId": "",
            "tagIds": [],
            "confidence": 0.15,
            "reason": "画面仅为测试信号，无法判断前中后位置",
        },
        ensure_ascii=False,
    )
    parsed = classification.parse_classification_answer(raw, _parser_taxonomy())
    assert parsed.category_id == ""
    assert parsed.tag_ids == []
    assert parsed.confidence == 0.15


def test_user_prompt_forces_non_empty_category_and_category_semantics() -> None:
    prompt = classification._user_prompt(
        _parser_taxonomy(), asset_name="E2E-AI-5s.mp4", duration_sec=5.0
    )
    assert "categoryId 必须" in prompt
    assert "非空" in prompt
    assert "不得用空 categoryId" in prompt
    assert "前段用于开场" in prompt
    assert "中段用于主体" in prompt
    assert "后段用于收尾" in prompt
    assert "tagIds 只能从所选 categoryId 下的标签里选" in prompt
    assert "不要输出 思考" in prompt
    assert "categoryId=cat_front" in prompt
    assert "tagId=tag_vo" in prompt


def test_user_prompt_template_is_rendered_with_placeholders() -> None:
    prompt = classification._user_prompt(
        _parser_taxonomy(),
        asset_name="E2E-AI-5s.mp4",
        duration_sec=5.0,
        template="类别：{{ taxonomy }}\n文件={{asset_name}}；时长={{duration_sec}}秒",
    )
    assert prompt.startswith("类别：")
    assert "categoryId=cat_front" in prompt
    assert "文件=E2E-AI-5s.mp4；时长=5.0秒" in prompt


def test_blank_user_prompt_template_falls_back_to_default() -> None:
    taxonomy = _parser_taxonomy()
    default_prompt = classification._user_prompt(
        taxonomy, asset_name="a.mp4", duration_sec=5.0
    )
    blank_prompt = classification._user_prompt(
        taxonomy, asset_name="a.mp4", duration_sec=5.0, template="   "
    )
    assert blank_prompt == default_prompt
    assert "categoryId 必须" in default_prompt


def test_classification_test_sends_custom_user_prompt_template(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("cat_front", []))
    reference_id, _ = _video_reference(client, headers, owner_id, duration=12.0)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(
            reference_id,
            userPromptTemplate="自定义用户指令 {{asset_name}} / {{duration_sec}}",
        ),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ok"] is True
    _, user = seen[0].request.messages
    text_part = user.content[0]
    assert text_part.text.startswith("自定义用户指令 分类素材-")
    assert text_part.text.endswith("/ 12.0")


def test_unknown_user_prompt_placeholder_is_rejected_before_model_call(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    seen = _install_completion(monkeypatch, text=_answer("cat_front", []))
    reference_id, _ = _video_reference(client, headers, owner_id)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, userPromptTemplate="坏占位符 {{nope}}"),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "未知占位符" in response.json()["message"]
    assert seen == []


def test_classification_test_parses_m3_reasoning_raw_via_api(
    client: TestClient, monkeypatch
) -> None:
    """m3 的真实 reasoning raw 经过 test 服务端也应 ok=true，而不是 Extra data。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    raw = Path(__file__).with_name("fixtures").joinpath("mixcut_m3_reasoning_raw.txt").read_text(
        encoding="utf-8"
    )
    _install_completion(monkeypatch, text=raw, usage=(835, 943, 1778))
    reference_id, _ = _video_reference(client, headers, owner_id, duration=1.0)

    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, maxTokens=2048),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["ok"] is True, data
    assert data["result"]["categoryId"] == "cat_front"
    assert data["result"]["tagIds"] == []
    assert data["result"]["confidence"] == 0.62
    assert data["usage"] == {
        "promptTokens": 835,
        "completionTokens": 943,
        "totalTokens": 1778,
    }


@pytest.mark.parametrize("tag", ["think", "thinking", "thought"])
def test_parse_accepts_known_reasoning_tag_variants(tag: str) -> None:
    opening = f"<{tag}>"
    closing = f"</{tag}>"
    raw = (
        opening
        + '\n草稿 {"categoryId":"cat_front","tagIds":[],"confidence":0.1,'
        '"reason":"draft"}\n'
        + closing
        + "\n"
        + _fixed_answer("cat_mid")
    )
    parsed = classification.parse_classification_answer(raw, _parser_taxonomy())
    assert parsed.category_id == "cat_mid"


def test_classification_test_falls_back_to_backup_model(
    client: TestClient, monkeypatch
) -> None:
    headers, owner_id = _admin(client)
    backup_model = f"{PROVIDER}/vlm2"
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
            [
                {"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text", "video"]},
                {"id": backup_model, "upstream": "vlm2", "capabilities": ["text", "video"]},
            ]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )
    tag_id = _create_tag(client, headers)
    reference_id, _ = _video_reference(client, headers, owner_id, duration=12.0)
    calls: list[str] = []

    async def fake(
        request: Any, *, timeout_sec: float | None = None, deadline: float | None = None
    ) -> LlmResponse:
        calls.append(request.model)
        if request.model == VIDEO_MODEL:
            return LlmResponse(
                text="不是 JSON",
                model="vlm",
                finish_reason="stop",
                usage=LlmUsage(5, 5, 10),
                platform_model=VIDEO_MODEL,
            )
        return LlmResponse(
            text=_answer("cat_front", [tag_id]),
            model="vlm2",
            finish_reason="stop",
            usage=LlmUsage(6, 4, 10),
            platform_model=backup_model,
        )

    monkeypatch.setattr(classification, "llm_complete", fake)
    response = client.post(
        f"{API}/mixcut/classification/test",
        json=_payload(reference_id, fallbackModel=backup_model),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["ok"] is True
    assert data["model"] == backup_model
    assert data["result"]["categoryId"] == "cat_front"
    assert data["usage"] == {"promptTokens": 11, "completionTokens": 9, "totalTokens": 20}
    assert calls == [VIDEO_MODEL, backup_model]
