"""模板预估花费接口：形状、端口映射、端口缺失 / 读失败时的中性值、权限。

预估只是**聚合值**，所以接口不校验 key 是否存在 —— 一个从没用过、也没被结算
过的模板，答案就是「样本不足」，而不是 404。那也让模板库右侧栏可以在选中的
瞬间发请求，不用先查一次「这个模板存不存在」。
"""

from __future__ import annotations

from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user

from core.ports.billing import (
    ModelTemplateEstimate,
    TemplateEstimate,
    register_billing,
    reset_billing,
)

API = "/api/v1/template-specs"


class _Port:
    """只实现本用例需要的读方法；记下收到的参数，断言「传下去的口径」。"""

    def __init__(self, estimate: TemplateEstimate | None = None, *, boom: bool = False) -> None:
        self._estimate = estimate
        self._boom = boom
        self.calls: list[tuple[str, str | None, str | None]] = []
        self.model_estimate: tuple[ModelTemplateEstimate, ...] = ()
        self.model_calls: list[tuple[str, str | None, tuple[str, ...]]] = []

    async def record_sample(self, **_: Any) -> None:
        return None

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, Any]:
        return {}

    async def template_estimate(
        self,
        *,
        key: str,
        version: str | None,
        model: str | None = None,
        window_days: int = 30,
        min_samples: int = 3,
    ) -> TemplateEstimate:
        self.calls.append((key, version, model))
        assert window_days == 30
        assert min_samples == 3
        if self._boom:
            raise RuntimeError("billing read failed")
        assert self._estimate is not None
        return self._estimate

    async def template_model_estimates(
        self,
        *,
        key: str,
        version: str | None,
        models: Any,
        window_days: int = 30,
        min_samples: int = 3,
    ) -> tuple[ModelTemplateEstimate, ...]:
        self.model_calls.append((key, version, tuple(models)))
        assert window_days == 30
        assert min_samples == 3
        if self._boom:
            raise RuntimeError("billing read failed")
        return self.model_estimate

    async def usage_cost(self, query: Any) -> Any:
        raise AssertionError("模板预估不该走看板聚合")

    async def pending_settlements(self, **_: Any) -> tuple[Any, ...]:
        return ()

    async def recent_settled(self, **_: Any) -> tuple[Any, ...]:
        return ()


@pytest.fixture
def port() -> Any:
    reset_billing()
    impl = _Port(TemplateEstimate(1234, 5, "version", 0.4))
    register_billing(impl)
    yield impl
    reset_billing()


def _headers(client: TestClient, permissions: list[str] | None = None) -> dict[str, str]:
    admin = admin_headers(client)
    _, headers = make_user(
        client, admin, permissions if permissions is not None else ["template_pack:read"]
    )
    return headers


def test_estimated_cost_route_exists(client: TestClient, port: Any) -> None:
    response = client.get(f"{API}/6036/estimated-cost", params={"version": 2})
    assert response.status_code in (200, 404), response.text
    if response.status_code == 200:
        body = response.json()["data"]
        assert set(body) >= {"amountFen", "samples", "scope", "convertedShare", "windowDays"}


def test_estimated_cost_maps_port_values(client: TestClient, port: Any) -> None:
    headers = _headers(client)
    body = (
        client.get(f"{API}/6036/estimated-cost", headers=headers, params={"version": 2})
        .json()["data"]
    )
    assert body == {
        "amountFen": 1234,
        "samples": 5,
        "scope": "version",
        "convertedShare": pytest.approx(0.4),
        "windowDays": 30,
    }
    # 版本是字符串：事件表里存的就是冻结时的版本号。
    assert port.calls == [("6036", "2", None)]


def test_estimated_cost_without_version_passes_none(client: TestClient, port: Any) -> None:
    """不给版本就不按版本筛：口径（version / key 回退）由端口决定，路由不改写。"""
    headers = _headers(client)
    body = client.get(f"{API}/6036/estimated-cost", headers=headers).json()["data"]
    assert port.calls == [("6036", None, None)]
    assert body["scope"] == "version"


def test_estimated_cost_passes_selected_model(client: TestClient, port: Any) -> None:
    """预估必须带当前选中的模型：同模板不同模型单价不同，不能混算。"""
    headers = _headers(client)
    body = (
        client.get(
            f"{API}/6036/estimated-cost",
            headers=headers,
            params={"version": 2, "model": "grsai-nano-banana-fast"},
        )
        .json()["data"]
    )
    assert port.calls == [("6036", "2", "grsai-nano-banana-fast")]
    assert body["scope"] == "version"


def test_estimated_cost_blank_model_is_treated_as_absent(client: TestClient, port: Any) -> None:
    headers = _headers(client)
    client.get(f"{API}/6036/estimated-cost", headers=headers, params={"model": "  "})
    assert port.calls == [("6036", None, None)]


def test_estimated_cost_requires_template_read(client: TestClient) -> None:
    admin = admin_headers(client)
    _, headers = make_user(client, admin, ["catalog:read"])
    response = client.get(f"{API}/6036/estimated-cost", headers=headers)
    assert response.status_code == 403, response.text


def test_estimated_cost_without_port_is_insufficient(client: TestClient) -> None:
    """没接计费端口：空预估，不报错 —— 页面显示「样本不足」。"""
    reset_billing()
    headers = _headers(client)
    body = client.get(f"{API}/6036/estimated-cost", headers=headers).json()["data"]
    assert body["amountFen"] is None
    assert body["samples"] == 0
    assert body["scope"] == "insufficient"
    assert body["convertedShare"] == 0
    assert body["windowDays"] == 30


def test_estimated_cost_models_maps_port_values(client: TestClient, port: Any) -> None:
    port.model_estimate = (
        ModelTemplateEstimate("model-a", 1234, 3, "model", 0.0),
        ModelTemplateEstimate("model-b", None, 2, "insufficient", 0.0),
    )
    headers = _headers(client)

    body = (
        client.get(
            f"{API}/6036/estimated-cost/models",
            headers=headers,
            params={"version": 2, "models": "model-a,model-b"},
        )
        .json()["data"]
    )

    assert port.model_calls == [("6036", "2", ("model-a", "model-b"))]
    assert body == {
        "models": [
            {
                "model": "model-a",
                "amountFen": 1234,
                "samples": 3,
                "scope": "model",
                "convertedShare": 0.0,
            },
            {
                "model": "model-b",
                "amountFen": None,
                "samples": 2,
                "scope": "insufficient",
                "convertedShare": 0.0,
            },
        ],
        "windowDays": 30,
    }


def test_estimated_cost_models_empty_list_skips_port(client: TestClient, port: Any) -> None:
    headers = _headers(client)
    body = client.get(f"{API}/6036/estimated-cost/models", headers=headers).json()["data"]
    assert body["models"] == []
    assert port.model_calls == []


def test_estimated_cost_models_requires_template_read(client: TestClient) -> None:
    admin = admin_headers(client)
    _, headers = make_user(client, admin, ["catalog:read"])
    response = client.get(
        f"{API}/6036/estimated-cost/models",
        headers=headers,
        params={"models": "model-a"},
    )
    assert response.status_code == 403, response.text


def test_estimated_cost_models_without_port_is_empty(client: TestClient) -> None:
    reset_billing()
    headers = _headers(client)
    body = (
        client.get(
            f"{API}/6036/estimated-cost/models",
            headers=headers,
            params={"models": "model-a"},
        ).json()["data"]
    )
    assert body == {"models": [], "windowDays": 30}


def test_estimated_cost_models_degrades_when_port_read_fails(client: TestClient) -> None:
    reset_billing()
    register_billing(_Port(boom=True))
    try:
        headers = _headers(client)
        response = client.get(
            f"{API}/6036/estimated-cost/models",
            headers=headers,
            params={"models": "model-a"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["models"] == []
    finally:
        reset_billing()


def test_estimated_cost_models_rejects_too_many_models(client: TestClient, port: Any) -> None:
    headers = _headers(client)
    too_many = ",".join(f"m{i}" for i in range(11))
    response = client.get(
        f"{API}/6036/estimated-cost/models",
        headers=headers,
        params={"models": too_many},
    )
    assert response.status_code == 400, response.text
    assert port.model_calls == []


def test_estimated_cost_degrades_when_port_read_fails(client: TestClient) -> None:
    """计费读失败是次要数据源不可用：降级成空预估，不能把模板库 500。"""
    reset_billing()
    register_billing(_Port(boom=True))
    try:
        headers = _headers(client)
        response = client.get(f"{API}/6036/estimated-cost", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()["data"]
        assert body["amountFen"] is None
        assert body["scope"] == "insufficient"
    finally:
        reset_billing()