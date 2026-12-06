"""登录、请求头与命名后缀的共享小工具。

**为什么不放进 `conftest.py`**：这些是「造请求头」的动作，不是夹具 —— 每个用例
自己决定要不要登录、登录成谁。放进全局夹具会让「这个用例为什么需要它」更难回答
一次（`conftest.py` 里每多一样东西，依赖关系就多一层）。

**为什么要有这一份**：登录、拿管理员请求头、生成唯一后缀这三件事，之前在十几个
测试文件里各写一遍（`_login` / `_admin` / `_suffix` / `_headers`）。抄一遍就多一
处可能漂移的地方 —— 比如后缀长度一个文件写 6 位、另一个写 8 位，造出来的角色码
就不一样长；更糟的是有人只改了一半，于是两个文件对「管理员是谁」的假设开始不一
致，而**谁也看不出来**。

放这里而不是 `library_support.py`：那个模块是资产库专用的（造资产、造草稿），
identity / image 的用例去 import 它属于层级倒挂。
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

IDENTITY = "/api/v1/identity"

#: 演示环境里的超管账号（种子数据中的那一个）。
ADMIN = ("admin", "admin@12345")


def suffix() -> str:
    """给角色 / 用户名 / 组名加一段唯一后缀：测试库是 session 级共享的。"""
    return uuid.uuid4().hex[:8]


def login(client: TestClient, username: str, password: str) -> dict[str, str]:
    """登录并返回可直接当请求头用的字典。"""
    response = client.post(
        f"{IDENTITY}/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def admin_headers(client: TestClient) -> dict[str, str]:
    """超管的请求头。"""
    return login(client, *ADMIN)


__all__ = ["ADMIN", "IDENTITY", "admin_headers", "login", "suffix"]
