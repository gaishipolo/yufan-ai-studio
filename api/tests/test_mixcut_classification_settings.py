"""素材分类生产配置：读取默认值、显式保存、校验、CAS 与权限。

这里不调用真实模型：保存只解析模型能力（假快照）并写 `app_meta`。测试页的
临时运行是否写生产配置由 `test_mixcut_classification.py` 的端到端用例守住。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import make_user
from sqlalchemy import delete

from db.app_meta import AppMeta
from db.session import get_session_factory
from modules.mixcut import classification_config, classification_settings
from modules.mixcut.classification_settings import CLASSIFICATION_SETTINGS_KEY

API = "/api/v1"
PROVIDER = "clsconf"
VIDEO_MODEL = f"{PROVIDER}/vlm"
TEXT_MODEL = f"{PROVIDER}/text"


async def _clear_settings() -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(AppMeta).where(AppMeta.key == CLASSIFICATION_SETTINGS_KEY)
        )
        await session.commit()


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    """生产配置是全局键：每个用例前后都清掉，避免「前一个用例保存过」污染默认值。"""
    asyncio.run(_clear_settings())
    yield
    asyncio.run(_clear_settings())


def _admin(client: TestClient) -> dict[str, str]:
    response = client.post(
        f"{API}/identity/login",
        json={"username": "admin", "password": "admin@12345"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def _install_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
            [
                {
                    "id": VIDEO_MODEL,
                    "upstream": "vlm",
                    "capabilities": ["text", "video"],
                },
                {"id": TEXT_MODEL, "upstream": "text-small", "capabilities": ["text"]},
            ]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )


def _payload(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": VIDEO_MODEL,
        "systemPrompt": "生产分类提示词",
        "temperature": 0.4,
        "maxTokens": 512,
        "timeoutSec": 60,
        "budgetSec": 90,
        "extraParams": {"top_p": 0.9},
    }
    body.update(overrides)
    return body


def _get_settings(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.get(f"{API}/mixcut/classification/settings", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_read_returns_code_defaults_before_any_save(client: TestClient) -> None:
    headers = _admin(client)
    data = _get_settings(client, headers)

    assert data["customized"] is False
    assert data["model"] == ""
    assert data["systemPrompt"] == classification_config.DEFAULT_SYSTEM_PROMPT
    assert data["temperature"] == classification_config.DEFAULT_TEMPERATURE
    assert data["maxTokens"] == classification_config.DEFAULT_MAX_TOKENS
    assert data["timeoutSec"] == classification_config.DEFAULT_TIMEOUT_SEC
    assert data["budgetSec"] == classification_config.DEFAULT_BUDGET_SEC
    assert data["extraParams"] == {}
    assert (
        data["userPromptTemplate"]
        == classification_config.DEFAULT_USER_PROMPT_TEMPLATE
    )


def test_save_persists_custom_user_prompt_template(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)
    template = "自定义用户指令：{{taxonomy}} / {{asset_name}} / {{duration_sec}}"

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(userPromptTemplate=template),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert saved["userPromptTemplate"] == template
    assert _get_settings(client, headers)["userPromptTemplate"] == template


def test_blank_user_prompt_template_falls_back_to_default(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(userPromptTemplate="   "),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["data"]["userPromptTemplate"]
        == classification_config.DEFAULT_USER_PROMPT_TEMPLATE
    )


def test_unknown_user_prompt_placeholder_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(userPromptTemplate="坏占位符 {{nope}}"),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "未知占位符" in response.json()["message"]
    assert _get_settings(client, headers)["customized"] is False


def test_save_persists_production_settings_and_marks_customized(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert saved["customized"] is True
    assert saved["model"] == VIDEO_MODEL
    assert saved["systemPrompt"] == "生产分类提示词"
    assert saved["temperature"] == 0.4
    assert saved["maxTokens"] == 512
    assert saved["timeoutSec"] == 60
    assert saved["budgetSec"] == 90
    assert saved["extraParams"] == {"top_p": 0.9}

    assert _get_settings(client, headers) == saved


def test_non_video_model_is_rejected_and_config_stays_default(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(model=TEXT_MODEL),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "未标记「视频」能力" in response.json()["message"]
    assert _get_settings(client, headers)["customized"] is False


def test_blank_prompt_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(systemPrompt="   "),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "不能为空" in response.json()["message"]
    assert _get_settings(client, headers)["customized"] is False


def test_total_budget_must_not_be_less_than_timeout(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(timeoutSec=120, budgetSec=60),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "总预算不能小于单次超时" in response.json()["message"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"timeoutSec": 0},
        {"budgetSec": -1},
        {"extraParams": ["top_p"]},
        {"temperature": 2.5},
        {"maxTokens": 0},
    ],
)
def test_schema_bounds_are_enforced(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any]
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(**overrides),
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert _get_settings(client, headers)["customized"] is False


def test_extra_params_cannot_override_structural_fields(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    _install_provider(monkeypatch)

    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(extraParams={"temperature": 0.9}),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "额外参数不能包含" in response.json()["message"]


def test_concurrent_save_reports_409(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CAS 落败必须 409：不能出现「回执是自己的、库里是别人的」。"""
    headers = _admin(client)
    _install_provider(monkeypatch)

    async def stale_write(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(classification_settings, "set_json", stale_write)
    response = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(),
        headers=headers,
    )
    assert response.status_code == 409, response.text
    assert _get_settings(client, headers)["customized"] is False


def test_permissions_follow_llm_config_read_and_write(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = _admin(client)
    _install_provider(monkeypatch)

    _, reader = make_user(client, admin, ["llm_config:read"])
    assert _get_settings(client, reader)["customized"] is False
    denied_write = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(),
        headers=reader,
    )
    assert denied_write.status_code == 403, denied_write.text
    assert "llm_config:write" in denied_write.json()["message"]

    _, writer = make_user(client, admin, ["llm_config:write"])
    allowed_write = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(),
        headers=writer,
    )
    assert allowed_write.status_code == 200, allowed_write.text
    denied_read = client.get(f"{API}/mixcut/classification/settings", headers=writer)
    assert denied_read.status_code == 403, denied_read.text
    assert "llm_config:read" in denied_read.json()["message"]


def test_model_only_read_uses_classify_permission_and_hides_prompt(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """发起确认只需要模型 id：classify 用户可见，且不下发提示词与采样参数。"""
    admin = _admin(client)
    _install_provider(monkeypatch)

    # 只有 classify、没有 llm_config:read 的人也能读到生产模型。
    _, classifier = make_user(client, admin, ["mixcut:asset:classify"])
    before = client.get(f"{API}/mixcut/classification/model", headers=classifier)
    assert before.status_code == 200, before.text
    assert before.json()["data"] == {"model": ""}

    saved = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(),
        headers=admin,
    )
    assert saved.status_code == 200, saved.text

    after = client.get(f"{API}/mixcut/classification/model", headers=classifier)
    assert after.status_code == 200, after.text
    data = after.json()["data"]
    assert data == {"model": VIDEO_MODEL}
    # 轻量只读：提示词 / 参数 / 预算一个都不下发，那些仍归配置读权限。
    assert set(data) == {"model"}

    # 反向也守住：只有 llm_config:read 不是发起确认的口径，走配置接口而不是这里。
    _, config_reader = make_user(client, admin, ["llm_config:read"])
    denied = client.get(f"{API}/mixcut/classification/model", headers=config_reader)
    assert denied.status_code == 403, denied.text
    assert "mixcut:asset:classify" in denied.json()["message"]


def test_fallback_model_saved_validated_and_cleared(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _admin(client)
    backup = f"{PROVIDER}/vlm2"
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
            [
                {"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text", "video"]},
                {"id": backup, "upstream": "vlm2", "capabilities": ["text", "video"]},
                {"id": TEXT_MODEL, "upstream": "text-small", "capabilities": ["text"]},
            ]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )
    saved = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(fallbackModel=backup),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["fallbackModel"] == backup
    assert _get_settings(client, headers)["fallbackModel"] == backup

    same = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(fallbackModel=VIDEO_MODEL),
        headers=headers,
    )
    assert same.status_code == 400, same.text
    assert "相同" in same.json()["message"]

    not_video = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(fallbackModel=TEXT_MODEL),
        headers=headers,
    )
    assert not_video.status_code == 400, not_video.text
    assert "视频" in not_video.json()["message"]

    cleared = client.put(
        f"{API}/mixcut/classification/settings",
        json=_payload(fallbackModel=""),
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["fallbackModel"] == ""
