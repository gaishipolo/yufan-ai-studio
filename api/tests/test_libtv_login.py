"""LibTV 自动登录与飞书通知的单元测试（不连真实飞书/浏览器）。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from modules.model_driver import runtime_config
from modules.model_driver.libtv import feishu
from modules.model_driver.libtv import login as libtv_login


def test_login_config_validators() -> None:
    assert runtime_config._validate_login_mode(" QR ") == "qr"
    assert runtime_config._validate_login_mode("sms") == "sms"
    with pytest.raises(ValueError):
        runtime_config._validate_login_mode("wechat")
    assert runtime_config._validate_phone("13800138000") == "13800138000"
    assert runtime_config._validate_phone("") == ""
    with pytest.raises(ValueError):
        runtime_config._validate_phone("12345")
    assert runtime_config._validate_receive_id_type("") == "open_id"
    assert runtime_config._validate_receive_id_type("CHAT_ID") == "chat_id"
    with pytest.raises(ValueError):
        runtime_config._validate_receive_id_type("user_id")


def test_login_fields_are_in_runtime_config_manifest() -> None:
    keys = {field.key for field in runtime_config.FIELDS}
    for key in (
        "BROWSER_9411_AUTO_LOGIN",
        "BROWSER_9411_LOGIN_MODE",
        "BROWSER_9411_PHONE",
        "BROWSER_9412_AUTO_LOGIN",
        "BROWSER_9412_LOGIN_MODE",
        "BROWSER_9412_PHONE",
        "FEISHU_APP_ID",
        "FEISHU_APP_SECRET",
        "FEISHU_RECEIVE_ID",
        "FEISHU_RECEIVE_ID_TYPE",
    ):
        assert key in keys


def test_login_mode_is_exclusive_select_and_auto_login_defaults_off() -> None:
    fields = {field.key: field for field in runtime_config.FIELDS}
    mode = fields["BROWSER_9411_LOGIN_MODE"]
    assert mode.input_type == "select"
    assert [value for value, _ in mode.choices] == ["qr", "sms"]
    auto = fields["BROWSER_9411_AUTO_LOGIN"]
    assert auto.input_type == "boolean"
    assert auto.default == "false"
    assert runtime_config.validate_value("BROWSER_9411_LOGIN_MODE", " Sms ") == "sms"


def test_sms_mode_requires_phone_on_save(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BROWSER_9411_PHONE", raising=False)
    monkeypatch.delenv("BROWSER_9411_LOGIN_MODE", raising=False)
    with pytest.raises(ValueError, match="必须填写手机号"):
        asyncio.run(
            runtime_config.apply_updates(
                None,  # type: ignore[arg-type] - 校验在写库前就拒绝，不会碰 session
                {"BROWSER_9411_LOGIN_MODE": "sms"},
                "tester",
            )
        )


def test_auto_login_disabled_by_default_skips_detection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = 0

    async def fake_token(url: str) -> str:
        nonlocal called
        called += 1
        return "token"

    monkeypatch.delenv("BROWSER_9496_AUTO_LOGIN", raising=False)
    monkeypatch.setattr(libtv_login, "read_login_token", fake_token)
    assert asyncio.run(libtv_login.ensure_login("http://127.0.0.1:9496")) is False
    assert called == 0


def test_cookie_token_accepts_liblib_and_libtv_domains_and_unexpired() -> None:
    cookies = [
        {"name": "usertoken", "value": "wrong-domain", "domain": "example.com", "expires": 0},
        {"name": "usertoken", "value": "expired", "domain": ".liblib.tv", "expires": 1},
        {"name": "usertoken", "value": "legacy", "domain": ".liblib.tv", "expires": 0},
    ]
    assert libtv_login._cookie_token(cookies) == "legacy"
    assert libtv_login._cookie_token(cookies[:2]) is None
    # 站点已迁到 libtv.com：登录 cookie 挂在 www.libtv.com，旧白名单会误判未登录。
    assert (
        libtv_login._cookie_token(
            [{"name": "usertoken", "value": "new", "domain": "www.libtv.com", "expires": 0}]
        )
        == "new"
    )


def test_submit_code_rejects_bad_format_and_unknown_token() -> None:
    ok, msg = asyncio.run(libtv_login.submit_code("nope", "12ab"))
    assert ok is False and "4-8" in msg
    ok, msg = asyncio.run(libtv_login.submit_code("nope", "123456"))
    assert ok is False and "失效" in msg


def test_submit_code_accepts_pending_token() -> None:
    pending = libtv_login._PendingSms(account="9411", expires=1e18)
    libtv_login._pending_sms["tok"] = pending
    try:
        ok, _ = asyncio.run(libtv_login.submit_code("tok", " 654321 "))
        assert ok is True
        assert pending.code == "654321"
        assert pending.event.is_set()
        assert libtv_login.pending_account("tok") == "9411"
    finally:
        libtv_login._pending_sms.pop("tok", None)


def test_login_flow_sms_without_phone_reports_error(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    async def fake_send(text: str) -> None:
        sent.append(text)

    monkeypatch.setenv("BROWSER_9499_LOGIN_MODE", "SMS")
    monkeypatch.delenv("BROWSER_9499_PHONE", raising=False)
    monkeypatch.setattr(feishu, "send_text", fake_send)
    asyncio.run(libtv_login._login_flow("http://127.0.0.1:9499"))
    assert sent and "未配置 BROWSER_9499_PHONE" in sent[0]


def test_ensure_login_returns_true_when_token_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_token(url: str) -> str:
        return "token"

    monkeypatch.setenv("BROWSER_9498_AUTO_LOGIN", "true")
    monkeypatch.setattr(libtv_login, "read_login_token", fake_token)
    monkeypatch.setattr(libtv_login, "_canvas_now", lambda url: "project-id")
    assert asyncio.run(libtv_login.ensure_login("http://127.0.0.1:9498")) is True


def test_open_canvas_does_nothing_when_canvas_already_open(monkeypatch: pytest.MonkeyPatch) -> None:
    evals: list[str] = []

    class FakePage:
        async def eval(self, expression: str):  # type: ignore[no-untyped-def]
            evals.append(expression)
            return "clicked"

    monkeypatch.setattr(libtv_login, "_canvas_now", lambda url: "project-id")
    assert asyncio.run(libtv_login._open_canvas(FakePage(), "http://127.0.0.1:9499")) is True
    assert evals == []


def test_open_canvas_clicks_new_canvas_and_waits_for_canvas_tab(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clicked = False

    def fake_canvas(url: str) -> str:
        return "project-id" if clicked else ""

    evals: list[str] = []
    calls: list[tuple[str, dict[str, object] | None]] = []

    class FakePage:
        async def eval(self, expression: str):  # type: ignore[no-untyped-def]
            evals.append(expression)
            if "location.href" in expression or "readyState" in expression:
                return True
            return '{"x": 10, "y": 20}'

        async def call(self, method: str, params: dict[str, object] | None = None):  # type: ignore[no-untyped-def]
            nonlocal clicked
            calls.append((method, params))
            if params and params.get("type") == "mouseReleased":
                clicked = True
            return {}

    monkeypatch.setattr(libtv_login, "_canvas_now", fake_canvas)
    assert asyncio.run(libtv_login._open_canvas(FakePage(), "http://127.0.0.1:9499")) is True
    assert any("location.href" in e for e in evals)
    assert any("新建画布创作" in e for e in evals)
    # 必须是 CDP 真实鼠标按下/抬起，不是 element.click()
    assert [c[0] for c in calls] == ["Input.dispatchMouseEvent", "Input.dispatchMouseEvent"]


def test_ensure_login_opens_canvas_when_logged_in_without_canvas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []

    async def fake_token(url: str) -> str:
        return "token"

    async def fake_ensure_canvas(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setenv("BROWSER_9498_AUTO_LOGIN", "true")
    monkeypatch.setattr(libtv_login, "read_login_token", fake_token)
    monkeypatch.setattr(libtv_login, "_canvas_now", lambda url: "")
    monkeypatch.setattr(libtv_login, "ensure_canvas", fake_ensure_canvas)
    assert asyncio.run(libtv_login.ensure_login("http://127.0.0.1:9498")) is True
    assert opened == ["http://127.0.0.1:9498"]


def test_ensure_login_starts_flow_and_dedupes(monkeypatch: pytest.MonkeyPatch) -> None:
    started = 0

    async def fake_token(url: str) -> None:
        return None

    async def fake_flow(url: str) -> None:
        nonlocal started
        started += 1
        await asyncio.sleep(0.05)

    monkeypatch.setenv("BROWSER_9497_AUTO_LOGIN", "true")
    monkeypatch.setattr(libtv_login, "read_login_token", fake_token)
    monkeypatch.setattr(libtv_login, "_login_flow", fake_flow)

    async def run() -> None:
        assert await libtv_login.ensure_login("http://127.0.0.1:9497") is False
        assert await libtv_login.ensure_login("http://127.0.0.1:9497") is False
        await asyncio.sleep(0.1)

    asyncio.run(run())
    assert started == 1


class _FakeResponse:
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def json(self) -> dict[str, Any]:
        return self._data


def test_feishu_requires_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FEISHU_APP_ID", raising=False)
    monkeypatch.delenv("FEISHU_APP_SECRET", raising=False)
    monkeypatch.delenv("FEISHU_RECEIVE_ID", raising=False)
    with pytest.raises(RuntimeError, match="飞书未配置"):
        asyncio.run(feishu.send_text("hi"))


def test_feishu_send_text_and_image(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FEISHU_APP_ID", "cli_test")
    monkeypatch.setenv("FEISHU_APP_SECRET", "secret")
    monkeypatch.setenv("FEISHU_RECEIVE_ID", "ou_1")
    monkeypatch.setenv("FEISHU_RECEIVE_ID_TYPE", "open_id")
    feishu._TOKEN_CACHE.clear()
    calls: list[tuple[str, dict[str, Any]]] = []

    class _FakeClient:
        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *exc: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            calls.append((url, kwargs))
            if url.endswith("tenant_access_token/internal"):
                return _FakeResponse({"code": 0, "tenant_access_token": "tok", "expire": 7200})
            if url.endswith("im/v1/images"):
                return _FakeResponse({"code": 0, "data": {"image_key": "img_1"}})
            return _FakeResponse({"code": 0, "data": {}})

    monkeypatch.setattr(feishu.httpx, "AsyncClient", _FakeClient)
    asyncio.run(feishu.send_text("hello"))
    asyncio.run(feishu.send_image(b"png", caption="cap"))
    urls = [u.rsplit("/open-apis", 1)[1] for u, _ in calls]
    assert urls == [
        "/auth/v3/tenant_access_token/internal",
        "/im/v1/messages",
        "/im/v1/images",
        "/im/v1/messages",
        "/im/v1/messages",
    ]
    first_msg = calls[1][1]["json"]
    assert first_msg["msg_type"] == "text"
    assert "hello" in first_msg["content"]
    sent_params = calls[1][1]["params"]
    assert sent_params == {"receive_id_type": "open_id"}
    image_msg = calls[3][1]["json"]
    assert image_msg["msg_type"] == "image"
    assert "img_1" in image_msg["content"]
