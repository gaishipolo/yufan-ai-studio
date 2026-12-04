"""素材分类测试接口：只读、视频限制、模型能力与解析失败。

这些用例不打通真实模型：`modules.mixcut.classification.llm_complete` 被替换成
记录请求的假函数，`get_resolver` 返回一份假的 LLM 供应商快照。断言的是
HTTP 外部行为 + 真正发给 LLM 的请求形状（原始字节、提示词、参数、预算）。
"""

from __future__ import annotations

import json
import time
import uuid
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from library_support import (
    insert_asset,
    make_user,
    put_blob,
)

from infra.llm import LlmResponse, LlmUsage
from modules.mixcut import classification
from modules.mixcut.schema import MixcutClassifyTestIn

API = "/api/v1"
PROVIDER = "clsfy"
VIDEO_MODEL = f"{PROVIDER}/vlm"
TEXT_MODEL = f"{PROVIDER}/text"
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
        classification,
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