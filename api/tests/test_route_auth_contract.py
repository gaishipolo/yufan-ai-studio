"""模块路由鉴权契约：public=False 的模块不允许漏挂认证依赖（审查 P3-2）。"""

from __future__ import annotations

from fnmatch import fnmatchcase

from fastapi import APIRouter, Depends

from api.deps import mark_auth_required, require
from api.discovery import active_modules
from api.module import ModuleSpec
from api.route_auth_policy import (
    PUBLIC_ROUTES,
    is_public_route,
    route_auth_gaps,
    route_requires_auth,
)
from api.routing import iter_api_routes


def _spec(router: APIRouter, *, public: bool = False) -> ModuleSpec:
    return ModuleSpec(name="demo", router=router, tags=["demo"], public=public)


def test_unprotected_route_in_non_public_module_is_a_gap() -> None:
    router = APIRouter()

    @router.get("/leak")
    async def leak() -> dict[str, str]:
        return {}

    assert route_auth_gaps([_spec(router)]) == ["demo: GET /leak"]


def test_public_module_and_marked_auth_routes_are_exempt() -> None:
    public_router = APIRouter()

    @public_router.get("/health")
    async def health() -> dict[str, str]:
        return {}

    assert route_auth_gaps([_spec(public_router, public=True)]) == []

    protected_router = APIRouter()

    async def device_auth() -> None:
        return None

    mark_auth_required(device_auth)

    @protected_router.get("/device", dependencies=[Depends(device_auth)])
    async def device() -> dict[str, str]:
        return {}

    @protected_router.post("/write", dependencies=[Depends(require("demo:write"))])
    async def write() -> dict[str, str]:
        return {}

    assert route_auth_gaps([_spec(protected_router)]) == []


def test_real_modules_only_leave_declared_public_routes_unprotected(client) -> None:
    specs = active_modules()
    assert route_auth_gaps(specs) == []
    actual: set[str] = set()
    for spec in specs:
        if spec.public:
            continue
        for route, path in iter_api_routes(spec.router.routes):
            if route_requires_auth(route):
                continue
            for method in sorted(route.methods or ()):
                actual.add((spec.name, method, path))
                assert is_public_route(spec.name, method, path)
    matched: set[tuple[str, str, str]] = set()
    for module, method, pattern in PUBLIC_ROUTES:
        for actual_module, actual_method, actual_path in actual:
            if (
                module == actual_module
                and method == actual_method
                and fnmatchcase(actual_path, pattern)
            ):
                matched.add((module, method, pattern))
    assert matched == set(PUBLIC_ROUTES), (
        f"白名单里有没匹配到任何路由的失效条目：{sorted(set(PUBLIC_ROUTES) - matched)}"
    )
    assert all(reason.strip() for reason in PUBLIC_ROUTES.values())


def test_public_route_exemption_is_scoped_to_its_module() -> None:
    """同名路径在别的模块里不能被白名单误豁免。"""
    router = APIRouter()

    @router.post("/identity/login")
    async def leak() -> dict[str, str]:
        return {}

    assert route_auth_gaps([_spec(router)]) == ["demo: POST /identity/login"]
