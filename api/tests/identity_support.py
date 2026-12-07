"""测试里造账号时用的共用小工具。

## 为什么需要 `with_pages`

权限点分成「页面」与「接口」两层之后，服务端会做**页面门控**：
接口权限只有在「至少一个声明它的页面被授予」时才有效。
于是测试里造出来的账号如果只授接口码、不授页面码，
所有接口都会 403 —— 断言拿到的是 None，错误信息变成
`TypeError: 'NoneType' object is not subscriptable`，完全看不出真因。

`with_pages()` 按后端目录把「这个接口码属于哪些页面」补上，
与生产环境那次一次性迁移（`migrate_roles_to_pages`）是同一个语义：
**保持升级前的可用性**。

页面门控本身由 `tests/test_pages.py` 专门测 —— 那里要的就是「不给页面就 403」。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

from auth_support import login
from fastapi.testclient import TestClient

#: identity 接口前缀。与 test_identity_api.py 里的 `API` 同值，但那份是模块级
#: 私有常量 —— 共享层不能反过来 import 用例文件，所以这里自己写一份。
IDENTITY_API = "/api/v1/identity"


def with_pages(permissions: Iterable[str]) -> list[str]:
    """接口码自动补上它所属的页面码。"""
    from api.discovery import discover_modules
    from core.pages import page_catalog

    if not page_catalog.codes():  # pragma: no cover - 装配早于夹具使用时才会走到
        discover_modules()
    codes = list(permissions)
    if "*" in codes:
        return codes
    pages: set[str] = set()
    for code in codes:
        pages.update(page_catalog.pages_for(code))
    return sorted(set(codes) | pages)


# --------------------------------------------------------------------------- #
# 造「专属角色 + 用户」
# --------------------------------------------------------------------------- #
# 这两个原先住在 test_identity_api.py 里，被 test_identity_layers_api.py 跨文件
# import 私有符号。搬到共享层是因为它们本来就是「造账号」的通用动作 ——
# 留在用例文件里，下一个要用的人只能再去 import 一个下划线开头的私有名字。


def make_role(client: TestClient, admin: dict[str, str], code: str, perms: list[str]) -> dict:
    """建一个专属角色，返回角色行。

    页面门控（core.pages）：identity 的接口只有在「用户与权限」这一页被授予时
    才有效。测试里造的是「只授接口、不授页面」的账号，直接加权限会被门控关掉，
    于是所有断言都会变成「一上来就 403」——那不是这些用例要测的东西。
    门控本身由 tests/test_pages.py 专门测。
    """
    perms = list(perms)
    if "*" not in perms and any(code.startswith("identity:") for code in perms):
        perms.append("page:user-access")
    resp = client.post(
        f"{IDENTITY_API}/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def make_user(
    client: TestClient, admin: dict[str, str], code: str, perms: list[str]
) -> tuple[dict, dict[str, str], dict]:
    """建「专属角色 + 用户」并登录，返回 (用户, 请求头, 角色)。"""
    role = make_role(client, admin, code, perms)
    resp = client.post(
        f"{IDENTITY_API}/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role["id"]],
        },
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    user = resp.json()["data"]
    return user, login(client, code, "pass-12345"), role


# --------------------------------------------------------------------------- #
# 造「用户 + 专属角色 + 权限」并登录
# --------------------------------------------------------------------------- #
# 原先住在 test_task_api.py 里，被 test_task_feed.py 跨文件 import 私有符号。
# 连着 TEST_PASSWORD 一起搬：口令是「造出来的这个账号」的一部分，拆开搬就
# 会剩下一个孤零零的常量在用例文件里。

TEST_PASSWORD = "test-pass-123"


def provision(sub: str, name: str, permissions: tuple[str, ...]) -> None:
    """给测试主体造一个真实的「用户 + 专属角色 + 权限」组合。

    接入主体解析器之后，权限以数据库为准，自签令牌只会拿到 401，
    所以这里必须走真实数据；顺带让这些用例真的覆盖「角色 → 权限」展开。
    固定 id（`u_002` 之类）是为了让 `authorId` 断言有意义。
    """
    from core.security import hash_password
    from db.session import get_session_factory
    from modules.identity.models import Role, User
    from modules.identity.service import IdentityService

    async def run() -> None:
        async with get_session_factory()() as session:
            service = IdentityService(session)
            code = f"test-{sub}"
            role = await service.roles.get_by_code(code)
            if role is None:
                role = Role(code=code, name=code, is_builtin=False, sort_order=999)
                session.add(role)
                await session.flush()
            await service.roles.set_permissions(role.id, with_pages(permissions))

            user = await service.users.get(sub)
            if user is None:
                user = User(
                    id=sub,
                    username=sub,
                    password_hash=hash_password(TEST_PASSWORD),
                    display_name=name or sub,
                    is_active=True,
                )
                session.add(user)
                await session.flush()
            else:  # 同名主体被多个用例复用时复位状态
                user.display_name = name or sub
                user.is_active = True
                user.password_hash = hash_password(TEST_PASSWORD)
            await service.users.set_roles(user.id, [role.id])
            await session.commit()

    asyncio.run(run())


def bearer(
    client: TestClient,
    sub: str,
    name: str = "",
    permissions: tuple[str, ...] | list[str] = ("*",),
) -> dict[str, str]:
    """造账号并登录，返回 Authorization 头。"""
    provision(sub, name, tuple(permissions))
    resp = client.post(
        f"{IDENTITY_API}/login",
        json={"username": sub, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['accessToken']}"}


__all__ = ["bearer", "make_role", "make_user", "provision", "with_pages"]
