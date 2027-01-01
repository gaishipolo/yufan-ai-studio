"""架构约束测试。

这些测试不是「验证功能」，而是**用机器守住架构约定** ——
它们会拦住「为了图快直接在核心层 import 业务模块」这类会腐蚀可扩展性的改动。

新增业务功能时这些测试不需要修改；只有当你确实要放宽某条约定时才改。
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from api.discovery import discover_modules, reset_discovery_cache
from api.module import ModuleSpec
from core.exceptions import AppError
from core.permissions import catalog
from infra.ai.base import ModelProvider

API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parent
SRC = API_ROOT / "src"
MODULES_DIR = SRC / "modules"
SCRIPTS_DIR = API_ROOT / "scripts"
# 产品拆分后：公共底层在 api/src，产品模块在 apps/<product>/api/src（命名空间包 modules 合并）。
PRODUCT_SRC = [
    p for p in sorted((REPO_ROOT / "apps").glob("*/api/src")) if (p / "modules").is_dir()
]
ALL_SRC = [SRC, *PRODUCT_SRC]
MODULE_DIRS = [r / "modules" for r in ALL_SRC if (r / "modules").is_dir()]


def _module_dirs() -> list[Path]:
    return [
        d
        for mdir in MODULE_DIRS
        for d in mdir.iterdir()
        if d.is_dir() and not d.name.startswith("_") and d.name != "__pycache__"
    ]


def _module_dir(name: str) -> Path:
    for mdir in MODULE_DIRS:
        cand = mdir / name
        if cand.is_dir():
            return cand
    raise AssertionError(f"模块目录不存在：{name}")


def _rel(path: Path) -> Path:
    for root in ALL_SRC:
        try:
            return path.relative_to(root)
        except ValueError:
            continue
    return path


def _all_files() -> list[Path]:
    return [p for root in ALL_SRC for p in _python_files(root)]


def _all_module_files() -> list[Path]:
    return [p for mdir in MODULE_DIRS for p in _python_files(mdir)]


def _module_owner(path: Path) -> str:
    for mdir in MODULE_DIRS:
        try:
            return path.relative_to(mdir).parts[0]
        except ValueError:
            continue
    return ""


def _resolve_logical(relative: str) -> Path | None:
    for root in ALL_SRC:
        cand = root / relative
        if cand.is_file():
            return cand
    return None


def _package_of(path: Path) -> tuple[str, ...]:
    """这个文件所属的包（相对 `src` 的目录部分）。

    不在 `src` 下时（合成文件）退回父目录名 —— 守卫只扫 `src` 里的真实文件，
    这条兜底只服务测试。
    """
    for root in ALL_SRC:
        try:
            return path.relative_to(root).parts[:-1]
        except ValueError:
            continue
    return (path.parent.name,)


def _dynamic_imports(node: ast.Call) -> set[str]:
    """`importlib.import_module("...")` 这类**字符串**导入。

    AST 里它根本不是 import 节点 —— 只扫 import 语句的话，
    `importlib.import_module("modules.x")` 会从网眼里溜过去。
    """
    func = node.func
    if isinstance(func, ast.Attribute):
        if func.attr != "import_module" or not isinstance(func.value, ast.Name):
            return set()
        if func.value.id != "importlib":
            return set()
    elif isinstance(func, ast.Name):
        if func.id != "import_module":
            return set()
    else:
        return set()
    return {
        arg.value
        for arg in node.args
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    }


def _imported_modules(path: Path, *, module_level_only: bool = False) -> set[str]:
    """这个文件导入的**模块名**（一律解析成绝对形式）。

    三种写法都要看：

    - `import x.y` / `from x.y import z`（绝对）；
    - `from . import z` / `from ..x import z`（相对）—— 解析成绝对形式，
      否则 `from ...modules.x import y` 这种跨层反向依赖会从扫描里溜过去；
    - `importlib.import_module("modules.x")`（字符串）—— 见 `_dynamic_imports`。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package = _package_of(path)
    found: set[str] = set()
    # `module_level_only`：只看**模块顶层**的导入。函数体里的延迟导入是仓库明确
    # 允许的逃生舱（避免 import 期成环），判据针对的是「import 这一句就会把
    # 上层拉进来」。
    nodes = tree.body if module_level_only else ast.walk(tree)
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            if node.level:
                # 相对 import：`level=1` 是当前包，`level=2` 是父包……
                base = package[: max(0, len(package) - (node.level - 1))]
                if node.module:
                    found.add(".".join([*base, node.module]))
                else:
                    # `from . import x` → x 是当前包下的子模块
                    found.update(".".join([*base, alias.name]) for alias in node.names)
            elif node.module:
                found.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.Call):
            found.update(_dynamic_imports(node))
    return found


def _python_files(package: Path) -> list[Path]:
    return [p for p in package.rglob("*.py") if "__pycache__" not in p.parts]


# --------------------------------------------------------------------------- #
# 依赖方向
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("layer", ["core", "db", "infra", "generation"])
def test_lower_layers_do_not_import_modules(layer: str) -> None:
    """core / db / infra / generation 都是底层，绝不能反向依赖业务模块。"""
    offenders: list[str] = []
    for path in _python_files(SRC / layer):
        for imported in _imported_modules(path):
            if imported.startswith("modules"):
                offenders.append(f"{_rel(path)} -> {imported}")

    assert not offenders, "底层反向依赖业务模块：\n" + "\n".join(offenders)


API_DIR = SRC / "api"


def test_core_and_db_do_not_import_infra_at_module_level() -> None:
    """core / db 不得在**模块级** import infra（反向依赖）。

    core 是最底层（见 `docs/CODE_STYLE.md` §1.1 的分层）：它一旦在模块级
    import infra，import 期就会把平台实现拉进来 —— 方向倒置，而且只要 infra
    引入 core 就成环。

    **函数体里的延迟导入不算**：那是仓库明确允许的逃生舱（`core/ratelimit.py`
    的缓存计数器就是），用来在运行期拿实现，避免 import 期成环。判据针对的是
    模块级的那一句。

    这条守卫以前不存在：`core/coordination.py` 与 `core/legacy_json.py` 两处
    模块级 import `infra.archive` 就这么躺在那儿，没人拦。
    """
    offenders: list[str] = []
    for layer in ("core", "db"):
        for path in _python_files(SRC / layer):
            for imported in _imported_modules(path, module_level_only=True):
                if imported == "infra" or imported.startswith("infra."):
                    offenders.append(f"{_rel(path)} -> {imported}")

    assert not offenders, (
        "core / db 反向依赖 infra（模块级）：\n"
        + "\n".join(offenders)
        + "\n正确做法：core 只声明窄协议，实现由 infra 注入"
        "（见 core/coordination.py::bind_leader_lease_store）。"
    )


def test_api_layer_does_not_import_business_modules() -> None:
    """`api/` 是装配层，一个业务模块都不许 import（手册第 0 节第 1 条）。

    这条**曾经没有守卫**：`test_lower_layers_do_not_import_modules` 只参数化了
    core/db/infra/generation，把「api 也要守」留在了文档里。于是
    `api/diagnostics.py` 悄悄 import 了 `modules.asset.models` 与
    `modules.image.models`，`app doctor` 里的几条业务检查一直是这么跑的。

    代价是用一次「删掉 image 模块」测出来的：doctor 在第 5 项上
    `ModuleNotFoundError` 崩掉，后面十几条检查一条都看不到；而且这个崩溃
    **发生在整份报告之前**，运维拿到的是一段 traceback 而不是「哪一项不合格」。

    正确的形状是模块自检从自己家里挂上来（`ModuleSpec.doctor`），诊断层只负责
    按顺序调用。加模块/删模块都不该碰 `api/`——这正是这条守卫要固定的事。
    """
    offenders: list[str] = []
    for path in _python_files(API_DIR):
        for imported in _imported_modules(path):
            if imported == "modules" or imported.startswith("modules."):
                offenders.append(f"{_rel(path)} -> {imported}")

    assert not offenders, (
        "api/ 反向依赖业务模块：\n"
        + "\n".join(offenders)
        + "\n正确做法：需要「某个模块特有」的检查/命令，把它变成 ModuleSpec 上的钩子"
        "（doctor / seed / bootstrap / recovery_kinds），由模块自己实现。"
    )


# 顶层脚本（CLI / 种子）允许直接 import 的业务模块。
#
# `ModuleSpec.cli` 与 `ModuleSpec.seed` 落地之后，`cli.py` 与 `seed.py` 都不再
# 认识任何业务模块——建号、清审计、归档迁移搬进了 `modules/identity/cli.py` 与
# `modules/asset/cli.py`，演示数据搬进了各自的 `modules/*/seed.py`。
#
# 所以这张表默认是**零容忍**：谁为了让新功能跑起来在顶层脚本里写一句
# `from modules.xxx import ...`，CI 立刻红。真有必要加，就带着**退出条件**
# 一起加进来（那是临时豁免，不是永久许可）。
KNOWN_SCRIPT_MODULE_IMPORTS: dict[str, frozenset[str]] = {
    # 导入命令的范围是「运维页能改哪些键」（`model_driver.runtime_config.FIELDS`）
    # 加 LLM 写入侧同一套校验（`llm_config.store`）。这两处都不该下移到 infra：
    # 公共层不认识供应商，复制一份清单就等于把「唯一来源」拆成两份。
    # 退出条件：发布窗口结束、`.env` 里已迁移的键清理完成后，连同
    # `src/runtime_config_cli.py` 与 `app config import-env` 一起删除。
    # 2026-12-05 复核（批次 10）：**退出条件尚未满足** —— 发布窗口未结束、
    # `.env` 里已迁移的键仍在 → 本批只更新这条备注，豁免本身不动。
    "runtime_config_cli.py": frozenset(
        {"modules.llm_config.store", "modules.model_driver.runtime_config"}
    ),
}



def test_import_scanner_sees_relative_and_string_imports(tmp_path: Path) -> None:
    """扫描器要看得见**相对 import**与**字符串 import**。

    只看绝对 import 时，`from ...modules.x import y` 与
    `importlib.import_module("modules.x")` 都从网眼里溜过去 —— 而这两种
    正是绕过「底层不许反向依赖业务模块」最容易想到的写法。

    守卫本身现在**零违规**（这是补网，不是补红线）→ 没有真实违规可抓时，
    只能用合成文件证明「网眼补上了」。
    """
    source = tmp_path / "core" / "sneaky.py"
    source.parent.mkdir(parents=True)
    source.write_text(
        "from ...modules.image.models import ImageJob\n"
        "import importlib\n"
        "importlib.import_module('modules.task.models')\n",
        encoding="utf-8",
    )

    found = _imported_modules(source)

    assert "modules.image.models" in found, "相对 import 没被解析成绝对模块名"
    assert "modules.task.models" in found, "字符串 import 没被扫到"


def test_repo_scripts_are_importable() -> None:
    """`api/scripts/*.py` 必须**真能导入** —— ruff 只查风格，查不出「模块已经没了」。

    `migrate_asset_roles.py` 曾 import 随 v1 素材库一起删掉的
    `modules.identity.asset_roles`：ruff 全绿、CI 全绿，真跑起来第一行
    `ModuleNotFoundError`。这类脚本是「需要时才手动跑」的东西，坏掉可以躺很久
    没人发现，所以用一次真导入（子进程 + `run_name='__probe__'`，不会执行
    `__main__` 分支、也不会污染本进程的注册表）挡住。
    """
    scripts = sorted(SCRIPTS_DIR.glob("*.py"))
    assert scripts, f"{SCRIPTS_DIR} 下没有脚本：扫描口径坏了，这条守卫会永远绿"

    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(r) for r in ALL_SRC))
    problems: list[str] = []
    for script in scripts:
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import runpy, sys; runpy.run_path(sys.argv[1], run_name='__probe__')",
                str(script),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            cwd=str(API_ROOT),
            env=env,
            check=False,
        )
        if completed.returncode != 0:
            tail = (completed.stderr or "").strip().splitlines()
            problems.append(f"{script.name}: {tail[-1] if tail else completed.returncode}")

    assert not problems, "脚本导入失败（要么修好，要么删掉）：\n" + "\n".join(problems)


def test_top_level_scripts_only_import_known_modules() -> None:
    """顶层脚本的业务模块 import 只能来自清单，且清单不许留过期条目。

    「过期条目」同样要红：某个脚本已经不再 import 那个模块，清单里还留着，
    下一个人就会以为它是刻意的。这张表的价值全在**准**，不准就只剩噪音。
    """
    problems: list[str] = []
    # 扫**源码根目录下的每一个 .py**，而不是遍历清单的键。
    #
    # 旧写法遍历 `KNOWN_SCRIPT_MODULE_IMPORTS.items()`，而那张表是空的 ——
    # 循环体一次都不执行，`problems` 恒为 `[]`，「零容忍」只存在于注释里
    # （2026-11-15 审查 2.9）。先扫文件，再用清单做豁免，才叫零容忍。
    scripts = sorted(SRC.glob("*.py"))
    assert scripts, "源码根目录下没有 .py：扫描口径坏了，这条守卫会永远绿"
    for path in scripts:
        name = path.name
        allowed = KNOWN_SCRIPT_MODULE_IMPORTS.get(name, frozenset())
        actual = {
            imported
            for imported in _imported_modules(path)
            if imported == "modules" or imported.startswith("modules.")
        }
        for imported in sorted(actual - allowed):
            problems.append(f"{name} 新增了业务模块依赖：{imported}（先问是不是设计缺口）")
        for imported in sorted(allowed - actual):
            problems.append(f"{name} 清单已过期：{imported} 早就不 import 了，删掉这一行")

    # 清单里指向不存在的文件，同样是过期条目
    for name in sorted(set(KNOWN_SCRIPT_MODULE_IMPORTS) - {path.name for path in scripts}):
        problems.append(f"{name} 清单条目指向的文件不存在")

    assert not problems, "顶层脚本的模块依赖清单与代码不一致：\n" + "\n".join(problems)


def test_modules_do_not_import_each_other() -> None:
    """业务模块之间禁止直接 import，共享逻辑必须下移到 core/db/infra/generation。"""
    offenders: list[str] = []
    for module_dir in _module_dirs():
        for path in _python_files(module_dir):
            for imported in _imported_modules(path):
                if not imported.startswith("modules."):
                    continue
                owner = imported.split(".")[1]
                if owner != module_dir.name:
                    offenders.append(f"{module_dir.name}: {path.name} -> {imported}")

    assert not offenders, "业务模块之间出现横向依赖：\n" + "\n".join(offenders)


# --------------------------------------------------------------------------- #
# 测试之间的 import
# --------------------------------------------------------------------------- #
TESTS_DIR = API_ROOT / "tests"


def test_test_modules_import_siblings_by_bare_name() -> None:
    """测试之间互相引用只能写裸模块名（`from test_pages import ...`）。

    `tests/` 故意没有 `__init__.py`：pytest 的 prepend 模式把每个测试文件所在
    目录插进 sys.path，裸名 import 因此在**任何**入口下都成立。而写成
    `from tests.test_pages import ...` 只在 cwd 恰好位于 sys.path 上时成立 ——
    本机习惯的 `python -m pytest` 会把 cwd 放进去（`sys.path[0] == ''`），
    CI 里直接执行 `pytest` 这个入口脚本不会（`sys.path[0]` 是脚本所在目录）。

    代价是这条错了整整一版都"绿"着：CI 从合入那天起红，报错是
    `ModuleNotFoundError: No module named 'tests'`，两条用例收集失败 →
    `Interrupted: 2 errors during collection`，后面一千多个用例一个都没跑，
    而本地 `python -m pytest` 天天通过（2026-11-21 实测）。

    判据是「路径无关」：只认 pytest 会替我们插进 sys.path 的那种写法。
    """
    offenders: list[str] = []
    for path in _python_files(TESTS_DIR):
        for imported in _imported_modules(path):
            if imported == "tests" or imported.startswith("tests."):
                offenders.append(f"{path.name} -> {imported}")

    assert not offenders, (
        "测试之间用了包名前缀 import：\n"
        + "\n".join(offenders)
        + "\n改成裸模块名（`from test_pages import ...`）：`tests/` 没有 __init__.py，"
        "带 `tests.` 前缀只在 `python -m pytest` 下可导入，CI 用 `pytest` 会在收集阶段崩掉"
    )


def test_test_import_scan_is_not_vacuous() -> None:
    """上面那条的扫描口径自检：扫不到文件时它会永远绿。"""
    files = _python_files(TESTS_DIR)
    assert len(files) >= 100, f"tests/ 下只扫到 {len(files)} 个 .py（预期 ≥100），扫描口径退化了"


def test_template_module_does_not_resolve_model_providers_itself() -> None:
    """模板库不许自己解析模型层。

    拆分前 `channels.py` / `pipeline.py` / `worker.py` 直接拿模型路由、判断供应商
    的可选协议、硬编码渠道→模型映射。这类改动**不会报错**，只会让「接一家新
    供应商」要回来改业务模块，并让测试里 monkeypatch 的路由失效（顶层绑定取不到
    补丁后的实例）。渠道、可用性、提交形态、素材准备统一由
    `modules/model_driver` 经 `core.ports.model_generation` 提供。
    """
    banned = ("get_model_router", "InputPreparer", "CHANNEL_MODELS", "CHANNEL_LABELS")
    # 扫的是**现在的**模板模块：`modules/template` 随替换链在 P3 删掉了，
    # 旧路径还留着的话这里会一个文件都扫不到、断言恒真（2026-11-15 审查 2.9）。
    target = _module_dir("template_pack")
    assert target.is_dir(), (
        f"要扫的模板模块不存在：{target.name}。模板换了位置就同步改这里，"
        "别让守卫静默变成空转"
    )
    offenders = [
        f"{path.name}: {name}"
        for path in _python_files(target)
        for name in banned
        if name in path.read_text(encoding="utf-8")
    ]
    assert not offenders, (
        "模板库又自己解析模型层了（应走 core.ports.model_generation → "
        "modules/model_driver）：\n" + "\n".join(offenders)
    )


# `api` 只提供装配点：模块契约、依赖注入、主体解析与账户状态注入。
# 其它 `api.*` 是装配层内部实现，模块引用会形成反向边，环和启动顺序问题都会回来。
ASSEMBLY_POINTS = ("api.module", "api.deps", "api.accounts", "api.authn")


def test_modules_only_touch_api_assembly_points() -> None:
    offenders: list[str] = []
    for path in _all_module_files():
        for imported in _imported_modules(path):
            if not (imported == "api" or imported.startswith("api.")):
                continue
            if any(imported == p or imported.startswith(f"{p}.") for p in ASSEMBLY_POINTS):
                continue
            offenders.append(f"{_rel(path)} -> {imported}")

    assert not offenders, "业务模块引用了装配层实现，依赖方向应为 api → modules：\n" + "\n".join(
        offenders
    )


# --------------------------------------------------------------------------- #
# 模块自注册
# --------------------------------------------------------------------------- #
def test_every_module_directory_exports_spec() -> None:
    """modules 下每个子包都必须导出 ModuleSpec，否则不会被自动挂载。"""
    reset_discovery_cache()
    specs = discover_modules()
    discovered = {spec.name for spec in specs}

    missing = [d.name for d in _module_dirs() if d.name not in discovered]
    assert not missing, f"以下模块没有导出 module: ModuleSpec -> {missing}"


def test_module_spec_name_matches_directory() -> None:
    for spec in discover_modules():
        assert isinstance(spec, ModuleSpec)
        assert (_module_dir(spec.name) / "__init__.py").exists()


def test_every_module_exposes_routes() -> None:
    empty = [
        spec.name
        for spec in discover_modules()
        if not spec.catalog_only and not spec.router.routes
    ]
    assert not empty, f"模块没有任何路由（可能是漏了 include_router）-> {empty}"


def test_module_order_is_stable() -> None:
    orders = [(spec.order, spec.name) for spec in discover_modules()]
    assert orders == sorted(orders), "模块顺序不稳定会导致路由注册顺序漂移"


# --------------------------------------------------------------------------- #
# 权限点
# --------------------------------------------------------------------------- #
def test_permissions_are_declared_by_owners() -> None:
    """所有被声明过的权限点都应能在目录里查到（catalog 已去重）。"""
    declared: set[str] = set()
    for spec in discover_modules():
        declared |= set(spec.permission_codes())
        # 代管目录（catalog_permissions）也是声明：云端工作台靠它配置创意服的权限点。
        declared |= {item.code for item in spec.catalog_permissions}
        # 页面权限同样进目录（管理员要在角色界面勾它），但它在 `pages` 里声明，
        # 不在 `permissions` 里 —— 两边都收才不会把 9 个页面码判成「无人声明」。
        declared |= set(spec.page_codes())

    assert declared == set(catalog.codes())
    for code in declared:
        assert ":" in code, f"权限码格式应为 资源:动作，收到 {code}"


def test_every_module_declares_permissions() -> None:
    """不允许「能登录 = 能访问」的模块存在。

    半套 RBAC 比没有 RBAC 更危险：看起来有权限体系，实际有一半接口裸奔。
    只有显式标记 `public=True` 的模块（健康检查等）可以豁免。
    """
    missing = [
        spec.name
        for spec in discover_modules()
        if not spec.public
        and not spec.catalog_only
        and not spec.permission_codes()
        and not spec.catalog_permissions
    ]
    assert not missing, f"以下模块没有声明任何权限点 -> {missing}"


def test_permission_codes_are_namespaced_by_module() -> None:
    """权限码前缀必须与模块名一致，否则角色配置界面无法按模块分组。

    `catalog_permissions`（代管目录）不在此列：它本来就是为别的产品声明权限，
    只允许出现在 catalog_only 模块上。
    """
    mismatched: list[str] = []
    for spec in discover_modules():
        if spec.catalog_permissions and not spec.catalog_only:
            mismatched.append(f"{spec.name} 代管了权限目录却不是 catalog_only")
        for code in spec.permission_codes():
            if not code.startswith(f"{spec.name}:"):
                mismatched.append(f"{spec.name} -> {code}")
    assert not mismatched, f"权限码前缀与归属模块不一致 -> {mismatched}"


def _require_calls(package: Path) -> Iterator[ast.Call]:
    """一个模块里所有 `require(...)` 调用（不管实参是字面量还是常量名）。

    用 `rglob` 而不是 `glob`：模块内再分子包（`modules/x/http/`）时，
    `glob("*.py")` 会静默漏掉整个子包，守卫照旧「没问题」。
    """
    for path in _python_files(package):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name == "require":
                yield node


def _required_codes(package: Path) -> set[str]:
    """AST 提取一个模块里所有 `require("...")` 的权限码。

    上面三条测试都只看「声明侧」。而拼错一个字母、或者从别的模块
    copy 了一个 `require("task:read")` 过来，声明的集合依然自洽，
    症状却是：超级管理员（`*`）一切正常，其他人永远 403。
    启动、doctor、契约生成、既有测试全都不报错——这种"只有一部分人会遇到"
    的问题最难查，所以要在静态分析这一层拦住。

    只认字面量：`require(PERM_READ)` 这种常量写法在这里解不出来，
    由 `test_permission_coverage.py` 的跨文件常量解析覆盖，两者互补。
    """
    return {
        arg.value
        for call in _require_calls(package)
        for arg in call.args
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    }


def test_required_codes_are_declared_somewhere() -> None:
    """路由里 `require` 的权限码必须在**某个模块**的 `ModuleSpec` 里声明过。

    上面三条测试都只看「声明侧」，没有一条管「路由真的用了什么」。而拼错一个
    字母、或者把 `library:read` 写成 `librarys:read`，声明的集合依然自洽，
    症状却是：超级管理员（`*`）一切正常，其他人永远 403。
    启动、doctor、契约生成、既有测试全都不报错——这种「只有一部分人会遇到」
    的问题最难查，所以在静态分析这一层拦住。

    刻意不要求「必须自己声明」：`template` 的路由同时要求 `library:read`
    是组合语义（要拿素材拼封装，先得能看素材），跨模块借用权限码是允许的。
    """
    all_declared = set(catalog.codes())
    problems = [
        f"{spec.name}: require({code!r}) 没有任何模块声明"
        for spec in discover_modules()
        for code in sorted(_required_codes(_module_dir(spec.name)))
        if code not in all_declared
    ]
    assert not problems, f"路由用了没人登记的权限码（普通用户会永远 403）-> {problems}"


def test_export_sources_declare_known_permissions() -> None:
    """导出源挂在数据上的权限码也要有人声明。

    上面那条只扫 `require("...")` 字面量。而导出源把权限码放在
    `source.permission` 属性里，静态分析看不到——漏声明的症状一模一样：
    超管能导、别人 403，没有任何一处报错。
    """
    from core.ports.export_sources import export_sources
    from modules.export.sources import AUDIT_EXPORT_SOURCE

    known = set(catalog.codes())
    sources = dict(export_sources())
    sources[AUDIT_EXPORT_SOURCE.name] = AUDIT_EXPORT_SOURCE

    missing = [
        f"{source.name} -> {source.permission}"
        for source in sources.values()
        if source.permission is not None and source.permission not in known
    ]
    assert not missing, f"导出源要求的权限码没人声明（只有超管能导）-> {missing}"


# --------------------------------------------------------------------------- #
# 错误码
# --------------------------------------------------------------------------- #
def test_error_codes_encode_http_status() -> None:
    """`code // 100` 必须等于 http_status，否则前端按码推断状态会错。"""

    def all_subclasses(cls: type) -> set[type]:
        result = set()
        for sub in cls.__subclasses__():
            result |= {sub} | all_subclasses(sub)
        return result

    for cls in all_subclasses(AppError):
        if cls.code == AppError.code and cls.http_status == AppError.http_status:
            continue  # 未覆盖的中间抽象类
        assert cls.code // 100 == cls.http_status, (
            f"{cls.__name__}: code={cls.code} 与 http_status={cls.http_status} 不一致"
        )


# --------------------------------------------------------------------------- #
# 生成框架
# --------------------------------------------------------------------------- #
def test_pipelines_implement_protocol() -> None:
    from generation import pipelines

    assert len(pipelines) > 0, "至少应注册一个生成流水线（video）"
    for kind, pipeline in pipelines:
        assert kind
        assert pipeline.kind == kind
        assert hasattr(pipeline, "capability")
        assert callable(pipeline.store)
        assert callable(pipeline.build_request)


def test_providers_declare_their_models() -> None:
    """供应商必须能解析自己声明的每一个模型（防止厂商改名后路由失效）。"""
    from infra import get_model_router
    from infra.ai.base import Capability

    router = get_model_router()
    for model in router.models():
        assert isinstance(model.capability, Capability)
        provider: ModelProvider = router.provider_for(model.id)
        assert model.id in {m.id for m in provider.models}


def test_model_alias_resolution() -> None:
    """前端历史上按中文 label 传 model，必须能解析回同一供应商。"""
    from infra import get_model_router

    router = get_model_router()
    for model in router.models():
        assert router.provider_for(model.label).name == router.provider_for(model.id).name


# --------------------------------------------------------------------------- #
# 跨模块注入口（port）
#
# 约定写在 `api/ports.py` 的模块注释里。这里只做机械校验：
# 新增一个注入口却没登记 → 红；登记了但形状不全 → 红。
# 目的是让「一共有几个注入口、谁实现它」从"读代码才知道"变成"机器保证"。
# --------------------------------------------------------------------------- #
_PORT_SCAN_DIRS = (SRC / "api", SRC / "core", SRC / "core" / "ports")


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _builds_port(tree: ast.Module) -> bool:
    """模块里是否出现了 `Port(...)` 实例——机制层面的证据。"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _base_name(node.func) == "Port":
            return True
    return False


def _looks_like_port_module(path: Path) -> bool:
    """是不是一个注入口：**机制证据优先，形状做兜底**。

    旧判据只看「有没有 `register_*` / `set_*` 前缀的函数」，于是同一个意思换个
    动词就整份漏掉：`core/ports/media.py` 最初写成 `bind_asset_lookup`（`bind_`
    在本仓是「声明来源」的语义，`bind_asset_reference_sources` 是那样用的），
    守卫认定它不是注入口 → 既没进 `PORT_CATALOG`、也不被形状检查，结果是
    「素材模块没装配」时 `app modules` 与 `doctor` 全绿，只有真正调 prepare
    才拿到 503。

    所以改成三条，任一成立即算注入口：

    1. 模块里出现 `Port(...)` 实例（合规写法的直接证据，与函数叫什么无关）；
    2. `reset_*` 与 `has_*` 同时存在（这两个是注入口特有的形状，业务代码里
       几乎不会出现——扫描目录也只有 `api/` 与 `core/`，不含业务模块）；
    3. 旧形状：`register_*` / `set_*` + `reset_*` + `has_*` 齐全。

    识别出来之后，**形状是否合规交给 `test_port_modules_expose_the_full_shape`**
    ——它要求有且只有一个 `register_*` / `set_*`，`bind_` 到那里会明确报错。
    两道守卫分工：这一道负责「别漏」，那一道负责「别歪」。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    if _builds_port(tree):
        return True
    functions = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    has_reset = any(n.startswith("reset_") for n in functions)
    has_probe = any(n.startswith("has_") for n in functions)
    has_register = any(n.startswith(("register_", "set_")) for n in functions)
    return (has_reset and has_probe) or (has_register and has_reset and has_probe)


def _dotted(path: Path) -> str:
    return ".".join(_rel(path).with_suffix("").parts)


def test_every_port_is_catalogued() -> None:
    from api.ports import PORT_CATALOG

    catalogued = {spec.module for spec in PORT_CATALOG}
    # `rglob` 而不是 `glob`：注入口挪进子包（`core/ports/providers/`）时，
    # 扁平 glob 会整份漏掉，守卫照旧「没问题」。这是同一类失败模式的第 4 次
    # 出现（权限核对、限流策略、`require` 扫描都栽过）。
    detected = sorted(
        {
            _dotted(path)
            for directory in _PORT_SCAN_DIRS
            for path in directory.rglob("*.py")
            if "__pycache__" not in path.parts and _looks_like_port_module(path)
        }
    )
    missing = [name for name in detected if name not in catalogued]
    assert not missing, (
        f"这些文件是注入口但没有登记进 api/ports.py 的 PORT_CATALOG：{missing}。"
        "没登记的注入口会让「谁会实现它、没接上是什么行为」再次变成口口相传"
    )
    assert len(detected) >= len(PORT_CATALOG), (
        f"只认出 {len(detected)} 个注入口文件，少于目录里的 {len(PORT_CATALOG)} 条："
        "扫描口径退化了（识别不出来 = 上面那条永远通过）"
    )


def test_port_modules_expose_the_full_shape() -> None:
    """注入口必须自带 register / reset / has —— 缺 has 就没法在启动日志里留痕。"""
    import importlib

    from api.ports import PORT_CATALOG

    problems: list[str] = []
    for spec in PORT_CATALOG:
        module = importlib.import_module(spec.module)
        names = set(vars(module))
        if spec.protocol:
            protocol = getattr(module, spec.protocol, None)
            if not isinstance(protocol, type):
                problems.append(f"{spec.name}: {spec.module} 里没有协议类 {spec.protocol}")
        # 类型别名式注入口用 set_*，具名协议式用 register_*，两者都算一个注册入口
        registers = sorted(n for n in names if n.startswith(("register_", "set_")))
        if len(registers) != 1:
            problems.append(f"{spec.name}: 应有且只有一个 register_*/set_*，实际 {registers}")
        for prefix in ("reset_", "has_"):
            if not any(n.startswith(prefix) for n in names):
                problems.append(f"{spec.name}: 缺少 {prefix}* 函数")
    assert not problems, "注入口形状不完整：\n" + "\n".join(problems)


def test_port_names_are_unique() -> None:
    from api.ports import PORT_CATALOG

    names = [spec.name for spec in PORT_CATALOG]
    assert len(names) == len(set(names)), f"注入口重名：{names}"


# --------------------------------------------------------------------------- #
# 基础设施驱动
# --------------------------------------------------------------------------- #
def test_archive_storage_only_reached_through_factory() -> None:
    """归档盘只能经 `get_archive_storage()` 获取，不许在别处直接 new 具体实现。

    写死一处就少一个扩展点：要换 S3 / MinIO 时得靠 grep 才能找全调用点，
    而找漏的那一处会在换驱动后静默继续写本地盘。
    """
    offenders: list[str] = []
    for path in _all_files():
        if path.parts[-2:] == ("archive", "local.py"):  # 实现自己，允许
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(
            isinstance(node, ast.Call) and _base_name(node.func) == "LocalArchiveStorage"
            for node in ast.walk(tree)
        ):
            offenders.append(str(_rel(path)))
    assert not offenders, (
        f"这些文件直接实例化了归档实现：{offenders}。请改用 infra.archive.get_archive_storage()"
    )


def test_archive_enumeration_goes_through_list_keys() -> None:
    """归档枚举只能走 `list_keys`，不许在 `root()` 上 `glob`。

    `root()` 是「本地驱动才有的东西」：写成 `(storage.root() / "catalog").glob(...)`
    时，本地一切正常，切到 S3/MinIO 就整块抛 `UpstreamError`（封装库、任务中心一起挂）。
    这条守卫是 T17 的防复发措施——枚举漏一处，远端切换就失败一次。
    """
    pattern = re.compile(r"\.root\(\)[^\n]*\.(?:r?glob)\(")
    offenders = [
        f"{_rel(path)}:{index}"
        for path in _all_files()
        if path.parts[-2:] != ("archive", "local.py")  # 实现自己，允许
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert not offenders, (
        f"这些位置在归档根上做目录枚举：{offenders}。"
        "请改用 storage.list_keys(prefix, suffix=)，否则远端驱动下会直接抛错"
    )


_PERIODIC_DECORATOR = re.compile(r"@periodic\(\s*[\"']([^\"']+)[\"']")


def test_periodic_jobs_are_namespaced_by_module() -> None:
    """周期任务名必须以**所在模块目录**开头，`app modules` 才能按模块分组。

    这里静态扫源码而不是读运行时注册表：注册表是 import 副作用，测试顺序一变就为空，
    检查会悄悄失效——守卫测试最忌讳这种「永远绿」。
    """
    modules = {d.name for d in _module_dirs()}
    bad: list[str] = []
    for path in _all_module_files():
        for name in _PERIODIC_DECORATOR.findall(path.read_text(encoding="utf-8")):
            owner = _module_owner(path)
            if name.split(".", 1)[0] not in modules or not name.startswith(f"{owner}."):
                bad.append(f"{_rel(path)} -> {name}")
    assert not bad, f"周期任务命名必须 `<模块>.<动作>`：{bad}"


# --------------------------------------------------------------------------- #
# 模块 × 插槽矩阵（R11 第八节）
#
# 之前的守卫只检查「插槽有没有造出来」。R11 的两条 🔴 都是另一个形状：
# 新模块接齐了「让它跑起来」的插槽，却没接「出事后能恢复」的插槽，
# 292 个用例、ruff、mypy、契约检查全部照常通过。按维度数插槽发现不了，
# 必须按每个 kind 对账归属模块。
# --------------------------------------------------------------------------- #
def test_every_pipeline_kind_declares_a_recovery_slot() -> None:
    from api.discovery import active_modules
    from generation.pipeline import get_pipeline, pipeline_kinds

    specs = active_modules()  # 副作用：import 所有模块，填满 pipeline 注册表
    kinds = pipeline_kinds()
    assert kinds, "生成流水线注册表为空：模块没被 import，这条守卫会永远绿"

    declared = {kind for spec in specs for kind in spec.recovery_kinds}
    missing = [kind for kind in kinds if kind not in declared]
    assert not missing, (
        f"这些生成 kind 没有任何模块声明负责恢复：{missing}。"
        "在 ModuleSpec.recovery_kinds 里声明（框架恢复），或提供自己的 startup"
    )

    for spec in specs:
        if spec.startup is not None or not spec.recovery_kinds:
            continue  # 模块自带恢复器，框架不插手
        for kind in spec.recovery_kinds:
            assert hasattr(get_pipeline(kind), "list_unfinished"), (
                f"模块 {spec.name} 依赖框架恢复 kind={kind}，但流水线没有 "
                "list_unfinished(session, limit)"
            )


def test_every_kind_with_recovery_has_a_periodic_reconcile() -> None:
    """声明了 `recovery_kinds` 的模块必须有对应的**周期巡检**。

    「有恢复能力」不等于「会恢复」：启动恢复只在**进程启动**时跑一次，
    用户不会为了一个卡住的任务去重启服务。task 与 image 各有 reconcile，
    model_driver 曾经没有 —— poll 链一断，记录就永久停在 running，
    前端一直转圈，而没有任何东西会再推进它。

    命名规则：周期任务名 = `<ModuleSpec.name>.reconcile`
    （task.reconcile / image.reconcile / model_driver.reconcile）。
    """
    from core.scheduler import periodic_jobs

    specs = discover_modules()  # 先发现：周期任务在模块 import 期注册
    registered = {job.name for job in periodic_jobs()}
    missing = [
        f"{spec.name}（期望周期任务 {spec.name}.reconcile）"
        for spec in specs
        if spec.recovery_kinds and f"{spec.name}.reconcile" not in registered
    ]
    assert not missing, (
        "这些 kind 声明了 recovery_kinds 却没有周期巡检，"
        f"链路一断就会永久卡住：{missing}"
    )


def test_every_kind_has_a_user_retry_exit() -> None:
    """`SUBMIT_UNKNOWN_MESSAGE` 写着「请核对后手动重试」，不能是空头支票。

    runner 对 submit_unknown 的记录一律判死，此后 `handle_submit` 的终态早退
    让它再也动不了；没有 retry 出口时这条记录永久死锁（R11-02 现象 A）。

    判据落在**行为**上：`tests/test_user_retry_exits.py` 的 `EXIT_CASES` 每个条目
    都是一次真实调用（造「提交结果未知」的现场 → 走用户点得到的入口 → 断言不抛
    Conflict），这里只对账「每个 kind 都有条目」。

    上一版用三个正则判文本，其中 `"retry_count" in text` 专为 template 加的：
    那个字段计的是**自动**重试，还在被拦下之前被 `schedule_state` 清零，连
    「用户点得动」都证明不了。于是守卫两边都 True，而 template 那条记录点一百次
    也只是同一句 Conflict（R14-01）——守卫验证「有没有」，没验证「通不通」。
    """
    from test_user_retry_exits import EXIT_CASES

    from api.discovery import active_modules
    from generation.pipeline import pipeline_kinds

    active_modules()  # 副作用：import 所有模块，填满 pipeline 注册表
    kinds = set(pipeline_kinds())
    assert kinds, "生成流水线注册表为空：模块没被 import，这条守卫会永远绿"

    missing = sorted(kinds - set(EXIT_CASES))
    assert not missing, (
        f"这些 kind 没有登记用户自救出口：{missing}。补一个能把「提交结果未知」"
        "放行的入口，并在 tests/test_user_retry_exits.py 的 EXIT_CASES 里登记"
    )
    stale = sorted(set(EXIT_CASES) - kinds)
    assert not stale, f"EXIT_CASES 里有已经不存在的 kind：{stale}"


# --------------------------------------------------------------------------- #
# 资产引用来源完备性：唯一「漏一处就静默永久丢数据」的扩展点
# --------------------------------------------------------------------------- #
#: 装着 v2 资产 id 的字段名。**精确匹配**，不做子串匹配 ——
#: `reference_ids` / `referenceIds`（模板封装的参考图）也是 v2 id，但它们是
#: `TemplatePackVersion` 自己的冻结快照字段，由 `template` 模块声明来源；
#: `reference_asset_ids` 则是已下线的 v1 列名（`assets` 表 2026-11-13 删除），
#: 留在集合里只会让这个字段名在守卫里继续「有意义」。
#:
#: 刻意**不含** `text_library_ids` / `textLibraryIds`：文本素材的快照冻结了正文
#: 本身，删掉资产既不影响历史展示，也不影响已经注入过的提示词。把它算成引用会
#: 让「用过一次的文案永远删不掉」——过度保护的结果是用户要求关掉整道闸，比漏保护更糟
#: （判据写在 `modules/image/library_references.py` 的 docstring 里）。
#:
#: 也**不含** `pack_id` / `extra_pack_ids`：那两个是模板库自己的
#: `TemplatePackVersion` 主键（`modules/template/schema.py`），与 v2 封装无关。
#: v2 封装（素材封装）已下线，这条轴随之消失。
_LIBRARY_REFERENCE_FIELDS = frozenset(
    {
        "reference_library_ids",
        "referenceLibraryIds",
    }
)


#: **只读投影**：字段名与「引用写入点」相同，但值是从别处读出来给界面看的，本文件
#: 既不持久化也不负责引用完整性。真正写入方在 `modules/image`，已单独声明来源。
#: 在这里列出来而不是让某个模块补一条假声明 —— 假声明会让删除保护多一个查不到
#: 实现的来源，反而更危险。
_REFERENCE_PROJECTIONS = {
    # `ImageFeedItem`：任务中心把 `image_jobs.reference_library_ids` 带出来，让前端
    # 把提示词里的 `{{Mixed N}}` 换成缩略图。这张 DTO 不落库。
    "core/ports/generation_feed.py",
}


def _library_reference_field_files() -> list[str]:
    """找出所有声明了「装着 v2 资产 id 的集合」字段的源码文件。

    只看模型/契约层的字段定义（赋值 + 精确名字匹配），不看读它的 checker。
    新增一处把 `library_assets.id` 存进自己表或 JSON 的模块，这个集合就会多一项。
    """
    found: set[str] = set()
    for path in _all_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.append(node.target.id)
            elif isinstance(node, ast.Assign):
                names.extend(t.id for t in node.targets if isinstance(t, ast.Name))
            if any(name in _LIBRARY_REFERENCE_FIELDS for name in names):
                found.add(_rel(path).as_posix())
                break
    return sorted(found)


def test_every_library_reference_writer_declares_a_source() -> None:
    """任何写入 v2 资产 id 的模块都必须在 ModuleSpec 里声明引用来源。

    v1 那条守卫（`test_every_asset_reference_writer_declares_a_source`）只看
    `assets.id`，v2 的 `library_assets.id` 完全不在它的视野里 —— 于是「模板/任务
    引用了某张 v2 图，用户把图彻底删掉」这条路一直是静默裂图。这条补上它。

    失败方向与 v1 一致：漏声明 → `ask_library_references()` 返回的映射里没有
    这个来源 → 删除照常成功 → 引用方裂图，不可逆且没有告警。
    """
    from api.discovery import active_modules

    specs = active_modules()
    declared = {
        source.location.split(":", 1)[0]
        for spec in specs
        for source in spec.library_reference_sources
    }
    by_module = {spec.name for spec in specs if spec.library_reference_sources}

    uncovered: list[str] = []
    for relative in _library_reference_field_files():
        if relative in _REFERENCE_PROJECTIONS:
            continue
        parts = relative.split("/")
        if parts[0] == "modules":
            if parts[1] not in by_module:
                uncovered.append(f"{relative}（模块 {parts[1]} 未声明来源）")
        elif relative not in declared:
            # core 层定义、被业务模块持久化的共享契约，必须由某个声明显式指认
            uncovered.append(f"{relative}（共享契约，没有任何来源声明指向它）")

    missing_files = sorted(path for path in declared if _resolve_logical(path) is None)
    details = uncovered + [f"声明指向不存在的文件：{path}" for path in missing_files]
    assert not details, (
        "v2 引用来源对账失败：\n"
        + "\n".join(f"  - {item}" for item in details)
        + "\n在对应模块的 ModuleSpec.library_reference_sources 里补声明，并在 "
        "core/ports/library_references.py 的聚合口注册实现；否则 v2 资产的彻底删除"
        "会放行一次不可逆的裂图。"
    )


def test_library_reference_sources_are_complete_after_discovery() -> None:
    """discover_modules 之后必须零缺口：v2 声明集合 ⊆ 已注册实现。"""
    from api.discovery import active_modules
    from core.ports import library_references as port

    port.reset_library_references()
    specs = active_modules()
    # 模块 import 期已注册过；测试间可能清空了全局表，这里按声明重新装配一次。
    for spec in specs:
        if spec.library_reference_sources:
            port.bind_library_reference_sources(spec.name, spec.library_reference_sources)
    assert port.declared_library_reference_sources(), "期望集合为空：没有模块声明 v2 引用来源"
    assert port.library_references_ready(), (
        f"v2 资产的彻底删除会被拒绝：{port.library_reference_gaps()}"
    )


# --------------------------------------------------------------------------- #
# 演示数据：`seed.py` 不许裸查别人的表
# --------------------------------------------------------------------------- #
#: 一条 SQL 里「后面跟表名」的关键字。只用于扫字符串字面量，不解析方言。
_SQL_TABLE = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+([a-z_][a-z0-9_]*)", re.IGNORECASE)


def _table_owners() -> dict[str, str]:
    """表名 → 拥有它的模块名（`library_assets` → `library`）。

    「拥有」按 ORM 类所在的包判定，而不是按表名前缀猜：`template_packs` 归
    `template`、`video_tasks` 归 `task`，前缀猜法在这两个上恰好都对，但
    `library_asset_generation` 一类跨概念的命名会立刻猜错。
    """
    from db import registry
    from db.base import Base

    registry.load_all_models()
    owners: dict[str, str] = {}
    for mapper in Base.registry.mappers:
        module = mapper.class_.__module__
        if not module.startswith("modules."):
            continue
        owners[mapper.local_table.name] = module.split(".")[1]
    return owners


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """所有 docstring 常量节点的 id。

    必须排除：本仓库的 docstring 会把「旧写法」当反例引在注释里
    （`seed.py` 就写着 `SELECT id FROM assets ...` 解释为什么删掉它）。
    不排除会把「解释为什么不该这么写」判成「正在这么写」。
    """
    found: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, "body", None)
        if not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            found.add(id(first.value))
    return found


def test_seed_hooks_do_not_query_other_modules_tables() -> None:
    """`modules/*/seed.py` 里不许出现「读别的模块的表」的 SQL。

    演示数据是模块之间**唯一**允许「随便造数据」的地方，所以它最容易长成
    「一条 SELECT 省事」。代价是：那个模块改名 / 换库 / 下线时，seed 静默失效
    （`app seed` 照常 exit 0，只是少了一半演示数据），而且删掉一个模块会让
    另一个模块的 seed 直接崩。

    `modules/template/seed.py` 曾经用 `SELECT id FROM assets WHERE category = ...`
    读素材库 v1——v2 没有 `category`，那条 SQL 在切换后会「查得动但查不到」，
    比报错更难发现。现在它走 `LibraryLookup.find_ids()`。

    真要读别人的数据就加端口（`core/ports/`），别写 SQL。
    """
    owners = _table_owners()
    assert owners, "表归属映射为空：ORM 模型没加载，这条守卫会永远绿"

    problems: list[str] = []
    for path in sorted(p for mdir in MODULE_DIRS for p in mdir.glob("*/seed.py")):
        module = path.parent.name
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in skip:
                continue
            for table in _SQL_TABLE.findall(node.value):
                owner = owners.get(table)
                if owner is not None and owner != module:
                    problems.append(
                        f"{_rel(path).as_posix()} 直接查了模块 {owner} 的表 {table}"
                    )
    assert not problems, (
        "演示数据绕过端口直查别人的表：\n"
        + "\n".join(f"  - {item}" for item in problems)
        + "\n改用对应的注入口（`core/ports/`）；端口缺能力就先扩端口，"
        "别在 seed 里写 SQL。"
    )


# --------------------------------------------------------------------------- #
# 事务边界
# --------------------------------------------------------------------------- #
def test_routers_do_not_manage_transactions() -> None:
    """路由只做协议转换：`commit()` / `rollback()` 属于 service。

    为什么值得一条架构守卫：`commit()` 出现在路由里时，「一个用例一次事务」就
    变成了「一次调用一次事务」，而事务范围决定了三件事能不能成立——
    ① outbox 的 `record()` 与业务行同事务；② 校验失败时不会留下半条数据；
    ③ 一个 service 方法被另一个方法复用时不会在中途提交。
    这类问题在 code review 里很容易被当成风格问题放过。
    """
    offenders: list[str] = []
    for path in _all_module_files():
        if path.name != "router.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr in {"commit", "rollback", "flush"}:
                offenders.append(
                    f"{_rel(path)}:{node.lineno} -> {node.func.attr}()"
                )
    assert not offenders, (
        "路由层出现事务操作（事务边界必须留在 service）：\n"
        + "\n".join(f"  - {item}" for item in offenders)
    )


def test_port_detection_does_not_depend_on_the_verb(tmp_path: Path) -> None:
    """守卫靠「机制」认注入口，不靠函数名喊什么。

    `core/ports/media.py` 最初写成 `bind_asset_lookup`。`bind_` 在本仓是
    「声明一个来源」的语义（`bind_asset_reference_sources`），不是「注册实现」；
    旧判据只看 `register_` / `set_` 前缀，于是这个文件既没进 `PORT_CATALOG`、
    也不被形状检查，结果「素材模块没装配」时 `app modules` 与 `doctor` 全绿，
    只有真正调用 prepare 才拿到 503。

    这条用例钉住「换个动词也照样认出来」，免得下次又靠命名约定兜底。
    """
    hand_rolled = tmp_path / "hand_rolled.py"
    hand_rolled.write_text(
        "_impl = None\n"
        "\n"
        "def bind_widget(port):\n"
        "    global _impl\n"
        "    _impl = port\n"
        "\n"
        "def has_widget():\n"
        "    return _impl is not None\n"
        "\n"
        "def reset_widget():\n"
        "    global _impl\n"
        "    _impl = None\n",
        encoding="utf-8",
    )
    assert _looks_like_port_module(hand_rolled), (
        "手写注册表（`_impl` 全局 + bind_/has_/reset_）也是注入口，"
        "识别不出来就意味着它不会出现在 app modules 与启动自检里"
    )


# --------------------------------------------------------------------------- #
# 守卫自身的有效性
#
# 上面几十条守卫的共同形状是「扫一遍，有问题就报」。它们的失效方式也一样：
# **扫不到东西时不报错**——目录改名、glob 改成不匹配当前布局、过滤条件写反，
# 结果都是「零个问题」，看起来和「全都没问题」完全一样。
#
# 这一类失败在本仓已经真实发生过 4 次：权限核对的 include 盲区、`require`
# 扫描的扁平 glob、注入口识别的动词依赖、限流策略只看 `app.routes`。
# 所以给每条扫描加一条「必须真的扫到东西」的元测试。阈值按当前规模取整，
# 缩小到这个数以下时先确认是重构还是退化了，再改数字。
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("layer", ["core", "db", "infra", "generation", "api", "modules"])
def test_layer_directories_are_scannable(layer: str) -> None:
    """层目录必须真的有 .py 文件，否则那几条「不许反向 import」的守卫是空的。"""
    files = _python_files(SRC / layer)
    assert files, f"{layer}/ 下扫描不到任何 .py：依赖方向守卫变成永远通过的检查"


def test_require_scan_is_not_vacuous() -> None:
    """`require(...)` 扫描要有产出。

    `_required_codes` 从 `glob` 换成 `rglob`、或者模块目录结构变化时，
    它可能一个调用都扫不到，而 `test_required_codes_are_declared_somewhere`
    会安静地绿着——守卫失效与守卫通过必须能被区分开。

    两个数都要看：调用**处数**（不受「用常量还是字面量」影响）和字面量**码数**
    （`require(PERM_READ)` 解不出来，所以 18 个字面量码是对的，别拿它跟 33 比）。
    """
    specs = discover_modules()
    calls = sum(1 for spec in specs for _ in _require_calls(_module_dir(spec.name)))
    codes = {code for spec in specs for code in _required_codes(_module_dir(spec.name))}

    assert calls >= 25, (
        f"只在源码里找到 {calls} 处 `require(...)` 调用（预期 ≥25）："
        "扫描口径退化了，路由权限守卫实际上没在检查"
    )
    assert len(codes) >= 15, f"只扫到 {len(codes)} 个字面量权限码（预期 ≥15）：解析口径变了"
    assert "library:read" in codes, "连确定以字面量出现的 library:read 都没扫到，文件定位有问题"


# --------------------------------------------------------------------------- #
# 版本字段的取值表达
#
# P2-2 之后，版本只有两种合法表达：**一个真实版本（≥1）** 或 **None（明确不校验）**。
# 0 不再是合法版本（入参层就 422），前端固定传 0 的老写法会直接被拒。
#
# 于是有两种新的错误写法要守住：
# - 写死 0：语义上已经失效，运行时才发现（422），不如编译期就被指出来；
# - `or` 兜底（`x or y`）：0 会被当成「没带」，而 0 已经非法——这行代码的真实
#   含义（没带就回落）被一个永远不成立的分支掩盖，回落逻辑从此静默失效。
#
# 这类缺口靠 review 抓不干净——写的人只会觉得「先留个 0 表示不关心」，
# 所以用机器守住。
# --------------------------------------------------------------------------- #
#: 会消费资产版本的入参模型 → 版本字段名
_VERSIONED_INPUTS = {
    "BulkIn": "expected_versions",
    "AssetPatchIn": "expected_version",
    "DraftDecisionIn": "expected_version",
    "ShareRequestIn": "expected_version",
    "ShareDecisionIn": "expected_version",
    "SetPurposeIn": "expected_version",
    "TextAssetUpdateIn": "expected_version",
    "TextAssetRestoreIn": "expected_version",
}


def _version_problems(path: Path) -> list[str]:
    """一个文件里「版本字段用错了表达」的问题清单。

    **不带版本不算问题**：不传就是 `None`，即「明确不校验」，是合法用法
    （单页操作没必要为了一个数字失败一次）。这条守卫只拦两种坏写法。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _base_name(node.func)
        field = _VERSIONED_INPUTS.get(name)
        if field is None:
            continue
        value = next((kw.value for kw in node.keywords if kw.arg == field), None)
        if value is None:
            continue
        if isinstance(value, ast.Constant) and value.value == 0:
            problems.append(
                f"{path.name}:{node.lineno} {name}() 的 {field} 写死 0"
                "（0 不是合法版本，入参层就会 422）"
            )
        elif isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
            problems.append(
                f"{path.name}:{node.lineno} {name}() 的 {field} 用了 `or` 兜底："
                "0 会被当成「没带」，改成显式的 None 判断"
            )
    return problems


def test_version_arguments_never_use_zero_or_or_fallbacks() -> None:
    """版本字段不得写死 0，也不得用 `or` 兜底。

    漏传版本 → 静默按「不校验」处理 → A 打开列表后 B 改了名，A 的批量改名会把
    B 的修改冲掉，且没有任何提示（REVIEW_2026-11-23 重要#5 / 一般#6）。
    """
    problems: list[str] = []
    checked = 0
    for path in _python_files(_module_dir("library")):
        found = _version_problems(path)
        checked += len(
            [
                node
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                if isinstance(node, ast.Call) and _base_name(node.func) in _VERSIONED_INPUTS
            ]
        )
        problems.extend(found)

    assert checked >= 3, (
        f"只扫到 {checked} 处版本化入参构造（预期 ≥3）：扫描口径退化了，"
        "这条守卫会永远绿"
    )
    assert not problems, "版本字段用错了表达：\n" + "\n".join(f"  - {p}" for p in problems)


def test_version_guard_catches_zero_and_or_fallbacks(tmp_path: Path) -> None:
    """守卫自身的自检：故意违规的样例必须被抓出来。"""
    sample = tmp_path / "sample.py"
    sample.write_text(
        # 合法：不带版本 = None = 明确不校验
        "AssetPatchIn(name='x')\n"
        # 违规①：写死 0
        "AssetPatchIn(name='x', expected_version=0)\n"
        # 违规②：`or` 兜底
        "AssetPatchIn(name='x', expected_version=version or 0)\n",
        encoding="utf-8",
    )
    problems = _version_problems(sample)
    assert len(problems) == 2, f"自检失败：应该抓到 2 处，实际 {problems}"


# --------------------------------------------------------------------------- #
# 对外错误字段不得写原始异常
#
# `str(exc)` 里可能有内部路径、SQL 片段、数据库连接串、上游地址。这些字段
# 会随列表/详情接口返回前端，等于开了一条信息泄露通道
# （REVIEW_2026-11-23 重要#3）。完整 traceback 只进日志。
# --------------------------------------------------------------------------- #
#: 常见的异常变量名
_EXCEPTION_NAMES = {"exc", "e", "err", "error", "exception"}


def _error_field_problems(path: Path) -> list[str]:
    """一个文件里「把原始异常写进对外错误字段」的问题清单。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(
            isinstance(target, ast.Attribute) and target.attr == "error" for target in node.targets
        ):
            continue
        value = node.value
        if isinstance(value, ast.Call) and _base_name(value.func) == "str":
            for arg in value.args:
                if isinstance(arg, ast.Name) and arg.id.lower() in _EXCEPTION_NAMES:
                    problems.append(f"{path.name}:{node.lineno} str({arg.id}) 写进了对外错误字段")
        elif isinstance(value, ast.JoinedStr):
            names = {
                inner.id
                for part in value.values
                if isinstance(part, ast.FormattedValue)
                for inner in ast.walk(part.value)
                if isinstance(inner, ast.Name)
            }
            if names & _EXCEPTION_NAMES:
                problems.append(
                    f"{path.name}:{node.lineno} f-string 里带了异常变量，写进了对外错误字段"
                )
    return problems


def test_outward_error_fields_never_carry_the_raw_exception() -> None:
    """对外错误字段只能写用户文案，不能写 `str(exc)`。

    `record.error` / `job.error` 这类字段会随接口返回前端。
    """
    problems: list[str] = []
    checked = 0
    for path in _all_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip = _docstring_nodes(tree)
        checked += sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and id(node) not in skip
            and any(
                isinstance(target, ast.Attribute)
                and target.attr == "error"
                for target in node.targets
            )
        )
        problems.extend(_error_field_problems(path))

    assert checked >= 3, (
        f"只扫到 {checked} 处对外错误字段赋值（预期 ≥3）：扫描口径退化了，"
        "这条守卫会永远绿"
    )
    assert not problems, "对外错误字段写进了原始异常：\n" + "\n".join(f"  - {p}" for p in problems)


def test_error_field_guard_catches_a_raw_exception(tmp_path: Path) -> None:
    """守卫自身的自检：故意违规的样例必须被抓出来。"""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "try:\n"
        "    pass\n"
        "except Exception as exc:\n"
        "    record.error = str(exc)\n"
        "    job.error = f'打包失败：{exc}'\n"
        "    other.error = '正常文案'\n",
        encoding="utf-8",
    )
    problems = _error_field_problems(sample)
    assert len(problems) == 2, f"自检失败：应该抓到 2 处，实际 {problems}"


# --------------------------------------------------------------------------- #
# 供应商隔离（阶段 2 / L2）
# --------------------------------------------------------------------------- #

#: 供应商名（小写匹配）。公共层的**代码**里出现任何一个 = 硬编码。
#:
#: 框架公共层不认识供应商：认识 = 加一个供应商就得改公共文件。
#: 供应商自己（`drivers/`、`libtv/`）当然认识 —— 那是它的本分。
#:
#: `echo` 不在其中：它是通用英文词，当供应商名匹配必然误报；它是「零配置占位
#: 驱动」，不构成耦合。
VENDOR_NAME_PARTS: tuple[str, ...] = ("libtv", "bailian", "agnes", "grsai", "百炼")

#: 供应商私有目录：这些目录里的代码**本来就该**认识供应商。
VENDOR_PRIVATE_DIRS: tuple[str, ...] = (
    "modules/model_driver/drivers",  # 各供应商的驱动实现
    "modules/model_driver/libtv",  # LibTV 私有实现
)

#: 已知命中点的豁免：(文件, 供应商名) → 允许的**最多**条数。
#:
#: 清单制豁免，不是「这些文件随便写」：超过上限照样红（新增硬编码立刻暴露），
#: 降到上限以下也不红（重构不该被守卫拦着）。
#:
#: **永久豁免**（是内容，不是耦合）：
#:   - `image/seed.py`：演示数据里的模型名 —— 产品内容，不是接口耦合。
#:   - `task/schema.py`：字段说明文案里举供应商的例子（设计文档 B5 同类：
#:     文档式耦合，不是代码耦合）。
#:   - `task/service.py`：对外展示的模型/服务名（如「LibTV · 智能去字幕」）。
#:
#: **临时豁免**（真耦合，带退出条件）：
#:   - `model_driver/cli.py`：CLI 命令名与话术（退出条件：命令改为由驱动自报，
#:     或随阶段 3 的 `registry.refresh()` 一起迁）。
#:   - `model_driver/generic_inputs.py`：直接调供应商私有的引用解析函数
#:     （退出条件：通用输入层不再认识供应商私有函数）。
#:   - `model_driver/receipts.py`：历史回执没有 `provider` 字段时的默认归属
#:     （退出条件：存量回执全部带 `provider` 后删掉这个兜底）。
KNOWN_VENDOR_REFERENCES: dict[tuple[str, str], int] = {
    # 公开的一次性验证码回填页走匿名豁免表：键就是真实路由路径，必须写出供应商名
    ("api/ratelimit_policy.py", "libtv"): 1,
    ("modules/model_driver/cli.py", "libtv"): 12,
    ("modules/model_driver/cli.py", "bailian"): 3,
    ("modules/model_driver/generic_inputs.py", "libtv"): 3,
    ("modules/model_driver/receipts.py", "bailian"): 1,
    ("modules/image/seed.py", "agnes"): 2,
    ("modules/task/schema.py", "libtv"): 2,
    ("modules/task/service.py", "libtv"): 2,
}


def _vendor_hits(path: Path) -> list[tuple[str, int, str]]:
    """(供应商名, 行号, 命中摘要) —— 代码级的供应商名出现点。

    **注释与 docstring 不算**：注释里提到某个供应商是「文档式耦合」（设计文档
    B5 明确豁免），docstring 里引用旧写法是在解释「为什么不该那么写」。
    AST 天然不含注释，只要把 docstring 排除掉即可。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = _docstring_nodes(tree)
    hits: list[tuple[str, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in skip:
                continue
            text = node.value
        elif isinstance(node, ast.Name):
            text = node.id
        elif isinstance(node, ast.Attribute):
            text = node.attr
        elif isinstance(node, ast.arg):
            text = node.arg
        elif isinstance(node, ast.keyword):
            if not node.arg:
                continue
            text = node.arg
        else:
            continue
        for vendor in VENDOR_NAME_PARTS:
            if vendor.lower() in text.lower():
                hits.append((vendor, node.lineno, text[:60]))
                break
    return hits


def test_public_code_does_not_hardcode_vendor_names() -> None:
    """公共层的代码里不许出现供应商名（阶段 2 / L2 的回归守卫）。

    阶段 2 消掉的 B1–B4 就是这条守卫要钉住的东西：`__init__.py` 里写死的
    作业名、`schema.py` / `router.py` 里写死的供应商端点与出参、
    `core/config.py` 里带供应商别名的字段 —— 公共层一旦重新认识供应商，
    「加一个供应商不用改公共文件」就废了。
    """
    problems: list[str] = []
    scanned = 0
    for path in sorted(_all_files()):
        rel = _rel(path).as_posix()
        if any(rel.startswith(prefix) for prefix in VENDOR_PRIVATE_DIRS):
            continue
        scanned += 1
        hits = _vendor_hits(path)
        for vendor in sorted({hit[0] for hit in hits}):
            vendor_hits = [hit for hit in hits if hit[0] == vendor]
            limit = KNOWN_VENDOR_REFERENCES.get((rel, vendor), 0)
            for _vendor, lineno, text in vendor_hits[limit:]:
                problems.append(
                    f"{rel}:{lineno}: 公共层出现供应商名 {vendor}（{text!r}）"
                )

    assert scanned >= 200, (
        f"只扫到 {scanned} 个公共文件（预期 ≥200）：扫描口径坏了，这条守卫会永远绿"
    )
    assert not problems, (
        "公共层硬编码了供应商名（框架不该认识供应商）：\n"
        + "\n".join(f"  - {p}" for p in problems)
    )


def test_vendor_guard_catches_a_violation(tmp_path: Path) -> None:
    """守卫自身的自检：故意违规的样例必须被抓出来。

    口径退化的守卫最危险 —— 它会永远绿。「扫得到供应商名」这件事本身必须被
    验证，否则上面那条守卫可能在扫空气。
    """
    sample = tmp_path / "sample.py"
    sample.write_text(
        "'''模块 docstring 里提 libtv 也不算'''\n"
        "NAME = 'libtv'\n"
        "\n"
        "\n"
        "def build():\n"
        "    '''函数 docstring 里提 libtv 也不算'''\n"
        "    return LibTvSettings()\n"
        "\n"
        "\n"
        "# 注释里提 libtv 不算（文档式耦合豁免）\n",
        encoding="utf-8",
    )
    hits = _vendor_hits(sample)
    assert len(hits) == 2, f"自检失败：应抓到 2 处（常量 + 名称），实际 {hits}"


# --------------------------------------------------------------------------- #
# 混剪范围配置的唯一读取入口（ticket 06 / AC4）
#
# 「候选池解析、文件夹深度校验、默认子树开关都走同一访问器」这句话只靠
# `scope_config.py` 的 docstring 是守不住的：ticket 04/02 的消费方最省事的写法
# 就是 `get_resolver().effective("MIXCUT_SCOPE_MAX_POOL")`，那一刻页面上改了值、
# 行为不变，而且没有任何报错 —— 运维页变成装饰。所以在这里钉住字面量出现的位置。
# --------------------------------------------------------------------------- #
#: 四个范围配置键
_SCOPE_CONFIG_KEYS = (
    "MIXCUT_SCOPE_MAX_POOL",
    "MIXCUT_SCOPE_MAX_MANUAL",
    "MIXCUT_FOLDER_MAX_DEPTH",
    "MIXCUT_FOLDER_INCLUDE_DESCENDANTS",
)

#: 唯一允许出现这四个键字面量的两个文件：运维页清单（声明 + 校验）与访问器
#: （语义 + 默认值）。两份声明是「业务模块不许互相 import」下的被迫例外，
#: 由 `tests/test_mixcut_scope_config.py` 的守卫对账；但**读取点**只该有一个。
SCOPE_KEY_DECLARATION_FILES = frozenset(
    {
        "modules/model_driver/runtime_config.py",
        "modules/mixcut/scope_config.py",
    }
)


def _scope_key_hits(path: Path) -> list[str]:
    """一个文件里出现的范围配置键（`键:行号`）。"""
    return [
        f"{key}:{index}"
        for key in _SCOPE_CONFIG_KEYS
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if key in line
    ]


def test_scope_config_keys_only_appear_in_the_declaration_files() -> None:
    """范围配置键不许出现在第三个文件里（消费方必须走 `get_scope_limits()`）。

    失败方向是静默的：多一个读取点不会报错，只会让「哪个值说了算」变成两个答案，
    而 OPS 页上的数字从此不再等于行为。
    """
    missing = sorted(
        name for name in SCOPE_KEY_DECLARATION_FILES if _resolve_logical(name) is None
    )
    assert not missing, f"豁免清单指向不存在的文件（扫描口径变了）：{missing}"

    problems: list[str] = []
    scanned = 0
    for path in sorted(_all_files()):
        rel = _rel(path).as_posix()
        scanned += 1
        if rel in SCOPE_KEY_DECLARATION_FILES:
            continue
        problems.extend(f"{rel}:{hit}" for hit in _scope_key_hits(path))

    assert scanned >= 200, (
        f"只扫到 {scanned} 个源码文件（预期 ≥200）：扫描口径坏了，这条守卫会永远绿"
    )
    assert not problems, (
        "范围配置键出现在了声明/访问器以外的文件里：\n"
        + "\n".join(f"  - {p}" for p in problems)
        + "\n消费方应调用 modules.mixcut.scope_config.get_scope_limits()，"
        "直接读 resolver 会让运维页改成装饰"
    )


def test_scope_config_key_guard_catches_a_violation(tmp_path: Path) -> None:
    """守卫自身的自检：故意违规的样例必须被抓出来。

    口径退化的守卫最危险 —— 它会永远绿。这里验证「扫得到键字面量」本身。
    """
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from infra.runtime_settings.resolve import get_resolver\n"
        "\n"
        "def pool_limit():\n"
        "    return int(get_resolver().effective('MIXCUT_SCOPE_MAX_POOL', '5000')[0])\n"
        "\n"
        "def unrelated():\n"
        "    return 'MIXCUT_NOT_A_SCOPE_KEY'\n",
        encoding="utf-8",
    )
    hits = _scope_key_hits(sample)
    assert len(hits) == 1, f"自检失败：应抓到 1 处（第二行那个键不在清单里），实际 {hits}"
