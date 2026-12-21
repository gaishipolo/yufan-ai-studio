"""按产品选择判断某个业务模块是否在当前进程里启用。

产品拆分后模块分布在 `api/src/modules`（公共）与 `apps/<product>/api/src/modules`
（产品专属）。`APP_PRODUCTS` 为空 = 加载全部（开发/全量测试）；否则只放行
被选中产品的目录。这里只看文件是否存在，与 `api.discovery` 的过滤口径一致，
供 core 层与业务模块（不能反向 import api.discovery）查询。
"""

from __future__ import annotations

from pathlib import Path

from core.config import get_settings

_REPO_ROOT = Path(__file__).resolve().parents[3]


def selected_products() -> set[str]:
    raw = (get_settings().app_products or "").strip()
    return {item.strip() for item in raw.split(",") if item.strip()}


def module_available(name: str) -> bool:
    """该模块是否会在当前产品组合下被自动发现（仅看源码目录）。"""
    roots = [_REPO_ROOT / "api" / "src" / "modules"]
    apps = _REPO_ROOT / "apps"
    selected = selected_products()
    if apps.is_dir():
        for product_dir in sorted(apps.iterdir()):
            if not product_dir.is_dir():
                continue
            if selected and product_dir.name not in selected:
                continue
            roots.append(product_dir / "api" / "src" / "modules")
    return any((root / name / "__init__.py").is_file() for root in roots)
