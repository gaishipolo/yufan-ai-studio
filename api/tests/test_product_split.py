"""产品拆分的基础不变量：APP_PRODUCTS 过滤与跨产品可选权限。"""

from __future__ import annotations

import pytest


def test_app_products_filter_selects_only_that_product(monkeypatch: pytest.MonkeyPatch) -> None:
    from api.discovery import discover_modules, reset_discovery_cache
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "app_products", "workbench")
    reset_discovery_cache()
    try:
        names = {spec.name for spec in discover_modules()}
        assert {"task", "template_pack", "image", "catalog", "export", "storyboard"} <= names
        assert "mixcut" not in names and "teardown" not in names
        # 公共模块始终在
        assert {"health", "identity", "library", "llm_config", "model_driver", "usage"} <= names

        monkeypatch.setattr(get_settings(), "app_products", "creative")
        reset_discovery_cache()
        names = {spec.name for spec in discover_modules()}
        assert {"mixcut", "teardown"} <= names
        assert not ({"task", "template_pack", "image", "catalog", "export", "storyboard"} & names)
        assert {"health", "identity", "library", "llm_config", "model_driver", "usage"} <= names
    finally:
        monkeypatch.undo()
        reset_discovery_cache()
        discover_modules()


def test_single_product_dir_is_not_full_assembly(tmp_path, monkeypatch) -> None:
    """只剩一个产品目录（单产品部署）时不能当全量装配走严格校验。"""
    import api.discovery as discovery

    (tmp_path / "apps" / "creative" / "api" / "src").mkdir(parents=True)
    monkeypatch.setattr(discovery, "_REPO_ROOT", tmp_path)
    assert discovery.all_product_sources_loaded() is False


def test_app_products_filter_is_not_full_assembly(monkeypatch) -> None:
    from api.discovery import all_product_sources_loaded
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "app_products", "creative")
    assert all_product_sources_loaded() is False
    monkeypatch.setattr(get_settings(), "app_products", "")
    # 仓库里两个产品都在路径上（pytest pythonpath）时才是全量严格模式
    assert all_product_sources_loaded() is True


def test_require_marks_cross_product_optional() -> None:
    from api.deps import require

    optional = require("task:read", product_optional=True)
    strict = require("task:read")
    assert optional.product_optional_permissions is True
    assert strict.product_optional_permissions is False
