"""覆盖率补充：有米云采集/CDP 自动登录（youmi.py）。"""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from core.exceptions import BadRequest
from modules.teardown import youmi as youmi_module


class FakeWS:
    def __init__(self, replies: list[Any] | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.replies = list(replies or [])
        self.last: dict[str, Any] = {}

    async def send(self, data: str) -> None:
        msg = json.loads(data)
        self.sent.append(msg)
        self.last = msg

    async def recv(self) -> str:
        if not self.replies:
            return json.dumps({"id": self.last.get("id")})
        item = self.replies.pop(0)
        if callable(item):
            return json.dumps(item(self.last))
        if isinstance(item, str):
            return item
        if "id" not in item:
            item = {**item, "id": self.last.get("id")}
        return json.dumps(item)


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def time(self) -> float:
        self.t += 1.0
        return self.t


@pytest.fixture
def fast_asyncio(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    clock = FakeClock()

    async def fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(youmi_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(youmi_module.asyncio, "get_event_loop", lambda: clock)
    return clock


class FakeResp:
    def __init__(self, data: Any = None, status: int = 200, content: bytes = b"") -> None:
        self._data = data
        self.status_code = status
        self.content = content

    def json(self) -> Any:
        return self._data


class FakeHttpClient:
    def __init__(self, data: Any = None, exc: Exception | None = None) -> None:
        self._data = data if data is not None else []
        self._exc = exc
        self.calls: list[Any] = []

    async def __aenter__(self) -> FakeHttpClient:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    async def get(self, url: str, headers: Any = None) -> FakeResp:
        self.calls.append((url, headers))
        if self._exc is not None:
            raise self._exc
        return FakeResp(self._data)

    async def put(self, url: str) -> FakeResp:
        self.calls.append(("PUT", url))
        if self._exc is not None:
            raise self._exc
        return FakeResp(self._data)


def test_youmi_setting_cdp_url_and_small_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module

    class Resolver:
        def effective(self, key: str, default: str = "") -> tuple[str, str]:
            if key == "YOUMI_X":
                return "  val  ", "src"
            return default, "default"

    monkeypatch.setattr(a, "get_resolver", lambda: Resolver())
    assert a._setting("YOUMI_X") == "val"
    assert a._setting("YOUMI_Y", "d") == "d"

    def boom() -> Any:
        raise RuntimeError("no resolver")

    monkeypatch.setattr(a, "get_resolver", boom)
    assert a._setting("YOUMI_X", "fallback") == "fallback"

    monkeypatch.delenv("YOUMI_CDP_URL", raising=False)
    monkeypatch.setattr(a, "_setting", lambda key, default="": "http://127.0.0.1:9999/")
    assert a.cdp_url() == "http://127.0.0.1:9999"
    monkeypatch.setattr(a, "_setting", lambda key, default="": "")
    assert a.cdp_url() == a.DEFAULT_CDP_URL
    monkeypatch.setenv("YOUMI_CDP_URL", " http://127.0.0.1:8888/ ")
    assert a.cdp_url() == "http://127.0.0.1:8888"

    assert a._strip_html("<b>a</b> b") == "a b"
    assert a.parse_cn_number("1.5亿") == 150_000_000
    assert a.parse_cn_number("abc") == 0
    assert a.parse_cn_number(None) == 0
    start, end = a._date_range()
    assert len(start) == 10 and len(end) == 10


def test_youmi_competitor_search_material_carries_resolved_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = youmi_module

    async def fake_resolve(query: str, kind: str) -> dict[str, str]:
        return {"op": "getGlobalMaterialList", "brandId": "b1", "author": "春瓷"}

    async def fake_gql(operation: str, variables: dict[str, Any]) -> dict[str, Any]:
        return {
            "globalMaterialList": {
                "data": [
                    {
                        "material": {
                            "id": "m1",
                            "slogan": "春瓷素材",
                            "resource": [{"url": "https://cdn/v.mp4", "type": "mp4"}],
                        }
                    }
                ],
                "total": 1,
            }
        }

    async def fake_authors(items: Any) -> dict[str, str]:
        return {}

    monkeypatch.setattr(a, "_resolve_competitor", fake_resolve)
    monkeypatch.setattr(a, "_gql", fake_gql)
    monkeypatch.setattr(a, "_author_names", fake_authors)
    assert asyncio.run(a.resolve_competitor_name("春瓷", "品牌")) == "春瓷"
    found = asyncio.run(
        a.find_material(SimpleNamespace(mode="competitor", query="春瓷", type="品牌"), "m1")
    )
    assert found is not None and found.competitor_name == "春瓷"
    mat = a._to_material(
        {"material": {"id": "x1", "resource": [{"url": "https://cdn/x.mp4", "type": "mp4"}]}},
        {},
        "fb",
        "  春瓷  ",
    )
    assert mat is not None and mat.competitor_name == "春瓷"


def test_youmi_key_fields_and_material_branches() -> None:
    a = youmi_module
    kf = a._key_fields
    assert kf("5") == ("5", "Digit5", 53)
    assert kf("@") == ("@", "Digit2", 50)
    assert kf(".") == (".", "Period", 190)
    assert kf("a") == ("a", "KeyA", 65)
    assert kf(" ") == (" ", "Space", 32)
    assert kf("?") == ("?", "", 0)

    assert a._metrics_text({}) == ""
    metrics = a._metrics_text(
        {
            "impressionInc2yDefinite": "",
            "impression_inc_2y": "10万",
            "socialInfo": {
                "like": {"valueDefinite": "", "value": "7"},
                "comment": {"valueDefinite": "0", "value": "3"},
            },
        }
    )
    assert "曝光 10万" in metrics and "点赞 7" in metrics and "评论" not in metrics

    assert a._to_material({}, {}, "") is None
    mat = a._to_material(
        {
            "material": {
                "id": "x1",
                "duration": 6,
                "resource": [{"url": "https://cdn.example/a.mp4", "type": "video"}],
            }
        },
        {},
        "",
    )
    assert mat is not None
    assert mat.video_url.endswith(".mp4") and mat.duration_sec == 6.0
    assert mat.author_name == "抖音" and mat.title == "有米云素材"

    cases = (
        ({"url": "u", "firstFrame": "https://f/1.jpg"}, "https://f/1.jpg"),
        ({"url": "https://img/a.png", "type": "image"}, "https://img/a.png"),
        ({"url": "https://cdn/x.jpeg?x=1", "type": "other"}, "https://cdn/x.jpeg?x=1"),
        ({"url": "https://cdn/x.bin", "type": "other"}, ""),
    )
    for res, expect in cases:
        mat2 = a._to_material({"material": {"id": "x2", "resource": [res]}}, {}, "fb")
        assert mat2 is not None and mat2.cover_url == expect and mat2.author_name == "fb"

    mat3 = a._to_material(
        {"material": {"id": "x3", "cc_uids": ["u1"], "resource": []}},
        {"u1": "作者"},
        "fb",
    )
    assert mat3 is not None and mat3.author_name == "作者" and mat3.duration_sec == 0.0


def test_youmi_cdp_basic_helpers(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    monkeypatch.setattr(a.random, "random", lambda: 0.01)

    async def run() -> None:
        ws = FakeWS()
        seq = [0]
        await a._cdp_send(ws, seq, "A.b", {"x": 1})
        assert seq[0] == 1
        assert ws.sent[-1]["method"] == "A.b" and ws.sent[-1]["params"] == {"x": 1}

        ws2 = FakeWS([{"id": 999}, {"result": {"result": {"value": "v"}}}])
        value = await a._cdp_eval(ws2, [0], "1+1")
        assert value == "v"
        ws3 = FakeWS([{}])
        assert await a._cdp_eval(ws3, [0], "x") is None

        await a._mouse_move(ws, seq, 1.234, 2.0)
        assert ws.sent[-1]["params"] == {"type": "mouseMoved", "x": 1.23, "y": 2.0}
        await a._mouse_move(ws, seq, 1.0, 2.0, buttons=1)
        assert ws.sent[-1]["params"]["buttons"] == 1
        assert ws.sent[-1]["params"]["button"] == "left"

        before = len(ws.sent)
        await a._human_move_to(ws, seq, 0.0, 0.0, 50.0, 50.0)
        moved = ws.sent[before:]
        assert 7 <= len(moved) <= 13
        assert all(m["params"]["type"] == "mouseMoved" for m in moved)

        before = len(ws.sent)
        await a._click_point(ws, seq, 10.0, 20.0)
        types = [m["params"].get("type") for m in ws.sent[before:]]
        assert "mousePressed" in types and "mouseReleased" in types

        await a._human_click(ws, seq, 10.0, 20.0)

        before = len(ws.sent)
        await a._select_all(ws, seq)
        keys = [m for m in ws.sent[before:] if m["method"] == "Input.dispatchKeyEvent"]
        assert len(keys) == 4 and keys[0]["params"]["modifiers"] == 2

        before = len(ws.sent)
        await a._human_type(ws, seq, "a1")
        typed = [m for m in ws.sent[before:] if m["method"] == "Input.dispatchKeyEvent"]
        assert len(typed) == 4 and typed[0]["params"]["text"] == "a"

    asyncio.run(run())


def test_youmi_click_text_switch_mode_and_login_button(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    clicked: list[tuple[float, float]] = []

    async def fake_click(ws: Any, seq: Any, x: float, y: float) -> None:
        clicked.append((x, y))

    monkeypatch.setattr(a, "_human_click", fake_click)
    vals: list[str] = [""]

    async def fake_eval(ws: Any, seq: Any, expr: str) -> Any:
        return vals[0]

    monkeypatch.setattr(a, "_cdp_eval", fake_eval)

    async def run() -> None:
        ws = FakeWS()
        seq = [0]
        assert await a._click_text(ws, seq, ".a", "x") is False
        vals[0] = json.dumps({"x": 3.0, "y": 4.0})
        assert await a._click_text(ws, seq, ".a", "x") is True
        assert await a._click_login_button(ws, seq) is True
        vals[0] = ""
        assert await a._click_login_button(ws, seq) is False
        assert clicked == [(3.0, 4.0), (3.0, 4.0)]

    asyncio.run(run())

    calls: list[tuple[str, str]] = []

    async def fake_click_text(ws: Any, seq: Any, selector: str, pattern: str) -> bool:
        calls.append((selector, pattern))
        return len(calls) % 2 == 1

    monkeypatch.setattr(a, "_click_text_match", fake_click_text)

    async def run_switch() -> None:
        ws = FakeWS()
        await a._switch_login_mode(ws, [0], "user@x.com")
        assert calls == [
            (".toggle-btn", a._PASSWORD_TAB_RE),
            (".tab", a._EMAIL_TAB_RE),
        ]
        calls.clear()
        await a._switch_login_mode(ws, [0], "user")
        assert calls == [(".toggle-btn", a._PASSWORD_TAB_RE)]

        # 正则点击本身：命中/未命中
        assert await a._click_text_match(ws, [0], ".a", "x") is False
        vals[0] = json.dumps({"x": 3.0, "y": 4.0})
        assert await a._click_text_match(ws, [0], ".a", "x") is True

    asyncio.run(run_switch())


def test_youmi_wait_login_form(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    queue: list[str] = []
    points: list[tuple[float, float]] = []

    async def fake_eval(ws: Any, seq: Any, expr: str) -> Any:
        return queue.pop(0) if queue else "{}"

    async def fake_point(ws: Any, seq: Any, x: float, y: float) -> None:
        points.append((x, y))

    monkeypatch.setattr(a, "_cdp_eval", fake_eval)
    monkeypatch.setattr(a, "_click_point", fake_point)

    async def run() -> None:
        ws = FakeWS()
        seq = [0]
        queue[:] = [json.dumps({"ready": "complete", "form": True, "items": 0})]
        assert await a._wait_login_form(ws, seq) is True

        queue[:] = [
            json.dumps({"ready": "complete", "form": False, "items": 2}),
            json.dumps({"x": 7.0, "y": 8.0}),
            json.dumps({"ready": "complete", "form": True, "items": 0}),
        ]
        assert await a._wait_login_form(ws, seq) is True
        assert points == [(7.0, 8.0)]

        points.clear()
        queue[:] = [
            json.dumps({"ready": "complete", "form": False, "items": 2}),
            "",
            json.dumps({"ready": "complete", "form": True, "items": 0}),
        ]
        assert await a._wait_login_form(ws, seq) is True
        assert points == []

        queue[:] = [json.dumps({"ready": "complete", "form": False, "items": 0})] * 60
        assert await a._wait_login_form(ws, seq) is False

    asyncio.run(run())


def test_youmi_fill_credentials(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    calls: dict[str, Any] = {"click": [], "type": [], "select": 0}
    fields = json.dumps({"acct": {"x": 1.0, "y": 2.0}, "pw": {"x": 3.0, "y": 4.0}})
    state: dict[str, Any] = {
        "fields_calls": 0,
        "agree": "none",
        "checked": True,
        "force_empty": False,
        "fallback": 0,
    }

    async def fake_click(ws: Any, seq: Any, x: float, y: float) -> None:
        calls["click"].append((x, y))

    async def fake_type(ws: Any, seq: Any, text: str) -> None:
        calls["type"].append(text)

    async def fake_select(ws: Any, seq: Any) -> None:
        calls["select"] += 1

    async def fake_eval(ws: Any, seq: Any, expr: str) -> Any:
        if expr == a._FIELDS_JS:
            state["fields_calls"] += 1
            if state["force_empty"] or state["fields_calls"] < 3:
                return ""
            return fields
        if expr == a._AGREE_JS:
            return state["agree"]
        if expr == a._AGREE_CHECKED_JS:
            return state["checked"]
        state["fallback"] += 1
        return True

    monkeypatch.setattr(a, "_human_click", fake_click)
    monkeypatch.setattr(a, "_human_type", fake_type)
    monkeypatch.setattr(a, "_select_all", fake_select)
    monkeypatch.setattr(a, "_cdp_eval", fake_eval)

    async def run() -> None:
        ws = FakeWS()
        seq = [0]
        assert await a._fill_credentials(ws, seq, "user@x.com", "pw") is True
        assert calls["type"] == ["user@x.com", "pw"]
        assert calls["select"] == 2 and len(calls["click"]) == 2
        assert state["fallback"] == 0

        state["agree"] = json.dumps({"x": 9.0, "y": 8.0})
        state["checked"] = False
        assert await a._fill_credentials(ws, seq, "user", "pw") is True
        assert len(calls["click"]) == 5 and state["fallback"] == 1

        state["force_empty"] = True
        assert await a._fill_credentials(ws, seq, "user", "pw") is False

    asyncio.run(run())


def test_youmi_ws_session_and_slider_result(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module

    async def run_session() -> None:
        ws = FakeWS(
            [
                {
                    "result": {
                        "cookies": [
                            {"name": "sessionId", "value": "v", "domain": ".youcloud.com"}
                        ]
                    }
                }
            ]
        )
        assert await a._ws_has_session(ws, [0]) is True
        ws2 = FakeWS(
            [{"result": {"cookies": [{"name": "sid", "value": "v", "domain": ".youcloud.com"}]}}]
        )
        assert await a._ws_has_session(ws2, [0]) is False

    asyncio.run(run_session())

    state = {"mode": "failed"}

    async def fake_eval(ws: Any, seq: Any, expr: str) -> Any:
        mode = state["mode"]
        if mode == "failed":
            return json.dumps({"failed": True})
        if mode == "hidden":
            return json.dumps({"sliderVisible": False})
        if mode == "passed":
            return json.dumps({"sliderVisible": True, "sliderText": "验证通过"})
        return json.dumps({"sliderVisible": True, "sliderText": ""})

    monkeypatch.setattr(a, "_cdp_eval", fake_eval)

    async def run_slider() -> None:
        ws = FakeWS()
        seq = [0]
        assert await a._wait_slider_result(ws, seq, wait_sec=2.0) == "failed"
        state["mode"] = "hidden"
        assert await a._wait_slider_result(ws, seq, wait_sec=2.0) == "passed"
        state["mode"] = "passed"
        assert await a._wait_slider_result(ws, seq, wait_sec=2.0) == "passed"
        state["mode"] = "loop"
        assert await a._wait_slider_result(ws, seq, wait_sec=2.0) == "timeout"

    asyncio.run(run_slider())


def test_youmi_human_drag_slider(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    geom_calls = {"n": 0}

    async def fake_eval(ws: Any, seq: Any, expr: str) -> Any:
        if expr == a._SLIDER_GEOM_JS:
            geom_calls["n"] += 1
            if geom_calls["n"] <= 2:
                return ""
            return json.dumps({"x": 100.0, "y": 200.0, "toX": 320.0})
        if expr == a._LOGIN_STATE_JS:
            return json.dumps({"sliderVisible": False})
        return "{}"

    monkeypatch.setattr(a, "_cdp_eval", fake_eval)
    monkeypatch.setattr(a.random, "random", lambda: 0.01)

    async def run() -> None:
        ws = FakeWS()
        result = await a._human_drag_slider(ws, [0])
        assert result == "passed"
        types = [
            m["params"].get("type")
            for m in ws.sent
            if m["method"] == "Input.dispatchMouseEvent"
        ]
        assert "mousePressed" in types and "mouseReleased" in types and "mouseMoved" in types

    asyncio.run(run())

    async def empty_eval(ws: Any, seq: Any, expr: str) -> Any:
        return ""

    monkeypatch.setattr(a, "_cdp_eval", empty_eval)
    assert asyncio.run(a._human_drag_slider(FakeWS(), [0])) == "missing"


def test_youmi_finish_login_and_fresh_document(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module

    async def run_finish() -> None:
        ws = FakeWS()
        seq = [0]

        async def has_true(ws_: Any, seq_: Any) -> bool:
            return True

        async def has_false(ws_: Any, seq_: Any) -> bool:
            return False

        monkeypatch.setattr(a, "_ws_has_session", has_true)
        assert await a._finish_login(ws, seq) is True

        monkeypatch.setattr(a, "_ws_has_session", has_false)
        state = {
            "url": "https://console.youshu.youcloud.com/x",
            "hasform": False,
            "failed": False,
            "verifying": False,
        }

        async def fake_eval(ws_: Any, seq_: Any, expr: str) -> Any:
            return json.dumps(
                {
                    "url": state["url"],
                    "hasForm": state["hasform"],
                    "failed": state["failed"],
                    "verifying": state["verifying"],
                }
            )

        monkeypatch.setattr(a, "_cdp_eval", fake_eval)
        assert await a._finish_login(ws, seq) is True

        state["url"] = "https://auth.youcloud.com/login"
        state["failed"] = True
        assert await a._finish_login(ws, seq) is False

        state["failed"] = False
        state["hasform"] = True
        clicks: list[int] = []

        async def fake_btn(ws_: Any, seq_: Any) -> bool:
            clicks.append(1)
            return True

        monkeypatch.setattr(a, "_click_login_button", fake_btn)
        seqs = iter([False, False, True])

        async def has_seq(ws_: Any, seq_: Any) -> bool:
            return next(seqs, True)

        monkeypatch.setattr(a, "_ws_has_session", has_seq)
        assert await a._finish_login(ws, seq) is True
        assert clicks == [1]

        state["hasform"] = False
        state["verifying"] = True
        monkeypatch.setattr(a, "_ws_has_session", has_false)
        assert await a._finish_login(ws, seq) is False

    asyncio.run(run_finish())

    vals = [
        "not-json",
        json.dumps({"mark": "undefined", "ready": "complete", "url": "https://auth.youcloud.com/login"}),
    ]

    async def fresh_eval(ws: Any, seq: Any, expr: str) -> Any:
        if vals:
            return vals.pop(0)
        return json.dumps({"mark": "1", "ready": "loading", "url": "x"})

    monkeypatch.setattr(a, "_cdp_eval", fresh_eval)

    async def run_fresh() -> None:
        await a._wait_fresh_document(FakeWS(), [0])
        assert vals == []
        await a._wait_fresh_document(FakeWS(), [0])

    asyncio.run(run_fresh())


def test_youmi_read_cookies_and_status(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module
    monkeypatch.setattr(a, "cdp_url", lambda: "http://127.0.0.1:9421")

    async def run() -> None:
        monkeypatch.setattr(
            a.httpx,
            "AsyncClient",
            lambda *args, **kwargs: FakeHttpClient(exc=RuntimeError("down")),
        )
        assert await a._read_cookies() == (False, [])

        monkeypatch.setattr(
            a.httpx,
            "AsyncClient",
            lambda *args, **kwargs: FakeHttpClient(data=[{"type": "other"}]),
        )
        assert await a._read_cookies() == (True, [])

        targets = [
            {"type": "page", "webSocketDebuggerUrl": "ws://a", "url": "https://other"},
            {"type": "page", "webSocketDebuggerUrl": "ws://b", "url": "https://console.youshu.youcloud.com/x"},
        ]
        monkeypatch.setattr(
            a.httpx,
            "AsyncClient",
            lambda *args, **kwargs: FakeHttpClient(data=targets),
        )
        ws = FakeWS(
            [
                {
                    "result": {
                        "cookies": [
                            {"name": "sessionId", "value": "v", "domain": ".youcloud.com"}
                        ]
                    }
                }
            ]
        )
        used: list[str] = []

        @asynccontextmanager
        async def fake_connect(url: str, **kwargs: Any):
            used.append(url)
            yield ws

        monkeypatch.setattr(a.websockets, "connect", fake_connect)
        ok, cookies = await a._read_cookies()
        assert ok is True and cookies[0]["name"] == "sessionId" and used == ["ws://b"]

        targets2 = [{"type": "page", "webSocketDebuggerUrl": "ws://a", "url": "https://other"}]
        monkeypatch.setattr(
            a.httpx,
            "AsyncClient",
            lambda *args, **kwargs: FakeHttpClient(data=targets2),
        )
        assert await a._read_cookies() == (True, [])

        @asynccontextmanager
        async def bad_connect(url: str, **kwargs: Any):
            raise RuntimeError("ws down")
            yield  # pragma: no cover

        monkeypatch.setattr(a.websockets, "connect", bad_connect)
        assert await a._read_cookies() == (False, [])

    asyncio.run(run())

    async def status_run() -> None:
        async def c1() -> tuple[bool, list[dict[str, Any]]]:
            return True, [{"name": "sessionId", "value": "v", "domain": ".youcloud.com"}]

        async def c2() -> tuple[bool, list[dict[str, Any]]]:
            return True, [{"name": "sessionId", "value": "", "domain": ".youcloud.com"}]

        async def c3() -> tuple[bool, list[dict[str, Any]]]:
            return False, []

        monkeypatch.setattr(a, "_read_cookies", c1)
        assert await a.check_status() == "connected"
        monkeypatch.setattr(a, "_read_cookies", c2)
        assert await a.check_status() == "expired"
        monkeypatch.setattr(a, "_read_cookies", c3)
        assert await a.check_status() == "disabled"

    asyncio.run(status_run())


def test_youmi_browser_user_agent_prefers_real_ua(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module
    monkeypatch.setattr(a, "cdp_url", lambda: "http://127.0.0.1:9411")
    monkeypatch.setattr(a, "_cached_user_agent", ("", 0.0))

    async def run() -> None:
        targets = [
            {"type": "page", "webSocketDebuggerUrl": "ws://a", "url": "https://other"},
        ]
        monkeypatch.setattr(
            a.httpx, "AsyncClient", lambda *args, **kwargs: FakeHttpClient(data=targets)
        )
        ws = FakeWS([{"result": {"result": {"value": "Chrome/158.0.0.0"}}}])

        @asynccontextmanager
        async def fake_connect(url: str, **kwargs: Any):
            yield ws

        monkeypatch.setattr(a.websockets, "connect", fake_connect)
        assert await a._browser_user_agent() == "Chrome/158.0.0.0"
        # 缓存命中后不再连 CDP
        called: list[str] = []

        @asynccontextmanager
        async def no_connect(url: str, **kwargs: Any):
            called.append(url)
            yield ws  # pragma: no cover

        monkeypatch.setattr(a.websockets, "connect", no_connect)
        assert await a._browser_user_agent() == "Chrome/158.0.0.0"
        assert called == []

        # CDP 不可用时回退默认 UA
        monkeypatch.setattr(a, "_cached_user_agent", ("", 0.0))
        monkeypatch.setattr(
            a.httpx,
            "AsyncClient",
            lambda *args, **kwargs: FakeHttpClient(exc=RuntimeError("down")),
        )
        assert await a._browser_user_agent() == a.USER_AGENT

    asyncio.run(run())


def test_youmi_gql_error_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module

    with pytest.raises(BadRequest, match="模板缺失"):
        asyncio.run(a._gql("nope", {}))

    async def fake_cookies_ok() -> tuple[bool, list[dict[str, Any]]]:
        return True, [
            {"name": "sessionId", "value": "v", "domain": ".youcloud.com"},
            {"name": "x", "value": "", "domain": ".youcloud.com"},
        ]

    async def fake_cookies_down() -> tuple[bool, list[dict[str, Any]]]:
        return False, []

    monkeypatch.setattr(a, "_read_cookies", fake_cookies_down)
    with pytest.raises(BadRequest, match="未启动"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    async def fake_cookies_no_session() -> tuple[bool, list[dict[str, Any]]]:
        return True, [{"name": "x", "value": "v", "domain": ".youcloud.com"}]

    monkeypatch.setattr(a, "_read_cookies", fake_cookies_no_session)
    with pytest.raises(BadRequest, match="失效"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    monkeypatch.setattr(a, "_read_cookies", fake_cookies_ok)

    class GqlClient:
        def __init__(self, resp: FakeResp | None = None, exc: Exception | None = None) -> None:
            self.resp = resp or FakeResp({})
            self.exc = exc
            self.posts: list[tuple[str, Any, Any]] = []

        async def __aenter__(self) -> GqlClient:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def post(self, url: str, json: Any = None, headers: Any = None) -> FakeResp:
            self.posts.append((url, json, headers))
            if self.exc is not None:
                raise self.exc
            return self.resp

    monkeypatch.setattr(
        a.httpx,
        "AsyncClient",
        lambda *args, **kwargs: GqlClient(exc=httpx.ConnectError("boom")),
    )
    with pytest.raises(BadRequest, match="请求失败，请稍后重试"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    monkeypatch.setattr(
        a.httpx,
        "AsyncClient",
        lambda *args, **kwargs: GqlClient(exc=httpx.ReadTimeout("slow")),
    )
    with pytest.raises(BadRequest, match="请求超时，请稍后重试"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    monkeypatch.setattr(
        a.httpx,
        "AsyncClient",
        lambda *args, **kwargs: GqlClient(resp=FakeResp({}, status=502)),
    )
    with pytest.raises(BadRequest, match="502"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    monkeypatch.setattr(a, "_has_credentials", lambda: False)
    monkeypatch.setattr(
        a.httpx,
        "AsyncClient",
        lambda *args, **kwargs: GqlClient(resp=FakeResp({"errors": [{"message": "x"}]})),
    )
    with pytest.raises(BadRequest, match="接口返回异常"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    monkeypatch.setattr(a, "_has_credentials", lambda: True)

    async def relogin_false() -> bool:
        return False

    monkeypatch.setattr(a, "_force_relogin", relogin_false)
    with pytest.raises(BadRequest, match="接口返回异常"):
        asyncio.run(a._gql("getGlobalMaterialList", {}))

    client = GqlClient(resp=FakeResp({"errors": []}))
    monkeypatch.setattr(a.httpx, "AsyncClient", lambda *args, **kwargs: client)
    assert asyncio.run(a._gql("getGlobalMaterialList", {})) == {}
    headers = client.posts[0][2]
    assert headers["Cookie"] == "sessionId=v"
    assert headers["User-Agent"] == a.USER_AGENT


def test_youmi_resolve_competitor_and_author_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module
    with pytest.raises(BadRequest, match="暂不支持"):
        asyncio.run(a._resolve_competitor("x", "店铺"))

    payloads = iter(
        [
            {"ysSearch": []},
            {"ysSearch": [{"type": "Kol", "list": [{"info": {"nickname": "雨范"}}]}]},
        ]
    )

    async def fake_gql(op: str, variables: dict[str, Any]) -> dict[str, Any]:
        return next(payloads)

    monkeypatch.setattr(a, "_gql", fake_gql)
    with pytest.raises(BadRequest, match="未找到"):
        asyncio.run(a._resolve_competitor("雨范", "账号"))
    with pytest.raises(BadRequest, match="信息不完整"):
        asyncio.run(a._resolve_competitor("雨范", "账号"))

    called: list[tuple[str, dict[str, Any]]] = []

    async def good_gql(op: str, variables: dict[str, Any]) -> dict[str, Any]:
        called.append((op, variables))
        return {
            "leafletTalentList": [
                {"uid": "u1", "nickname": "作者"},
                {"uid": "", "nickname": "x"},
            ]
        }

    monkeypatch.setattr(a, "_gql", good_gql)
    assert asyncio.run(a._author_names([])) == {}
    assert asyncio.run(a._author_names([{"material": {"cc_uids": ["u1", ""]}}])) == {"u1": "作者"}
    assert called and called[0][0] == "leafletTalentList"

    async def bad_gql(op: str, variables: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("x")

    monkeypatch.setattr(a, "_gql", bad_gql)
    assert asyncio.run(a._author_names([{"material": {"cc_uids": ["u2"]}}])) == {}


def test_youmi_fetch_list_and_search_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module
    with pytest.raises(BadRequest, match="请输入关键词"):
        asyncio.run(a._fetch_list(SimpleNamespace(mode="keyword", query="  ")))
    with pytest.raises(BadRequest, match="请输入同行/竞品名称"):
        asyncio.run(a._fetch_list(SimpleNamespace(mode="competitor", query="")))
    with pytest.raises(BadRequest, match="不支持的搜索方式"):
        asyncio.run(a._fetch_list(SimpleNamespace(mode="other", query="x")))

    captured: list[tuple[str, dict[str, Any]]] = []

    async def fake_gql(op: str, variables: dict[str, Any]) -> dict[str, Any]:
        captured.append((op, variables))
        return {"globalMaterialList": {"data": [{"material": {"id": "1"}}], "total": 3}}

    monkeypatch.setattr(a, "_gql", fake_gql)

    async def fake_resolve(query: str, kind: str) -> dict[str, str]:
        return {"op": "getKolGlobalMaterialList", "uid": "u1", "author": "作者"}

    monkeypatch.setattr(a, "_resolve_competitor", fake_resolve)
    items, ctx = asyncio.run(
        a._fetch_list(SimpleNamespace(mode="competitor", query="x", type="账号"))
    )
    assert captured[-1][0] == "getKolGlobalMaterialList" and captured[-1][1]["uid"] == "u1"
    assert ctx["author"] == "作者" and ctx["total"] == 3 and len(items) == 1

    async def fake_resolve_brand(query: str, kind: str) -> dict[str, str]:
        return {"op": "getGlobalMaterialList", "brandId": "b1", "author": "品牌"}

    monkeypatch.setattr(a, "_resolve_competitor", fake_resolve_brand)
    _, ctx2 = asyncio.run(a._fetch_list(SimpleNamespace(mode="competitor", query="x", type="品牌")))
    assert captured[-1][1]["brandId"] == "b1" and ctx2["author"] == "品牌"

    asyncio.run(a._fetch_list(SimpleNamespace(query="词")))
    assert captured[-1][0] == "getGlobalMaterialList" and captured[-1][1]["keyword"] == "词"

    items = [
        {"material": {"id": "m1", "impression_inc_2y": "10万", "resource": []}},
        {"material": {"id": "m2", "impression_inc_2y": "20万", "resource": []}},
        {"material": {"id": "", "impression_inc_2y": "30万", "resource": []}},
    ] + [{"material": {"id": f"p{i}", "impression_inc_2y": "1", "resource": []}} for i in range(12)]

    async def fake_fetch(payload: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return items, {"author": "作者", "total": 5}

    async def fake_authors(_items: list[dict[str, Any]]) -> dict[str, str]:
        return {}

    async def fake_covers(mats: list[Any]) -> list[str]:
        return [m.cover_url for m in mats]

    monkeypatch.setattr(a, "_fetch_list", fake_fetch)
    monkeypatch.setattr(a, "_author_names", fake_authors)
    monkeypatch.setattr(a, "_localize_covers", fake_covers)

    res = asyncio.run(a.search(SimpleNamespace(mode="keyword", query="x", page=2)))
    assert res["page"] == 2 and res["items"] and res["hasMore"] is False
    res1 = asyncio.run(a.search(SimpleNamespace(mode="keyword", query="x", page=1)))
    ids = [x["externalId"] for x in res1["items"]]
    assert "" not in ids and "m2" in ids
    assert res1["hasMore"] is False

    found = asyncio.run(a.find_material(SimpleNamespace(mode="keyword", query="x"), "m2"))
    assert found is not None and found.external_id == "m2"
    missing = asyncio.run(a.find_material(SimpleNamespace(mode="keyword", query="x"), "nope"))
    assert missing is None


def test_youmi_localize_covers(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module

    class Resp:
        def __init__(self, status: int, content: bytes) -> None:
            self.status_code = status
            self.content = content

    class Client:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def get(self, url: str, headers: Any = None) -> Resp:
            if "fail" in url:
                raise RuntimeError("net")
            if "notfound" in url:
                return Resp(404, b"")
            if "empty" in url:
                return Resp(200, b"")
            return Resp(200, b"img")

    class Storage:
        def __init__(self, existing: tuple[str, ...] = ()) -> None:
            self.existing = set(existing)
            self.puts: list[tuple[str, bytes, Any]] = []
            self.urls: list[tuple[str, int]] = []

        async def exists(self, key: str) -> bool:
            if "covers/7.jpg" in key:
                raise RuntimeError("exists boom")
            return key in self.existing

        async def put(self, key: str, data: bytes, content_type: Any = None) -> None:
            self.puts.append((key, data, content_type))
            self.existing.add(key)

        async def presigned_download_url(self, key: str, expires_in: int = 0) -> str:
            self.urls.append((key, expires_in))
            return "https://signed/" + key

    monkeypatch.setattr(a.httpx, "AsyncClient", Client)

    def mat(ext: str, cover: str) -> Any:
        return a.YoumiMaterial(ext, "t", 1.0, "a", "抖音", ext, "", "", "", cover)

    async def run() -> None:
        assert await a._localize_covers([mat("1", "")]) == [""]

        def bad_storage() -> Any:
            raise RuntimeError("no storage")

        monkeypatch.setattr(a, "get_storage", bad_storage)
        assert await a._localize_covers([mat("1", "https://ok/1")]) == ["https://ok/1"]

        st = Storage(existing=("teardown/youmi-covers/2.jpg",))
        monkeypatch.setattr(a, "get_storage", lambda: st)
        mats = [
            mat("1", "https://ok/1"),
            mat("2", "https://ok/2"),
            mat("3", "https://notfound/3"),
            mat("4", "https://empty/4"),
            mat("5", "https://fail/5"),
            mat("6", ""),
            mat("7", "https://ok/7"),
        ]
        out = await a._localize_covers(mats)
        assert out[0] == "https://signed/teardown/youmi-covers/1.jpg"
        assert out[1] == "https://signed/teardown/youmi-covers/2.jpg"
        assert out[2] == "https://notfound/3"
        assert out[3] == "https://empty/4"
        assert out[4] == "https://fail/5"
        assert out[5] == ""
        assert out[6] == "https://ok/7"
        assert len(st.puts) == 1 and st.puts[0][2] == "image/jpeg"
        assert st.urls[0][1] == 6 * 3600

    asyncio.run(run())


def test_youmi_search_budget_and_cover_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module

    class SlowClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> SlowClient:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def get(self, url: str, headers: Any = None) -> Any:
            await asyncio.sleep(5)
            raise AssertionError("超时的封面不该等到下载完成")

    class Storage:
        async def exists(self, key: str) -> bool:
            return False

        async def put(self, key: str, data: bytes, content_type: Any = None) -> None:
            raise AssertionError("超时的封面不该落盘")

        async def presigned_download_url(self, key: str, expires_in: int = 0) -> str:
            raise AssertionError("超时的封面不该签名")

    mat = a.YoumiMaterial(
        "m1", "t", 1.0, "a", "抖音", "m1", "", "", "", "https://ok/cover.jpg"
    )
    monkeypatch.setattr(a.httpx, "AsyncClient", SlowClient)
    monkeypatch.setattr(a, "get_storage", lambda: Storage())
    monkeypatch.setattr(a, "COVERS_BUDGET_SEC", 0.05)
    assert asyncio.run(a._localize_covers([mat])) == ["https://ok/cover.jpg"]

    async def slow_fetch(payload: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        await asyncio.sleep(5)
        return [], {}

    monkeypatch.setattr(a, "_fetch_list", slow_fetch)
    monkeypatch.setattr(a, "SEARCH_BUDGET_SEC", 0.05)
    with pytest.raises(BadRequest, match="有米云查询超时"):
        asyncio.run(a.search(SimpleNamespace(mode="keyword", query="x", page=1)))


def test_youmi_download_and_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    a = youmi_module

    class Client:
        def __init__(self, status: int = 200, content: bytes = b"video") -> None:
            self.status = status
            self.content = content
            self.urls: list[str] = []

        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def get(self, url: str, headers: Any = None) -> FakeResp:
            self.urls.append(url)
            return FakeResp(None, status=self.status, content=self.content)

    monkeypatch.setattr(a.httpx, "AsyncClient", lambda *args, **kwargs: Client(200, b"video"))
    assert asyncio.run(a._download_video("https://v/1.mp4")) == b"video"

    monkeypatch.setattr(a.httpx, "AsyncClient", lambda *args, **kwargs: Client(404, b""))
    with pytest.raises(BadRequest, match="404"):
        asyncio.run(a._download_video("https://v/1.mp4"))

    m0 = a.YoumiMaterial("1", "标题", 1.0, "a", "抖音", "1", "", "https://src/", "", "")
    with pytest.raises(BadRequest, match="没有可下载"):
        asyncio.run(a.fetch_video_bytes(m0))

    class FallbackClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.urls: list[str] = []

        async def __aenter__(self) -> FallbackClient:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def get(self, url: str, headers: Any = None) -> FakeResp:
            self.urls.append(url)
            if url.endswith(".mp4"):
                return FakeResp(None, status=500, content=b"")
            return FakeResp(None, status=200, content=b"ok")

    monkeypatch.setattr(a.httpx, "AsyncClient", FallbackClient)
    m2 = a.YoumiMaterial(
        "1", "标题", 1.0, "a", "抖音", "1", "", "https://src/", "https://v/1.mp4", ""
    )
    assert asyncio.run(a.fetch_video_bytes(m2)) == b"ok"

    monkeypatch.setattr(a.httpx, "AsyncClient", lambda *args, **kwargs: Client(500, b""))
    m3 = a.YoumiMaterial(
        "1", "标题", 1.0, "a", "抖音", "1", "", "https://src/", "https://v/1.mp4", ""
    )
    with pytest.raises(BadRequest, match="500"):
        asyncio.run(a.fetch_video_bytes(m3))

    async def none_find(payload: Any, ext: str) -> Any:
        return None

    monkeypatch.setattr(a, "find_material", none_find)
    with pytest.raises(BadRequest, match="未找到该素材"):
        asyncio.run(a.prepare_preview_url(None, "x"))

    async def no_video_find(payload: Any, ext: str) -> Any:
        return a.YoumiMaterial("x", "t", 1.0, "a", "抖音", "x", "", "", "", "")

    monkeypatch.setattr(a, "find_material", no_video_find)
    with pytest.raises(BadRequest, match="没有可播放"):
        asyncio.run(a.prepare_preview_url(None, "x"))

    class Storage:
        def __init__(self, exists: bool) -> None:
            self._exists = exists
            self.puts: list[tuple[str, bytes, Any]] = []

        async def exists(self, key: str) -> bool:
            return self._exists

        async def put(self, key: str, data: bytes, content_type: Any = None) -> None:
            self.puts.append((key, data, content_type))

        async def put_file(self, key: str, path: Path, content_type: Any = None) -> None:
            self.puts.append((key, await asyncio.to_thread(path.read_bytes), content_type))

        async def presigned_download_url(self, key: str, expires_in: int = 0) -> str:
            return "https://signed/" + key

    async def video_find(payload: Any, ext: str) -> Any:
        return a.YoumiMaterial("x1", "标题", 1.0, "a", "抖音", "x1", "", "", "https://v/x.mp4", "")

    monkeypatch.setattr(a, "find_material", video_find)
    st = Storage(True)
    monkeypatch.setattr(a, "get_storage", lambda: st)
    url, title = asyncio.run(a.prepare_preview_url(None, "x1"))
    assert url.endswith("x1.mp4") and title == "标题" and st.puts == []

    st2 = Storage(False)
    monkeypatch.setattr(a, "get_storage", lambda: st2)

    async def fake_download(material: Any, target: Path, **kwargs: Any) -> int:
        await asyncio.to_thread(target.write_bytes, b"data")
        return 4

    monkeypatch.setattr(a, "download_video_to_path", fake_download)
    url2, _ = asyncio.run(a.prepare_preview_url(None, "x1"))
    assert url2.endswith("x1.mp4") and st2.puts[0][1] == b"data"

    async def huge_download(material: Any, target: Path, **kwargs: Any) -> int:
        raise BadRequest("该素材视频超过 500MB 上限")

    monkeypatch.setattr(a, "download_video_to_path", huge_download)
    st3 = Storage(False)
    monkeypatch.setattr(a, "get_storage", lambda: st3)
    with pytest.raises(BadRequest, match="500MB"):
        asyncio.run(a.prepare_preview_url(None, "x1"))
    assert st3.puts == []


def test_youmi_download_video_to_path_streams_with_headers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """流式落盘：保留有米云要求的 UA/Referer；超上限在读取途中即中止且不回退。"""
    a = youmi_module
    calls: list[dict[str, Any]] = []

    class StreamResp:
        def __init__(
            self, status: int, chunks: list[bytes], headers: dict[str, str] | None = None
        ) -> None:
            self.status_code = status
            self._chunks = chunks
            self.headers = headers or {}

        async def __aenter__(self) -> StreamResp:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def aiter_bytes(self):
            for chunk in self._chunks:
                yield chunk

    class Client:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        def stream(self, method: str, url: str, headers: Any = None) -> StreamResp:
            calls.append({"method": method, "url": url, "headers": headers})
            if "bad" in url:
                return StreamResp(404, [])
            if "huge" in url:
                return StreamResp(200, [b"x" * 6, b"y" * 6])
            return StreamResp(200, [b"abc", b"def"])

    monkeypatch.setattr(a.httpx, "AsyncClient", Client)
    target = tmp_path / "v.mp4"
    ok = a.YoumiMaterial("1", "t", 1.0, "a", "抖音", "1", "", "", "https://v/ok.mp4", "")
    size = asyncio.run(a.download_video_to_path(ok, target, max_bytes=10))
    assert size == 6 and target.read_bytes() == b"abcdef"
    assert calls[0]["method"] == "GET"
    assert calls[0]["headers"]["User-Agent"] == a.USER_AGENT
    assert calls[0]["headers"]["Referer"] == a.CONSOLE_ORIGIN

    # video_url 404 → 回退 source_url；仍带同样请求头
    calls.clear()
    fallback = a.YoumiMaterial(
        "2", "t", 1.0, "a", "抖音", "2", "", "https://v/share-ok", "https://v/bad.mp4", ""
    )
    assert asyncio.run(a.download_video_to_path(fallback, tmp_path / "v2.mp4", max_bytes=10)) == 6
    assert [c["url"] for c in calls] == ["https://v/bad.mp4", "https://v/share-ok"]
    assert all(c["headers"]["Referer"] == a.CONSOLE_ORIGIN for c in calls)

    # 超过上限：读取途中中止，不回退 source_url
    calls.clear()
    huge = a.YoumiMaterial(
        "3", "t", 1.0, "a", "抖音", "3", "", "https://v/share-ok", "https://v/huge.mp4", ""
    )
    with pytest.raises(BadRequest, match="上限"):
        asyncio.run(a.download_video_to_path(huge, tmp_path / "v3.mp4", max_bytes=10))
    assert [c["url"] for c in calls] == ["https://v/huge.mp4"]


def test_youmi_env_and_launch_browser(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    a = youmi_module
    monkeypatch.setattr(
        a,
        "_setting",
        lambda key, default="": {"YOUMI_ACCOUNT": "a", "YOUMI_PASSWORD": "b"}.get(key, default),
    )
    assert a._has_credentials() is True
    monkeypatch.setattr(a, "_setting", lambda key, default="": "")
    assert a._has_credentials() is False
    monkeypatch.setattr(a, "_setting", lambda key, default="": default)
    if sys.platform == "win32":
        # 生产机新版 Chrome 159 启动即崩溃，兜底路径允许 Edge（同为 Chromium CDP）。
        assert a._chrome_path().endswith(("chrome.exe", "msedge.exe"))
    else:
        assert a._chrome_path() == "google-chrome"

    monkeypatch.setattr(
        a,
        "_setting",
        lambda key, default="": '"C:/x/chrome.exe"' if key == "YOUMI_CHROME_PATH" else default,
    )
    assert a._chrome_path() == "C:/x/chrome.exe"

    monkeypatch.setattr(a, "_setting", lambda key, default="": "")
    assert a._profile_dir().name == "youmi-chrome-profile"
    monkeypatch.setattr(
        a,
        "_setting",
        lambda key, default="": str(tmp_path / "prof") if key == "YOUMI_PROFILE_DIR" else default,
    )
    assert a._profile_dir() == tmp_path / "prof"

    monkeypatch.setattr(a, "cdp_url", lambda: "http://127.0.0.1:9999")
    assert a._cdp_port() == 9999
    monkeypatch.setattr(a, "cdp_url", lambda: "http://127.0.0.1")
    assert a._cdp_port() == 9421
    monkeypatch.setattr(a, "cdp_url", lambda: "http://[bad")
    assert a._cdp_port() == 9421
    monkeypatch.setattr(a, "cdp_url", lambda: "http://127.0.0.1:9421")

    monkeypatch.setattr(a, "_chrome_path", lambda: str(tmp_path / "missing.exe"))
    assert a._launch_browser() is False

    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"x")
    monkeypatch.setattr(a, "_chrome_path", lambda: str(exe))
    monkeypatch.setattr(a, "_profile_dir", lambda: tmp_path / "profile")
    calls: list[tuple[Any, Any]] = []
    monkeypatch.setattr(a.subprocess, "Popen", lambda args, **kwargs: calls.append((args, kwargs)))
    assert a._launch_browser() is True
    launched = calls[0][0]
    assert any("--remote-debugging-port=9421" in arg for arg in launched)
    # 生产专用 Chrome 无 GPU 环境会因 GPU 进程 0xC0000005 崩溃：这两个开关必须带上
    assert "--disable-gpu" in launched
    assert "--disable-software-rasterizer" in launched
    assert "--enable-logging=stderr" in launched

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("nope")

    monkeypatch.setattr(a.subprocess, "Popen", boom)
    assert a._launch_browser() is False


def test_youmi_clear_cookies_and_force_relogin(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    monkeypatch.setattr(a, "cdp_url", lambda: "http://127.0.0.1:9421")

    monkeypatch.setattr(
        a.httpx, "AsyncClient", lambda *args, **kwargs: FakeHttpClient(data=[{"type": "other"}])
    )
    asyncio.run(a._clear_youcloud_cookies())

    ws = FakeWS(
        [
            {
                "result": {
                    "cookies": [
                        {"name": "sessionId", "value": "v", "domain": ".youcloud.com", "path": "/"},
                        {
                            "name": "localeLanguage",
                            "value": "zh",
                            "domain": ".youcloud.com",
                            "path": "/",
                        },
                        {"name": "x", "value": "v", "domain": "other.com", "path": "/"},
                    ]
                }
            }
        ]
    )

    @asynccontextmanager
    async def fake_connect(url: str, **kwargs: Any):
        yield ws

    monkeypatch.setattr(a.websockets, "connect", fake_connect)
    targets = [{"type": "page", "webSocketDebuggerUrl": "ws://a", "url": "https://x"}]
    monkeypatch.setattr(
        a.httpx, "AsyncClient", lambda *args, **kwargs: FakeHttpClient(data=targets)
    )
    asyncio.run(a._clear_youcloud_cookies())
    deleted = [m for m in ws.sent if m["method"] == "Network.deleteCookies"]
    assert len(deleted) == 1
    assert deleted[0]["params"] == {
        "name": "sessionId",
        "domain": ".youcloud.com",
        "path": "/",
    }

    monkeypatch.setattr(
        a.httpx, "AsyncClient", lambda *args, **kwargs: FakeHttpClient(exc=RuntimeError("x"))
    )
    asyncio.run(a._clear_youcloud_cookies())

    events: list[str] = []

    async def clear() -> None:
        events.append("clear")

    async def auto() -> bool:
        events.append("auto")
        return True

    monkeypatch.setattr(a, "_clear_youcloud_cookies", clear)
    monkeypatch.setattr(a, "_auto_login", auto)
    monkeypatch.setattr(a, "_last_login_attempt", -100.0)
    assert asyncio.run(a._force_relogin()) is True
    assert events == ["clear", "auto"]
    events.clear()
    assert asyncio.run(a._force_relogin()) is False
    assert events == []


def test_youmi_auto_login_branches(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    monkeypatch.setattr(a, "_setting", lambda key, default="": "")
    assert asyncio.run(a._auto_login()) is False

    monkeypatch.setattr(
        a, "_setting", lambda key, default="": "acc" if key == "YOUMI_ACCOUNT" else "pw"
    )
    closed: list[str] = []

    class AutoClient:
        payload: Any = {"id": "t1", "webSocketDebuggerUrl": "ws://login"}

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> AutoClient:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def put(self, url: str) -> FakeResp:
            return FakeResp(self.payload)

        async def get(self, url: str) -> FakeResp:
            closed.append(url)
            return FakeResp({})

    monkeypatch.setattr(a.httpx, "AsyncClient", AutoClient)
    ws = FakeWS()

    @asynccontextmanager
    async def fake_connect(url: str, **kwargs: Any):
        yield ws

    monkeypatch.setattr(a.websockets, "connect", fake_connect)

    async def run_success() -> None:
        async def form(ws_: Any, seq_: Any) -> bool:
            return True

        async def fill(ws_: Any, seq_: Any, account: str, password: str) -> bool:
            return True

        async def drag(ws_: Any, seq_: Any) -> str:
            return "passed"

        async def finish(ws_: Any, seq_: Any) -> bool:
            return True

        async def switch(ws_: Any, seq_: Any, account: str) -> None:
            return None

        monkeypatch.setattr(a, "_wait_login_form", form)
        monkeypatch.setattr(a, "_fill_credentials", fill)
        monkeypatch.setattr(a, "_human_drag_slider", drag)
        monkeypatch.setattr(a, "_finish_login", finish)
        monkeypatch.setattr(a, "_switch_login_mode", switch)
        assert await a._auto_login() is True

    asyncio.run(run_success())
    assert any("/json/close/t1" in url for url in closed)
    methods = [m["method"] for m in ws.sent]
    assert "Emulation.setFocusEmulationEnabled" in methods and "Page.bringToFront" in methods
    assert "Network.setCookie" in methods

    # 第 1 次没进登录页，第 2 次输入框失败，第 3 次没找到滑块 → 失败
    closed.clear()
    forms = iter([False, True, True])

    async def form_seq(ws_: Any, seq_: Any) -> bool:
        return next(forms, True)

    fills = iter([False, True])

    async def fill_seq(ws_: Any, seq_: Any, account: str, password: str) -> bool:
        return next(fills, True)

    async def drag_missing(ws_: Any, seq_: Any) -> str:
        return "missing"

    async def reload_eval(ws_: Any, seq_: Any, expr: str) -> Any:
        return 1

    async def noop_fresh(ws_: Any, seq_: Any) -> None:
        return None

    async def noop_switch(ws_: Any, seq_: Any, account: str) -> None:
        return None

    monkeypatch.setattr(a, "_wait_login_form", form_seq)
    monkeypatch.setattr(a, "_fill_credentials", fill_seq)
    monkeypatch.setattr(a, "_human_drag_slider", drag_missing)
    monkeypatch.setattr(a, "_cdp_eval", reload_eval)
    monkeypatch.setattr(a, "_wait_fresh_document", noop_fresh)
    monkeypatch.setattr(a, "_switch_login_mode", noop_switch)
    assert asyncio.run(a._auto_login()) is False

    # 滑块 failed / timeout，最后 finish_login 失败
    closed.clear()
    drags = iter(["failed", "timeout", "passed"])

    async def drag_seq(ws_: Any, seq_: Any) -> str:
        return next(drags)

    async def fill_ok(ws_: Any, seq_: Any, account: str, password: str) -> bool:
        return True

    async def form_ok(ws_: Any, seq_: Any) -> bool:
        return True

    async def finish_false(ws_: Any, seq_: Any) -> bool:
        return False

    monkeypatch.setattr(a, "_wait_login_form", form_ok)
    monkeypatch.setattr(a, "_fill_credentials", fill_ok)
    monkeypatch.setattr(a, "_human_drag_slider", drag_seq)
    monkeypatch.setattr(a, "_finish_login", finish_false)
    assert asyncio.run(a._auto_login()) is False

    # 异常路径
    async def form_boom(ws_: Any, seq_: Any) -> bool:
        raise RuntimeError("boom")

    monkeypatch.setattr(a, "_wait_login_form", form_boom)
    assert asyncio.run(a._auto_login()) is False
    assert any("/json/close/t1" in url for url in closed)

    # 没有 webSocketDebuggerUrl
    class NoWsClient(AutoClient):
        payload = {"id": "t9"}

    monkeypatch.setattr(a.httpx, "AsyncClient", NoWsClient)
    assert asyncio.run(a._auto_login()) is False


def test_youmi_ensure_session_branches(
    monkeypatch: pytest.MonkeyPatch, fast_asyncio: FakeClock
) -> None:
    a = youmi_module
    auto_calls: list[int] = []

    async def auto() -> bool:
        auto_calls.append(1)
        return True

    monkeypatch.setattr(a, "_auto_login", auto)

    async def run() -> None:
        async def connected() -> str:
            return "connected"

        monkeypatch.setattr(a, "check_status", connected)
        assert await a.ensure_session() == "connected"

        statuses = iter(["expired", "connected"])

        async def two_status() -> str:
            return next(statuses, "connected")

        monkeypatch.setattr(a, "check_status", two_status)
        assert await a.ensure_session() == "connected"

        async def expired() -> str:
            return "expired"

        monkeypatch.setattr(a, "check_status", expired)

        async def unreachable() -> tuple[bool, list[dict[str, Any]]]:
            return False, []

        monkeypatch.setattr(a, "_read_cookies", unreachable)
        monkeypatch.setattr(a, "_launch_browser", lambda: False)
        assert await a.ensure_session() == "disabled"

        calls = {"n": 0}

        async def becomes_reachable() -> tuple[bool, list[dict[str, Any]]]:
            calls["n"] += 1
            return (calls["n"] > 1), []

        monkeypatch.setattr(a, "_read_cookies", becomes_reachable)
        monkeypatch.setattr(a, "_launch_browser", lambda: True)
        statuses2 = iter(["expired", "expired", "connected"])

        async def three_status() -> str:
            return next(statuses2, "connected")

        monkeypatch.setattr(a, "check_status", three_status)
        assert await a.ensure_session() == "connected"

        async def never_reachable() -> tuple[bool, list[dict[str, Any]]]:
            return False, []

        monkeypatch.setattr(a, "_read_cookies", never_reachable)
        monkeypatch.setattr(a, "_launch_browser", lambda: True)
        monkeypatch.setattr(a, "check_status", expired)
        assert await a.ensure_session() == "disabled"

        async def reachable() -> tuple[bool, list[dict[str, Any]]]:
            return True, []

        monkeypatch.setattr(a, "_read_cookies", reachable)
        monkeypatch.setattr(a, "_has_credentials", lambda: False)
        assert await a.ensure_session() == "expired"

        monkeypatch.setattr(a, "_has_credentials", lambda: True)
        monkeypatch.setattr(a, "_last_login_attempt", -100.0)
        statuses3 = iter(["expired", "expired", "connected"])

        async def final_status() -> str:
            return next(statuses3, "connected")

        monkeypatch.setattr(a, "check_status", final_status)
        auto_calls.clear()
        assert await a.ensure_session() == "connected"
        assert auto_calls == [1]

        monkeypatch.setattr(a, "check_status", expired)
        monkeypatch.setattr(a, "_last_login_attempt", 10000.0)
        auto_calls.clear()
        assert await a.ensure_session() == "expired"
        assert auto_calls == []

    asyncio.run(run())


def test_youmi_status_snapshot_reads_check_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = youmi_module

    async def connected() -> str:
        return "connected"

    monkeypatch.setattr(a, "check_status", connected)
    assert asyncio.run(a.status_snapshot()) == "connected"


def test_youmi_status_kick_session_is_single_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """后台连接任务：单飞、冷却、force 立即重试、异常/取消不泄漏。"""
    a = youmi_module

    async def scenario() -> None:
        monkeypatch.setattr(a, "_session_task", None)
        monkeypatch.setattr(a, "_last_session_kick", float("-inf"))
        started = asyncio.Event()
        release = asyncio.Event()
        calls: list[int] = []

        async def fake_ensure() -> str:
            calls.append(1)
            started.set()
            await release.wait()
            return "connected"

        monkeypatch.setattr(a, "ensure_session", fake_ensure)
        assert a.session_busy() is False
        assert a.kick_session() is True
        assert a.session_busy() is True
        assert a.kick_session(force=True) is False, "已有任务在跑时不再新建"
        task = a._session_task
        assert task is not None
        await started.wait()
        assert calls == [1]
        release.set()
        assert await task == "connected"
        await asyncio.sleep(0)
        assert a.session_busy() is False
        assert a._session_task is None

        # 冷却期内不重复触发；force 立即新建任务
        assert a.kick_session() is False
        assert a.kick_session(force=True) is True
        second = a._session_task
        assert second is not None
        assert await second == "connected"
        await asyncio.sleep(0)

        # ensure_session 抛异常：收敛成 disabled，回调清理不炸
        async def boom() -> str:
            raise RuntimeError("nope")

        monkeypatch.setattr(a, "ensure_session", boom)
        assert await a._run_session_task() == "disabled"
        monkeypatch.setattr(a, "_last_session_kick", float("-inf"))
        assert a.kick_session() is True
        leaked = a._session_task
        assert leaked is not None
        assert await leaked == "disabled"
        await asyncio.sleep(0)
        assert a._session_task is None

        # 被取消的任务：回调直接返回
        cancelled = asyncio.create_task(asyncio.sleep(10))
        a._session_task = cancelled
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        await asyncio.sleep(0)
        a._on_session_task_done(cancelled)
        assert a._session_task is None

    asyncio.run(scenario())
    assert a.kick_session() is False, "没有 running loop 时不能抛异常"
