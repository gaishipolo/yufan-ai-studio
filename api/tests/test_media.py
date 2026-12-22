"""同源媒体代理：/api/v1/media/{key}?token=... 的签名校验、Range 与地址切换。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core.config import settings
from infra import get_storage
from infra.storage import static_token
from infra.storage.media_url import browser_media_url
from infra.storage.static_token import issue_static_token

KEY = "teardown/covers/media-proxy-test.jpg"
BODY = b"\xff\xd8\xff\xe0" + b"0123456789" + b"\xff\xd9"


def _seed() -> None:
    asyncio.run(get_storage().put(KEY, BODY, "image/jpeg"))


def _drop() -> None:
    asyncio.run(get_storage().delete(KEY))


def test_media_route_serves_signed_bytes(client: TestClient, api: str) -> None:
    _seed()
    try:
        token = issue_static_token(KEY, 60)
        resp = client.get(f"{api}/media/{KEY}", params={"token": token})
        assert resp.status_code == 200
        assert resp.content == BODY
        assert resp.headers["content-type"] == "image/jpeg"
        assert resp.headers["accept-ranges"] == "bytes"
    finally:
        _drop()


def test_media_route_supports_range(client: TestClient, api: str) -> None:
    _seed()
    try:
        token = issue_static_token(KEY, 60)
        part = client.get(
            f"{api}/media/{KEY}", params={"token": token}, headers={"Range": "bytes=2-5"}
        )
        assert part.status_code == 206
        assert part.content == BODY[2:6]
        assert part.headers["content-range"] == f"bytes 2-5/{len(BODY)}"
        assert part.headers["content-length"] == "4"

        tail = client.get(
            f"{api}/media/{KEY}", params={"token": token}, headers={"Range": "bytes=-3"}
        )
        assert tail.status_code == 206
        assert tail.content == BODY[-3:]

        open_ended = client.get(
            f"{api}/media/{KEY}", params={"token": token}, headers={"Range": "bytes=5-"}
        )
        assert open_ended.status_code == 206
        assert open_ended.content == BODY[5:]

        bad = client.get(
            f"{api}/media/{KEY}", params={"token": token}, headers={"Range": "bytes=999-"}
        )
        assert bad.status_code == 416
        assert bad.headers["content-range"] == f"bytes */{len(BODY)}"
    finally:
        _drop()


def test_media_route_rejects_bad_or_expired_token(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()
    try:
        assert client.get(f"{api}/media/{KEY}").status_code == 401
        token = issue_static_token(KEY, 60)
        tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
        assert client.get(f"{api}/media/{KEY}", params={"token": tampered}).status_code == 401
        other = issue_static_token("teardown/covers/other.jpg", 60)
        assert client.get(f"{api}/media/{KEY}", params={"token": other}).status_code == 401
        # 过期的签名（把校验时钟往后拨一小时）
        later = SimpleNamespace(time=lambda: time.time() + 3600)
        monkeypatch.setattr(static_token, "time", later)
        assert client.get(f"{api}/media/{KEY}", params={"token": token}).status_code == 401
    finally:
        _drop()


def test_media_route_missing_object_is_404(client: TestClient, api: str) -> None:
    key = "teardown/covers/no-such-file.jpg"
    token = issue_static_token(key, 60)
    resp = client.get(f"{api}/media/{key}", params={"token": token})
    assert resp.status_code == 404


def test_browser_media_url_switches_with_flag(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()
    try:
        monkeypatch.setattr(settings, "storage_media_proxy", False)
        plain = asyncio.run(browser_media_url(KEY, expires_in=60))
        assert plain.startswith("/static/")
        assert "token=" in plain

        monkeypatch.setattr(settings, "storage_media_proxy", True)
        proxied = asyncio.run(browser_media_url(KEY, expires_in=60))
        assert proxied.startswith(f"{settings.api_prefix}/media/{KEY}?token=")
        resp = client.get(proxied)
        assert resp.status_code == 200
        assert resp.content == BODY
    finally:
        _drop()


def test_browser_media_url_empty_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "storage_media_proxy", True)
    assert asyncio.run(browser_media_url("")) == ""


def test_browser_media_url_is_stable_within_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    """同一个 30 分钟桶内反复取地址必须完全相同（前端轮询不能把封面重下一遍）。"""
    from infra.storage import media_url

    monkeypatch.setattr(settings, "storage_media_proxy", True)
    clock = [1_790_000_000]
    monkeypatch.setattr(media_url.time, "time", lambda: clock[0])
    first = asyncio.run(browser_media_url(KEY, expires_in=60))
    clock[0] += 3
    second = asyncio.run(browser_media_url(KEY, expires_in=60))
    assert first == second

    # 跨过 30 分钟桶边界才换新地址，且新 token 仍然有效
    clock[0] += 1800
    third = asyncio.run(browser_media_url(KEY, expires_in=60))
    assert third != first
    from infra.storage.static_token import verify_static_token

    token = third.split("token=")[1]
    assert verify_static_token(KEY, token)
