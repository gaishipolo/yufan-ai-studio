"""通用依赖：数据库会话、分页、当前操作者、基础设施、权限。

各业务模块的 service 依赖在自己的 `dependencies.py` 里组装，
这里只提供与业务无关的横切依赖。

权限用法（不需要改本文件）：

    from api.deps import require

    @router.post("/voices")
    async def create_voice(
        payload: CreateVoiceIn,
        actor: CurrentUser = Depends(require("voice:create")),
    ): ...
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from api.authn import resolve_principal
from api.ratelimit_policy import mark_rate_limited
from api.route_auth_policy import mark_auth_required
from core.config import settings
from core.context import CurrentUser, set_current_user
from core.exceptions import Forbidden, RateLimited, Unauthorized
from core.net import client_ip
from core.ratelimit import (
    get_rate_limiter,
    register_scope,
    resolve_budget,
    retry_after_seconds,
)
from core.response import PageParams
from core.security import user_from_token
from db.session import get_session
from infra import get_image_provider, get_queue, get_storage, get_video_provider
from infra.ai.base import ModelProvider
from infra.queue.base import JobQueue
from infra.storage.base import ObjectStorage

# ---------- 数据 ----------
SessionDep = Annotated[AsyncSession, Depends(get_session)]
PageDep = Annotated[PageParams, Depends()]

# ---------- 基础设施（面向协议注入）----------
StorageDep = Annotated[ObjectStorage, Depends(get_storage)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
VideoProviderDep = Annotated[ModelProvider, Depends(get_video_provider)]
ImageProviderDep = Annotated[ModelProvider, Depends(get_image_provider)]

# ---------- 身份 ----------
# 演示账号持有超级权限，本地联调不需要造角色数据。
#
# id 必须与 `settings.demo_user_id` **同源**：`app seed` 按那个 id 种演示数据
# （`SeedContext.demo_user_id` 也是从同一份配置算的）。这里写死 `"u_001"` 的话，
# 改了 `DEMO_USER_ID` 之后，匿名请求拿到的是一个库里不存在的身份：
# 接口全部照常返回 200，只是每张列表都空、每个详情都 404——
# 看起来像「数据没种上」，而实际是两个人不是同一个人。
def demo_user() -> CurrentUser:
    """匿名回退用的合成主体。"""
    return CurrentUser(
        id=settings.demo_user_id,
        name=settings.demo_user_name,
        roles=("admin",),
        permissions=frozenset({"*"}),
    )

# 用 HTTPBearer 而不是裸 Header 解析：FastAPI 会据此在 OpenAPI 里生成
# `securitySchemes`，并**自动**给所有依赖 get_actor 的接口标上「需要令牌」。
# login / health 不依赖 get_actor，因此不会被误标 —— 不需要维护白名单。
# auto_error=False：缺令牌时由本函数决定（非生产环境回退演示账号，生产回 401）。
BEARER_SCHEME = HTTPBearer(
    auto_error=False,
    scheme_name="bearerAuth",
    description="登录接口返回的 accessToken，请求头填 `Authorization: Bearer <token>`",
)


async def get_actor(
    request: Request,
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER_SCHEME)] = None,
) -> CurrentUser:
    """解析当前操作者。

    令牌只提供**身份**（`sub`），权限由 `resolve_principal` 决定：
    身份模块注册了解析器就以数据库为准（停用即失效、改角色立即生效），
    没有解析器时退化为「令牌里的权限即权威」（与改造前行为一致）。

    未登录时仅非生产环境回退到演示账号——演示账号不走解析器，
    它是本地联调用的合成主体，不该受真实数据影响（否则停用 u_001 会让本地开发登不进去）。
    """
    if credentials is not None:
        claimed = user_from_token(credentials.credentials)
        user = await resolve_principal(claimed, session)
        if user is None:
            # 令牌本身没坏，坏的是它指向的账号（停用 / 被删 / 改过密码）：
            # 必须回 401 让前端重新登录
            raise Unauthorized("登录状态已失效，请重新登录")
        set_current_user(user)
        request.state.user = user
        return user

    if settings.anonymous_allowed:
        actor = demo_user()
        set_current_user(actor)
        request.state.user = actor
        return actor

    raise Unauthorized("请先登录")


mark_auth_required(get_actor)
ActorDep = Annotated[CurrentUser, Depends(get_actor)]


# ---------- 权限 ----------
def require(
    *codes: str,
    mode: Literal["all", "any"] = "all",
    product_optional: bool = False,
) -> Callable[..., Awaitable[CurrentUser]]:
    """权限依赖工厂。

        actor: CurrentUser = Depends(require("task:create"))
        actor: CurrentUser = Depends(require("billing:read", "billing:write", mode="any"))

    权限码由模块自己在 `ModuleSpec.permissions` 声明，使用前无需在核心登记。
    """
    if not codes:
        raise ValueError("require() 至少需要一个权限码")

    async def dependency(actor: ActorDep) -> CurrentUser:
        granted = actor.has_all(codes) if mode == "all" else actor.has_any(codes)
        if not granted:
            raise Forbidden(f"缺少权限: {' + '.join(codes)}")
        return actor

    dependency.__name__ = f"require_{'_'.join(c.replace(':', '_') for c in codes)}"
    # 启动期核对用：`create_app()` 收集所有路由上的这个标记，核对每个码都有人
    # 声明过（`api/assembly.py::permission_gaps`）。拼错一个字母时，超管（`*`）
    # 一切正常、别人永远 403，而启动/doctor/契约/既有测试全不报错——所以必须
    # 在启动期拦。顺带覆盖 AST 守卫扫不到的情况（码从常量拼出来而不是字面量）。
    dependency.required_permissions = codes  # type: ignore[attr-defined]
    # 权限码属于另一个产品的模块（如公共模型驱动里的接口用了工作台 task 模块的权限）：
    # 单产品装配时本产品没有声明它，_check_assembly 只告警；全量装配仍然必须有人声明。
    dependency.product_optional_permissions = product_optional  # type: ignore[attr-defined]
    mark_auth_required(dependency)
    return dependency


# ---------- 限流 ----------
def rate_limit(
    scope: str,
    *,
    limit: int,
    window: float = 60.0,
    cost: int = 1,
) -> Callable[..., Awaitable[None]]:
    """限流依赖工厂。与 `require()` 同一类东西：横切在路由上的「闸门」。

        @router.post("")
        async def create(..., _: None = Depends(rate_limit("task.create", limit=30))): ...

    - `scope` 是**动作**（`task.create`），`limit` 是窗口内允许的次数，`cost`
      让「一次请求算几次」可配（上传大文件算 5 次是常见做法）。
    - `limit` 是**基线**：`RATE_LIMIT_OVERRIDES` 按 scope 改，`RATE_LIMIT_SCALE`
      整体缩放（`0` = 全关）。见 `core/ratelimit.py` 的「额度」一节。
    - 计数主体是**当前登录用户**；未登录走不到这里（依赖了 `ActorDep`），
      因为本项目所有业务接口都要求身份。纯匿名接口要按 IP 限流时，
      应该写 `Depends(rate_limit_by_ip(...))` 那种变体，不要放松这里的语义。
    - 超出额度抛 429（`RateLimited`），`details.retryAfter` 是建议重试秒数，
      前端据此倒计时；**不设 `Retry-After` 头**，因为响应封套才是本项目的契约。
    """
    if not scope:
        raise ValueError("rate_limit() 需要 scope")
    if ":" in scope:
        # 在 import 期就炸：等第一次请求才由 `hit()` 抛，等于把一个笔误拖到线上
        raise ValueError(f"限流 scope 不能包含冒号：{scope!r}")
    # 记下代码里真实存在的 scope，供 `RATE_LIMIT_OVERRIDES` 对账
    register_scope(scope)
    if limit <= 0:
        # 显式关闭：返回一个空依赖，比在路由里写 `if settings.xxx` 干净。
        # 仍然打标记：额度 0 是「声明过的决定」，不是「忘了挂」——
        # `api/ratelimit_policy.py` 的守卫只看标记在不在。
        async def _noop() -> None:
            return None

        return mark_rate_limited(_noop, scope)

    async def dependency(request: Request, actor: ActorDep) -> None:
        if not settings.rate_limit_enabled:
            return
        budget = resolve_budget(scope, limit=limit, window=window, cost=cost)
        if budget.disabled:
            # `RATE_LIMIT_SCALE=0` 或覆盖成 0：整体关闸时不能有接口从覆盖里漏出来
            return
        decision = await get_rate_limiter().hit(
            actor.id or client_ip(request),
            scope=scope,
            limit=budget.limit,
            window=budget.window,
            cost=budget.cost,
        )
        if not decision.allowed:
            raise RateLimited(
                f"操作过于频繁，请 {retry_after_seconds(decision)} 秒后再试",
                details={
                    "scope": scope,
                    "limit": decision.limit,
                    "retryAfter": retry_after_seconds(decision),
                },
            )

    dependency.__name__ = f"rate_limit_{scope.replace(':', '_').replace('.', '_')}"
    # 标记给 `api/ratelimit_policy.py` 的守卫读：写路由要么挂了这个依赖，
    # 要么在豁免表里写理由，两者都没有就是漏挂。
    return mark_rate_limited(dependency, scope)


def _rate_limited(scope: str, decision: object) -> RateLimited:
    wait = retry_after_seconds(decision)  # type: ignore[arg-type]
    return RateLimited(
        f"操作过于频繁，请 {wait} 秒后再试",
        details={
            "scope": scope,
            "limit": getattr(decision, "limit", 0),
            "retryAfter": wait,
        },
    )


def rate_limit_by_ip(
    scope: str, *, limit: int, window: float = 60.0, cost: int = 1
) -> Callable[..., Awaitable[None]]:
    """按客户端 IP 限流的匿名接口版本（登录态接口继续用 rate_limit）。"""
    if not scope or ":" in scope:
        raise ValueError(f"限流 scope 不合法：{scope!r}")
    register_scope(scope)

    async def dependency(request: Request) -> None:
        if not settings.rate_limit_enabled:
            return
        budget = resolve_budget(scope, limit=limit, window=window, cost=cost)
        if budget.disabled:
            return
        decision = await get_rate_limiter().hit(
            client_ip(request) or "unknown",
            scope=scope,
            limit=budget.limit,
            window=budget.window,
            cost=budget.cost,
        )
        if not decision.allowed:
            raise _rate_limited(scope, decision)

    dependency.__name__ = f"rate_limit_ip_{scope.replace('.', '_')}"
    return mark_rate_limited(dependency, scope)


def rate_limit_by_subject(
    scope: str,
    subject: Callable[[HTTPAuthorizationCredentials | None], Awaitable[str] | str],
    *,
    limit: int,
    window: float = 60.0,
    cost: int = 1,
) -> Callable[..., Awaitable[None]]:
    """按自定义主体（如设备凭证指纹）限流；无法取得主体时回落到客户端 IP。

    供不依赖用户 JWT 的接口使用（例如浏览器扩展的设备凭证）；同样带限流标记，
    会被写路由策略守卫识别为「已声明限流」。
    """
    if not scope or ":" in scope:
        raise ValueError(f"限流 scope 不合法：{scope!r}")
    register_scope(scope)

    async def dependency(
        request: Request,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(BEARER_SCHEME)
        ] = None,
    ) -> None:
        if not settings.rate_limit_enabled:
            return
        budget = resolve_budget(scope, limit=limit, window=window, cost=cost)
        if budget.disabled:
            return
        key = subject(credentials)
        if inspect.isawaitable(key):
            key = await key
        decision = await get_rate_limiter().hit(
            str(key or client_ip(request) or "unknown"),
            scope=scope,
            limit=budget.limit,
            window=budget.window,
            cost=budget.cost,
        )
        if not decision.allowed:
            raise _rate_limited(scope, decision)

    dependency.__name__ = f"rate_limit_subject_{scope.replace('.', '_')}"
    return mark_rate_limited(dependency, scope)


# 这里曾经有 `require_role()` / `AdminDep`：按角色名判定。
# 身份模块把角色展开成权限码之后，它们既没有调用方也没有测试，
# 留着只会让人以为「写死角色名」是允许的（R4-08）。
