"""模块路由的鉴权契约：public=False 的模块，每条路由都必须挂认证依赖。

## 为什么需要它

`ModuleSpec.public` 声明的是"这个模块是否整体免登录/免权限"（如健康检查），
但路由上的 `require(...)` / `ActorDep` / 设备凭证是各模块自己挂的。漏挂不会
报错：接口照常工作，只是匿名也能调——新模块按注释以为 `public=False` 自动受保护，
就会踩空（审查 P3-2）。

这里把契约变成可检查的声明：

- `ModuleSpec.public=True`：整个模块的接口豁免（只应为健康检查这类公开模块）；
- 其余模块的每条路由，依赖树里必须有认证标记（`require` / `ActorDep` /
  标记了 `mark_auth_required` 的混合认证），否则 `route_auth_gaps` 报缺口，
  应用装配自检 `app.py::_check_assembly` 直接拒绝启动；
- 确实需要匿名访问的少量路由（登录、公开分享、一次性验证码页、设备配对申请）
  必须在 `PUBLIC_ROUTES` 里按 `(模块名, 方法, 路径)` 显式登记理由——
  带上模块名，避免别的模块注册同名路径被误豁免。
"""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any, Final

from api.module import ModuleSpec
from api.routing import iter_api_routes

#: 依赖函数上的认证标记（用属性而不是靠函数名猜：闭包/包装器改名后容易静默失效）。
AUTH_REQUIRED_ATTR: Final = "__auth_required__"


def mark_auth_required(dependency: Any) -> Any:
    """给承担认证的依赖打标记（`api.deps` 与混合认证依赖共同使用）。"""
    setattr(dependency, AUTH_REQUIRED_ATTR, True)
    return dependency


def route_requires_auth(route: Any) -> bool:
    """路由的依赖树里是否包含认证依赖（require / ActorDep / 标记过的混合认证）。"""
    stack = [route.dependant]
    while stack:
        dependant = stack.pop()
        call = getattr(dependant, "call", None)
        if getattr(call, AUTH_REQUIRED_ATTR, False) or hasattr(call, "required_permissions"):
            return True
        stack.extend(getattr(dependant, "dependencies", ()) or ())
    return False


#: 显式允许匿名访问的模块路由（键：(模块名, 方法, 路径)，路径不含 api_prefix）。
#: 每条都必须写清"靠什么鉴权/限制"——不接受"暂时不需要"这种理由。
PUBLIC_ROUTES: dict[tuple[str, str, str], str] = {
    ("identity", "POST", "/identity/login"): "登录入口本身用于换取令牌，不可能先带令牌",
    ("identity", "POST", "/identity/refresh"): "用请求体里的刷新令牌换取新访问令牌",
    ("identity", "POST", "/identity/logout"): (
        "退出接口幂等；令牌失效/缺失也允许正常退出（服务内部核销会话）"
    ),
    ("identity", "GET", "/identity/password-policy"): (
        "登录/改密页展示口令策略，匿名只读且不含敏感数据"
    ),
    (
        "teardown",
        "POST",
        "/teardown/capture/devices/requests",
    ): "采集扩展配对申请：尚未拿到设备密钥，按 IP 限流并等管理员批准",
    ("teardown", "GET", "/teardown/shared"): "分享链接公开访问：凭查询参数里的分享 token 校验范围",
    (
        "teardown",
        "GET",
        "/teardown/shared/items/{item_id}",
    ): "分享链接公开访问：凭查询参数里的分享 token 校验范围",
    (
        "teardown",
        "PUT",
        "/teardown/shared/items/{item_id}/classification",
    ): "可写分享链接：凭查询参数里的分享 token 校验范围",
    (
        "model_driver",
        "GET",
        "/model-driver/*/login/code/{token}",
    ): "一次性验证码回填页：凭随机 token 访问，匿名只读",
    (
        "model_driver",
        "POST",
        "/model-driver/*/login/code/{token}",
    ): "一次性验证码回填页提交：凭随机 token 访问，10 分钟过期",
}


def is_public_route(module: str, method: str, path: str) -> bool:
    """该模块路由是否在显式匿名白名单里（路径支持单段通配，不写死供应商名）。"""
    return any(
        module == spec_name
        and method == spec_method
        and fnmatchcase(path, pattern)
        for spec_name, spec_method, pattern in PUBLIC_ROUTES
    )


def route_auth_gaps(specs: Iterable[ModuleSpec]) -> list[str]:
    """返回缺少认证且未显式豁免的模块路由（装配期缺口）。"""
    gaps: list[str] = []
    for spec in specs:
        if spec.public:
            continue
        for route, path in iter_api_routes(spec.router.routes):
            if route_requires_auth(route):
                continue
            for method in sorted(route.methods or ()):
                if is_public_route(spec.name, method, path):
                    continue
                gaps.append(f"{spec.name}: {method} {path}")
    return gaps
