"""模块自动发现。

扫描 `modules` 下的所有子包，凡是导出了 `module: ModuleSpec` 的即为一个模块。

为什么不用手写清单：
两个人各加一个模块，如果都在 `registry.py` 里追加一行，必然产生 git 冲突；
而且「忘记加一行」的症状是接口 404，排查成本高。目录扫描把这件事变成零操作。

约定（唯一需要记住的规则）：
    在 `src/modules/<name>/__init__.py` 里写
        module = ModuleSpec(name="<name>", router=router, ...)

发现顺序：`(order, name)`，保证路由注册稳定可复现。
"""

from __future__ import annotations

import importlib
import pkgutil
import sys
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from api.module import ModuleSpec
from core.exceptions import AppError
from core.logging import get_logger
from core.pages import page_catalog
from core.permissions import catalog
from core.ports.library_references import declare_expected_library_reference_sources

logger = get_logger(__name__)

MODULES_PACKAGE = "modules"
_IGNORED_PREFIXES = ("_", ".")
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _product_of_module_dir(module_dir: str) -> str:
    """模块目录属于哪个产品：`apps/<product>/api/src/modules` → product；公共目录 → 空串。"""
    parts = Path(module_dir).resolve().parts
    for index, part in enumerate(parts):
        if part.lower() == "apps" and index + 1 < len(parts):
            # 只认 apps/<product>/api/src/modules 这一种布局，避免路径里恰好有 apps 字样误判
            tail = parts[index + 1 :]
            if len(tail) >= 4 and tail[-3:] == ("api", "src", "modules"):
                return tail[0]
    return ""


def _selected_products() -> set[str]:
    from core.config import get_settings

    raw = (get_settings().app_products or "").strip()
    return {item.strip() for item in raw.split(",") if item.strip()}


def _iter_module_packages(package: ModuleType) -> list[str]:
    selected = _selected_products()
    names: list[str] = []
    for info in pkgutil.iter_modules(package.__path__):
        if info.name.startswith(_IGNORED_PREFIXES) or not info.ispkg:
            continue
        if selected:
            product = _product_of_module_dir(str(getattr(info.module_finder, "path", "")))
            if product and product not in selected:
                continue
        names.append(info.name)
    return sorted(names)


def _load_spec(qualified: str) -> ModuleSpec | None:
    try:
        mod = importlib.import_module(qualified)
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        # 模块 import 期报错必须明确指向是哪个模块，否则极难排查
        raise RuntimeError(f"导入模块 {qualified} 失败: {exc}") from exc

    spec = getattr(mod, "module", None)
    if spec is None:
        logger.debug("%s 未导出 module，跳过（非业务模块包）", qualified)
        return None
    if not isinstance(spec, ModuleSpec):
        raise TypeError(
            f"{qualified}.module 必须是 ModuleSpec，收到 {type(spec).__name__}"
        )
    return spec


def _load_errors(qualified: str) -> None:
    """导入模块的 `errors.py`，让错误码在启动期就注册齐。

    少了这一步，错误码集合取决于「哪个模块的 errors.py 恰好被业务代码 import
    过」：`docs/API.md` 第 3 节会随执行顺序增减，`ModuleErrors` 的跨模块撞码
    检查也会对「还没被任何路由用到」的模块失效。`errors.py` 只依赖
    `core.exceptions`，导入它没有副作用，只有注册。
    """
    target = f"{qualified}.errors"
    try:
        importlib.import_module(target)
    except ModuleNotFoundError as exc:
        if exc.name != target:
            # errors.py 存在但里面缺别的依赖，不能当成「没有 errors.py」吞掉
            raise RuntimeError(f"导入 {target} 失败: {exc}") from exc
        logger.debug("%s 没有 errors.py，跳过", qualified)
    except Exception as exc:  # noqa: BLE001
        # 撞码（RegistryError）也走这里：报错必须点到具体模块
        raise RuntimeError(f"导入 {target} 失败: {exc}") from exc


@lru_cache
def discover_modules(package_name: str = MODULES_PACKAGE) -> tuple[ModuleSpec, ...]:
    """发现并加载所有业务模块（结果缓存，进程内只扫一次）。"""
    package = importlib.import_module(package_name)
    specs: list[ModuleSpec] = []

    for name in _iter_module_packages(package):
        spec = _load_spec(f"{package_name}.{name}")
        if spec is None:
            continue
        if spec.name != name:
            # 名字不一致会让日志/配置对不上，尽早暴露
            raise ValueError(f"模块目录 {name} 与 ModuleSpec.name={spec.name} 不一致")
        _load_errors(f"{package_name}.{name}")
        specs.append(spec)

    specs.sort(key=lambda s: (s.order, s.name))

    for spec in specs:
        if spec.permissions:
            catalog.declare(*spec.permissions)
        if spec.catalog_permissions:
            catalog.declare(*spec.catalog_permissions)

    # 页面目录：先收页面，再把页面权限点并进同一个权限目录。
    # 两件事必须一起做 —— 只收页面而不进目录，管理员在角色界面根本勾不到它；
    # 只进目录而不收页面，门控就没有「接口码 → 页面」的反查索引。
    # 顺序（模块权限点在前）是为了让「模块与页面撞码」报在 declare 的冲突分支里，
    # 而不是被页面覆盖成一条看不出归属的记录。
    pages = [page for spec in specs for page in spec.pages]
    if pages:
        page_catalog.declare(*pages)
        # 反向索引来自**接口侧**的 `pages=`（见 `core.pages` 的模块文档）。
        # 必须整份 bind：页面可能被别的模块的接口引用（`task:create` 归「生成工作台」，
        # 那个页面声明在 catalog 模块），逐模块增量维护会在这一步漏掉。
        # 全量装配（仓库开发/CI）严格校验页面码；单产品装配时，公共模块的接口可能还挂在
        # 另一个产品的页面上（本产品没有该页），只跳过这些绑定并记到 dangling_pages()。
        full = all_product_sources_loaded()
        page_catalog.bind(catalog.all(), allow_missing=not full)
        dangling = page_catalog.dangling_pages()
        if dangling:
            logger.info(
                "本产品未声明的页面绑定已跳过 %d 条：%s",
                len(dangling),
                ", ".join(f"{api}->{page}" for api, page in sorted(dangling)),
            )
        # 页面权限点进目录放在 bind 之后：描述里的「关联接口」正是索引算出来的。
        catalog.declare(*page_catalog.permission_specs())

    # 引用来源是「必须接上」的声明：在这里并入期望集合，删除接口才能做完备性对账。
    # 模块 import 期注册的是实现，两者缺一都会让删除 fail-closed（503）。
    declare_expected_library_reference_sources(specs)

    logger.info(
        "已发现 %d 个模块: %s", len(specs), ", ".join(s.name for s in specs)
    )
    return tuple(specs)


def active_modules() -> tuple[ModuleSpec, ...]:
    specs = discover_modules()
    # discover_modules 有缓存；测试可能清空过注入口，这里无条件再声明一次（幂等）。
    declare_expected_library_reference_sources(specs)
    return tuple(spec for spec in specs if spec.enabled)


def all_product_sources_loaded() -> bool:
    """当前进程是否同时加载了仓库里所有产品（`apps/*/api/src`）。

    单产品部署（云上只跑工作台、本地只跑混剪+拆解）时，公共模块里为其它产品写的
    权限/页面码不会被声明——这是预期差异，不是拼写错误。全量（仓库开发/CI）时
    两个产品都在路径上，装配自检保持严格。
    """
    apps = _REPO_ROOT / "apps"
    if not apps.is_dir():
        return True
    products = [p for p in apps.iterdir() if (p / "api" / "src").is_dir()]
    if len(products) <= 1:
        # 只有一个产品目录 = 单产品部署形态（另一个产品代码根本不在包里），
        # 公共模块里为另一产品写的页面/权限码不存在是预期差异，不按全量严格校验。
        return False
    selected = _selected_products()
    if selected and not {p.name for p in products} <= selected:
        return False
    loaded = {str(Path(p).resolve()) for p in sys.path if p}
    return all(str((p / "api" / "src").resolve()) in loaded for p in products)


def reset_discovery_cache() -> None:
    """仅测试使用：允许新增/删除模块后重新扫描。"""
    discover_modules.cache_clear()
    catalog.clear()
    page_catalog.clear()


def describe() -> list[dict[str, object]]:
    """架构清单，供 `app modules` 命令与文档自检使用。"""
    return [
        {
            "name": spec.name,
            "label": spec.label,
            "order": spec.order,
            "enabled": spec.enabled,
            "routes": len(spec.router.routes),
            "permissions": sorted(spec.permission_codes()),
            "pages": sorted(spec.page_codes()),
        }
        for spec in discover_modules()
    ]
