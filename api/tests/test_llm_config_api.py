"""LLM 配置页 REST：写库、来源字段与错误码映射（400/409/503）。

store 的单元用例钉实现；这里钉的是**协议面**：写进去的键要从数据库读出来，
校验失败是 400、CAS 冲突是 409、快照不可用是 503 —— 这三条只要有一条退化成
500，页面就只能看到「服务端错误」。
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver, reset_resolver
from infra.runtime_settings.store import RuntimeConflict

_SAVE = {
    "name": "primary",
    "baseUrl": "https://llm.example/v1",
    "apiKey": "sk-123456",
    "models": [{"id": "primary/a", "upstream": "a"}],
}


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    for key in list(os.environ):
        if key.startswith("LLM_"):
            monkeypatch.delenv(key, raising=False)
    await _wipe()
    reset_resolver()
    yield
    await _wipe()
    reset_resolver()


def test_put_then_get_reads_database(client: TestClient, api: str) -> None:
    response = client.put(f"{api}/llm-config/providers", json=_SAVE)
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert saved["source"] == "database"
    assert saved["apiKeyMasked"] == "sk***56"

    response = client.get(f"{api}/llm-config/providers")
    assert response.status_code == 200, response.text
    (provider,) = response.json()["data"]["providers"]
    assert provider["name"] == "primary"
    assert provider["source"] == "database"
    # 不带 capabilities 提交的模型按文本处理：历史页面/旧请求不必改
    assert provider["models"] == [
        {
            "id": "primary/a",
            "upstream": "a",
            "capabilities": ["text"],
            "inputPricePerMtok": None,
            "outputPricePerMtok": None,
            "thinking": True,
        }
    ]
    # 明文不进任何出参
    assert "sk-123456" not in response.text

    deleted = client.delete(f"{api}/llm-config/providers/primary")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["providers"] == []


def test_模型能力可保存并读回(client: TestClient, api: str) -> None:
    """能力逐模型标注：视频模型要能被分类测试页筛出来。"""
    response = client.put(
        f"{api}/llm-config/providers",
        json={
            **_SAVE,
            "models": [
                {"id": "primary/text", "upstream": "t"},
                {
                    "id": "primary/video",
                    "upstream": "v",
                    "capabilities": ["video", "text"],
                },
            ],
        },
    )
    assert response.status_code == 200, response.text
    # 规范顺序输出（text → image → video），不受提交顺序影响
    assert response.json()["data"]["models"] == [
        {
            "id": "primary/text",
            "upstream": "t",
            "capabilities": ["text"],
            "inputPricePerMtok": None,
            "outputPricePerMtok": None,
            "thinking": True,
        },
        {
            "id": "primary/video",
            "upstream": "v",
            "capabilities": ["text", "video"],
            "inputPricePerMtok": None,
            "outputPricePerMtok": None,
            "thinking": True,
        },
    ]

    response = client.get(f"{api}/llm-config/providers")
    (provider,) = response.json()["data"]["providers"]
    assert {model["id"]: model["capabilities"] for model in provider["models"]} == {
        "primary/text": ["text"],
        "primary/video": ["text", "video"],
    }


def test_思考开关可保存并读回(client: TestClient, api: str) -> None:
    response = client.put(
        f"{api}/llm-config/providers",
        json={
            **_SAVE,
            "models": [
                {"id": "primary/fast", "upstream": "qwen3.7-flash", "thinking": False},
                {"id": "primary/pro", "upstream": "qwen3.8-pro"},
            ],
        },
    )
    assert response.status_code == 200, response.text
    models = {m["id"]: m for m in response.json()["data"]["models"]}
    assert models["primary/fast"]["thinking"] is False
    assert models["primary/pro"]["thinking"] is True
    (provider,) = client.get(f"{api}/llm-config/providers").json()["data"]["providers"]
    by_id = {m["id"]: m for m in provider["models"]}
    assert by_id["primary/fast"]["thinking"] is False
    assert by_id["primary/pro"]["thinking"] is True


def test_未知或空模型能力是400(client: TestClient, api: str) -> None:
    """能力写错不能静默当成文本：保存当场拒绝，并说清可选值。"""
    bad = client.put(
        f"{api}/llm-config/providers",
        json={
            **_SAVE,
            "models": [
                {"id": "primary/a", "upstream": "a", "capabilities": ["audio"]}
            ],
        },
    )
    assert bad.status_code == 400, bad.text
    assert "可选" in bad.json()["message"]

    empty = client.put(
        f"{api}/llm-config/providers",
        json={
            **_SAVE,
            "models": [{"id": "primary/a", "upstream": "a", "capabilities": []}],
        },
    )
    assert empty.status_code == 400, empty.text
    assert "不能为空" in empty.json()["message"]


def test_put_maps_validation_error_to_400(client: TestClient, api: str) -> None:
    response = client.put(
        f"{api}/llm-config/providers", json={**_SAVE, "baseUrl": "notaurl"}
    )

    assert response.status_code == 400, response.text
    assert "网关地址" in response.json()["message"]


def test_put_maps_write_conflict_to_409(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import modules.llm_config.store as store_module

    async def conflict(*args: object, **kwargs: object) -> tuple[str, ...]:
        raise RuntimeConflict("配置写入冲突，请稍后重试")

    monkeypatch.setattr(store_module.runtime_store, "write", conflict)

    response = client.put(f"{api}/llm-config/providers", json=_SAVE)

    assert response.status_code == 409, response.text
    assert response.json()["code"] // 100 == 409


def test_get_maps_unavailable_config_to_503(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unavailable(_self: object, *, force: bool = False) -> None:
        raise ConfigUnavailable("运行时配置暂不可用")

    monkeypatch.setattr(type(get_resolver()), "refresh", unavailable)

    response = client.get(f"{api}/llm-config/providers")

    assert response.status_code == 503, response.text
    assert response.json()["code"] // 100 == 503


def test_put_maps_unavailable_config_to_503(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unavailable(_self: object, *, force: bool = False) -> None:
        raise ConfigUnavailable("运行时配置暂不可用")

    monkeypatch.setattr(type(get_resolver()), "refresh", unavailable)

    response = client.put(f"{api}/llm-config/providers", json=_SAVE)

    assert response.status_code == 503, response.text
    assert response.json()["code"] // 100 == 503


def test_模型单价可保存并读回(client: TestClient, api: str) -> None:
    response = client.put(
        f"{api}/llm-config/providers",
        json={
            **_SAVE,
            "models": [
                {
                    "id": "primary/priced",
                    "upstream": "p",
                    "capabilities": ["text", "image"],
                    "inputPricePerMtok": 1.5,
                    "outputPricePerMtok": 4.5,
                },
                {"id": "primary/plain", "upstream": "q"},
            ],
        },
    )
    assert response.status_code == 200, response.text
    models = {m["id"]: m for m in response.json()["data"]["models"]}
    assert models["primary/priced"]["inputPricePerMtok"] == 1.5
    assert models["primary/priced"]["outputPricePerMtok"] == 4.5
    assert models["primary/plain"]["inputPricePerMtok"] is None
    assert models["primary/plain"]["outputPricePerMtok"] is None

    bad = client.put(
        f"{api}/llm-config/providers",
        json={
            **_SAVE,
            "models": [
                {"id": "primary/a", "upstream": "a", "inputPricePerMtok": -1}
            ],
        },
    )
    assert bad.status_code in (400, 422), bad.text
