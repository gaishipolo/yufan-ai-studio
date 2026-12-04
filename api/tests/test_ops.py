"""运维端点 `/metrics` 的凭据判定。

token 只从 `Authorization: Bearer` 取，比较时两侧都编成字节 ——
`secrets.compare_digest` 对非 ASCII 的 str 抛 `TypeError`（不是返回 False），
于是一个乱码的 Authorization 头会把未认证端点变成 500 + 一条 error 级 traceback。
方向是失败关闭（403），不该是 500。
"""

from __future__ import annotations

from starlette.requests import Request

from api.ops import _authorized
from core.config import settings


def _request(header: str | None) -> Request:
    headers = [(b"authorization", header.encode("utf-8"))] if header else []
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/metrics",
            "headers": headers,
            "client": ("127.0.0.1", 12345),
        }
    )


def _prod_with_token(monkeypatch: object) -> None:
    monkeypatch.setattr(settings, "metrics_token", "expected-token")  # type: ignore[attr-defined]
    monkeypatch.setattr(settings, "app_env", "prod")  # type: ignore[attr-defined]


def test_non_ascii_bearer_is_rejected_without_crashing(monkeypatch: object) -> None:
    _prod_with_token(monkeypatch)
    assert _authorized(_request("Bearer é")) is False


def test_correct_bearer_is_accepted(monkeypatch: object) -> None:
    _prod_with_token(monkeypatch)
    assert _authorized(_request("Bearer expected-token")) is True


def test_missing_header_is_rejected(monkeypatch: object) -> None:
    _prod_with_token(monkeypatch)
    assert _authorized(_request(None)) is False
