"""调用 AI 工作台（云端 ECS）的 HTTP 接口：把拆解复刻提示词存成模板草稿。

AI 工作台与创意拆解是**分开部署的两台服务器**（工作台在云端、独立数据库与
JWT 密钥），所以不能转发创意端登录态，也不共享进程。按 docs/TEMPLATE_PACKAGING_API.md：

1. `POST {base}/api/v1/identity/login`：用当前用户在「个人资料」里配的工作台
   账号 / 密码换 accessToken；
2. `POST {base}/api/v1/template-specs`：带 Bearer 建模板草稿（TemplateSpecOut）。

模板归属这个工作台账号（谁登录上的就是谁）。失败抛 `WorkbenchError`，由业务层
翻译成对用户可读的提示。
"""

from __future__ import annotations

from typing import Any

import httpx

DEFAULT_TIMEOUT_SEC = 20.0


class WorkbenchError(RuntimeError):
    """调用 AI 工作台失败。stage=login|save|network；网络错误 status_code=0。"""

    def __init__(self, message: str, *, stage: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.message = message
        self.stage = stage
        self.status_code = status_code


def normalize_base_url(value: str) -> str:
    """工作台服务根地址：去首尾空白与末尾斜杠；容错去掉误填的 /api/v1 后缀。"""
    text = (value or "").strip().rstrip("/")
    if text.lower().endswith("/api/v1"):
        text = text[: -len("/api/v1")].rstrip("/")
    return text


def _client() -> httpx.AsyncClient:
    """出站客户端工厂（测试里替换成 ASGI / Mock 传输）。内网地址不走环境代理。"""
    return httpx.AsyncClient(timeout=httpx.Timeout(DEFAULT_TIMEOUT_SEC), trust_env=False)


def _envelope_message(response: httpx.Response, fallback: str) -> str:
    try:
        body = response.json()
    except ValueError:
        return fallback
    if isinstance(body, dict):
        message = str(body.get("message") or "").strip()
        if message:
            return message
    return fallback


async def create_template_draft(
    *, base_url: str, username: str, password: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """登录 AI 工作台并保存模板草稿，返回工作台返回的 TemplateSpecOut（dict）。"""
    root = normalize_base_url(base_url)
    if not root:
        raise WorkbenchError("还没有配置 AI 工作台地址", stage="network")

    async with _client() as client:
        try:
            login = await client.post(
                root + "/api/v1/identity/login",
                json={"username": username, "password": password},
                headers={"Content-Type": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise WorkbenchError("连接 AI 工作台失败：" + str(exc), stage="network") from exc
        if login.status_code != 200:
            raise WorkbenchError(
                _envelope_message(login, "登录失败"),
                stage="login",
                status_code=login.status_code,
            )
        try:
            login_body = login.json()
        except ValueError as exc:
            raise WorkbenchError(
                "AI 工作台登录返回不是 JSON", stage="login", status_code=login.status_code
            ) from exc
        login_data = login_body.get("data") if isinstance(login_body, dict) else None
        token = str(login_data.get("accessToken") or "") if isinstance(login_data, dict) else ""
        if not token:
            raise WorkbenchError(
                "AI 工作台登录返回缺少 accessToken",
                stage="login",
                status_code=login.status_code,
            )

        try:
            saved = await client.post(
                root + "/api/v1/template-specs",
                json=payload,
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
            )
        except httpx.HTTPError as exc:
            raise WorkbenchError("连接 AI 工作台失败：" + str(exc), stage="network") from exc
        if saved.status_code not in (200, 201):
            raise WorkbenchError(
                _envelope_message(saved, "保存模板失败"),
                stage="save",
                status_code=saved.status_code,
            )
        try:
            saved_body = saved.json()
        except ValueError as exc:
            raise WorkbenchError(
                "AI 工作台返回不是 JSON", stage="save", status_code=saved.status_code
            ) from exc
        result = saved_body.get("data") if isinstance(saved_body, dict) else None
        if not isinstance(result, dict) or not str(result.get("key") or "").strip():
            raise WorkbenchError(
                "AI 工作台返回缺少模板 key", stage="save", status_code=saved.status_code
            )
        return result
