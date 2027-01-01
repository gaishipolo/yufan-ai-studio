"""创意权限目录共享：云端工作台也能声明/门控/配置创意权限，创意服只信任云端权限。"""

from __future__ import annotations

import pytest


def _discover_for(monkeypatch: pytest.MonkeyPatch, product: str) -> None:
    from api.discovery import discover_modules, reset_discovery_cache
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "app_products", product)
    reset_discovery_cache()
    discover_modules()


def test_catalog_only_creative_access_declares_pages_and_role_defaults() -> None:
    from api.discovery import discover_modules
    from core.pages import page_catalog
    from core.permissions import builtin_role_extras, catalog

    discover_modules()
    spec = next(item for item in discover_modules() if item.name == "creative_access")
    assert spec.catalog_only is True
    assert spec.permission_codes() == frozenset()
    assert spec.router.routes == []

    declared = {item.code for item in spec.catalog_permissions}
    assert {"mixcut:asset:classify", "mixcut:review", "teardown:analyze", "yyt:read"} <= declared
    assert declared <= set(catalog.codes())
    assert {"page:mixcut-assets", "page:teardown-library", "page:yyt-analytics"} <= set(
        page_catalog.codes()
    )
    assert page_catalog.pages_for("mixcut:order:read") == (
        "page:mixcut-review",
        "page:mixcut-tasks",
    )

    # 代码默认只包含创意模块原先声明过的 teardown / yyt；付费/审片类混剪权限不写成默认
    extras = builtin_role_extras()
    editor = set(extras.get("editor", ()))
    viewer = set(extras.get("viewer", ()))
    assert {"teardown:read", "teardown:analyze", "page:yyt-analytics"} <= editor
    assert {"teardown:read", "page:yyt-reports"} <= viewer
    assert not any(code.startswith("mixcut:") or code.startswith("page:mixcut-") for code in editor)
    assert not any(code.startswith("mixcut:") for code in viewer)


def test_workbench_product_can_configure_creative_permissions_without_creative_modules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.pages import page_catalog
    from core.permissions import catalog

    try:
        _discover_for(monkeypatch, "workbench")
        from api.discovery import discover_modules

        names = {item.name for item in discover_modules()}
        assert "creative_access" in names
        assert "mixcut" not in names and "teardown" not in names and "yyt" not in names
        assert {"mixcut:asset:classify", "teardown:analyze", "yyt:read"} <= set(catalog.codes())
        assert page_catalog.get("page:mixcut-tasks") is not None
        teardown_pages = page_catalog.pages_for("teardown:read")
        assert teardown_pages and "page:yyt-review" in teardown_pages
    finally:
        monkeypatch.undo()
        from api.discovery import discover_modules, reset_discovery_cache

        reset_discovery_cache()
        discover_modules()
