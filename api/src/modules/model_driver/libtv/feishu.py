"""飞书自建应用通知：发文本 / 上传图片并发图片消息。

配置走运行时配置（运维页「飞书通知」组）：
FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_RECEIVE_ID / FEISHU_RECEIVE_ID_TYPE。
失败抛 RuntimeError（消息不含密钥）；调用方决定记日志还是回报给用户。
"""

from __future__ import annotations

import json
import time

import httpx

from core.logging import get_logger
from infra.runtime_settings.resolve import get_resolver

logger = get_logger(__name__)

_BASE = "https://open.feishu.cn/open-apis"
# app_id -> (tenant_access_token, expires_at)
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}


def _cfg(key: str, default: str = "") -> str:
    return get_resolver().effective(key, default)[0].strip()


def configured() -> bool:
    return bool(_cfg("FEISHU_APP_ID") and _cfg("FEISHU_APP_SECRET") and _cfg("FEISHU_RECEIVE_ID"))


async def _tenant_token(client: httpx.AsyncClient) -> str:
    app_id = _cfg("FEISHU_APP_ID")
    secret = _cfg("FEISHU_APP_SECRET")
    if not app_id or not secret:
        raise RuntimeError("飞书未配置：请在运维页「飞书通知」填写 App ID 与 App Secret")
    cached = _TOKEN_CACHE.get(app_id)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    resp = await client.post(
        f"{_BASE}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": secret},
    )
    data = resp.json()
    token = data.get("tenant_access_token")
    if data.get("code") != 0 or not token:
        raise RuntimeError(f"飞书获取 tenant_access_token 失败（code={data.get('code')}）")
    expire = float(data.get("expire") or 7200)
    _TOKEN_CACHE[app_id] = (str(token), time.time() + expire)
    return str(token)


async def _receive_target() -> tuple[str, str]:
    receive_id = _cfg("FEISHU_RECEIVE_ID")
    if not receive_id:
        raise RuntimeError("飞书未配置：请在运维页「飞书通知」填写 FEISHU_RECEIVE_ID")
    kind = _cfg("FEISHU_RECEIVE_ID_TYPE", "open_id") or "open_id"
    if kind not in {"open_id", "chat_id"}:
        kind = "open_id"
    return receive_id, kind


async def send_text(text: str) -> None:
    receive_id, kind = await _receive_target()
    async with httpx.AsyncClient(timeout=15) as client:
        token = await _tenant_token(client)
        resp = await client.post(
            f"{_BASE}/im/v1/messages",
            params={"receive_id_type": kind},
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": receive_id,
                "msg_type": "text",
                "content": json.dumps({"text": text}, ensure_ascii=False),
            },
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"飞书发送文本失败（code={data.get('code')}）")


async def send_image(png: bytes, *, caption: str = "") -> None:
    """上传 PNG 发图片消息；caption 非空时紧跟着补一条文本。"""
    receive_id, kind = await _receive_target()
    async with httpx.AsyncClient(timeout=30) as client:
        token = await _tenant_token(client)
        uploaded = await client.post(
            f"{_BASE}/im/v1/images",
            headers={"Authorization": f"Bearer {token}"},
            data={"image_type": "message"},
            files={"image": ("login.png", png, "image/png")},
        )
        data = uploaded.json()
        image_key = (data.get("data") or {}).get("image_key")
        if data.get("code") != 0 or not image_key:
            raise RuntimeError(f"飞书上传图片失败（code={data.get('code')}）")
        sent = await client.post(
            f"{_BASE}/im/v1/messages",
            params={"receive_id_type": kind},
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": receive_id,
                "msg_type": "image",
                "content": json.dumps({"image_key": image_key}),
            },
        )
        sent_data = sent.json()
        if sent_data.get("code") != 0:
            raise RuntimeError(f"飞书发送图片失败（code={sent_data.get('code')}）")
        if caption:
            await send_text(caption)
