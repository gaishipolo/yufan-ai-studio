#!/usr/bin/env python3
r"""规则与档案守卫：AGENTS.md 行数、模块地图 YAML、ADR 模板/索引。

用法：cd api 后运行 .\.venv\Scripts\python.exe ..\scripts\check_agents.py
CI：.github/workflows/ci.yml 的 docs-guard job，失败即阻断。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
AGENTS_MAX_LINES = 21
REQUIRED_AGENTS_HEADINGS = ("## 本地验证", "## 文档路标")
REQUIRED_AGENTS_POINTERS = (
    "docs/CODE_STYLE.md",
    "docs/modules.yaml",
    "docs/adr/README.md",
    "docs/agents/",
)
ADR_NAME_RE = re.compile(r"^(\d{4})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
ADR_REF_RE = re.compile(r"\b(\d{4}-[a-z0-9]+(?:-[a-z0-9]+)*\.md)\b")
NEW_ADR_FROM = 21
NEW_ADR_SECTIONS = ("## 背景", "## 决策", "## 否决的替代方案", "## 后果")


def check_agents(root: Path) -> list[str]:
    path = root / "AGENTS.md"
    if not path.is_file():
        return ["AGENTS.md 不存在"]
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    lines = text.splitlines()
    if len(lines) > AGENTS_MAX_LINES:
        errors.append(
            f"AGENTS.md 共 {len(lines)} 行，超过上限 {AGENTS_MAX_LINES} 行；"
            "细节请移到 docs/CODE_STYLE.md，这里只留定位、验证与文档路标"
        )
    for heading in REQUIRED_AGENTS_HEADINGS:
        if heading not in text:
            errors.append(f"AGENTS.md 缺少章节：{heading}")
    for pointer in REQUIRED_AGENTS_POINTERS:
        if pointer not in text:
            errors.append(f"AGENTS.md 缺少路标：{pointer}")
    return errors


def _check_paths(
    root: Path, owner: str, field: str, values: Any, *, allow_string: bool = False
) -> list[str]:
    errors: list[str] = []
    if allow_string and isinstance(values, str):
        values = [values]
    if not isinstance(values, list) or not values:
        return [f"{owner}.{field} 必须是非空列表"]
    for value in values:
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{owner}.{field} 含非字符串或空路径：{value!r}")
            continue
        target = root / value
        if not target.exists():
            errors.append(f"{owner}.{field} 路径不存在：{value}")
    return errors


def check_module_map(root: Path) -> list[str]:
    path = root / "docs/modules.yaml"
    if not path.is_file():
        return ["docs/modules.yaml 不存在"]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return [f"docs/modules.yaml 解析失败：{exc}"]
    if not isinstance(data, dict):
        return ["docs/modules.yaml 顶层必须是映射"]
    errors: list[str] = []
    if data.get("version") != 1:
        errors.append("docs/modules.yaml 的 version 必须为 1")

    caps = data.get("capabilities")
    if not isinstance(caps, list) or not caps:
        errors.append("docs/modules.yaml 缺少非空的 capabilities 列表")
        caps = []
    seen: set[str] = set()
    for index, cap in enumerate(caps):
        owner = f"capabilities[{index}]"
        if not isinstance(cap, dict):
            errors.append(f"{owner} 必须是映射")
            continue
        cid = cap.get("id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"{owner}.id 必须是非空字符串")
        elif cid in seen:
            errors.append(f"{owner}.id 重复：{cid}")
        else:
            seen.add(cid)
            owner = f"capability[{cid}]"
        for field in ("name", "purpose", "reuse_hint"):
            value = cap.get(field)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{owner}.{field} 必须是非空字符串")
        errors.extend(_check_paths(root, owner, "packages", cap.get("packages")))
        errors.extend(_check_paths(root, owner, "entrypoints", cap.get("entrypoints")))
        if "docs" in cap:
            docs = cap.get("docs")
            if not isinstance(docs, list) or not docs:
                errors.append(f"{owner}.docs 如提供必须是非空列表")
            else:
                errors.extend(_check_paths(root, owner, "docs", docs))

    products = data.get("products")
    if not isinstance(products, list) or not products:
        errors.append("docs/modules.yaml 缺少非空的 products 列表")
        products = []
    seen_products: set[str] = set()
    for index, product in enumerate(products):
        owner = f"products[{index}]"
        if not isinstance(product, dict):
            errors.append(f"{owner} 必须是映射")
            continue
        pid = product.get("id")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"{owner}.id 必须是非空字符串")
        elif pid in seen_products:
            errors.append(f"{owner}.id 重复：{pid}")
        else:
            seen_products.add(pid)
            owner = f"product[{pid}]"
        if not isinstance(product.get("name"), str) or not product["name"].strip():
            errors.append(f"{owner}.name 必须是非空字符串")
        for field in ("backend_modules", "frontend_src"):
            value = product.get(field)
            if not isinstance(value, str) or not (root / value).exists():
                errors.append(f"{owner}.{field} 路径不存在：{value!r}")
        modules = product.get("modules")
        if not isinstance(modules, list) or not modules:
            errors.append(f"{owner}.modules 必须是非空列表")
            continue
        backend = product.get("backend_modules")
        if isinstance(backend, str):
            for mod in modules:
                if not isinstance(mod, str) or not (root / backend / mod / "__init__.py").is_file():
                    errors.append(f"{owner}.modules 含不存在的后端模块：{mod!r}")
    return errors


def check_adrs(root: Path) -> list[str]:
    adr_dir = root / "docs/adr"
    if not adr_dir.is_dir():
        return ["docs/adr 目录不存在"]
    errors: list[str] = []
    template = adr_dir / "TEMPLATE.md"
    if not template.is_file():
        errors.append("docs/adr/TEMPLATE.md 不存在")
    else:
        template_text = template.read_text(encoding="utf-8")
        for section in ("## 背景", "## 决策", "## 否决的替代方案", "## 后果"):
            if section not in template_text:
                errors.append(f"docs/adr/TEMPLATE.md 缺少章节：{section}")

    readme = adr_dir / "README.md"
    if not readme.is_file():
        return errors + ["docs/adr/README.md 不存在"]
    readme_text = readme.read_text(encoding="utf-8")

    adr_files = sorted(p for p in adr_dir.glob("*.md") if p.name not in ("README.md", "TEMPLATE.md"))
    numbered: list[tuple[int, Path]] = []
    for path in adr_files:
        match = ADR_NAME_RE.match(path.name)
        if not match:
            errors.append(f"ADR 文件名不符合 NNNN-kebab-case.md：{path.name}")
            continue
        numbered.append((int(match.group(1)), path))
    for number, path in numbered:
        content = path.read_text(encoding="utf-8")
        first_line = content.splitlines()[0] if content.splitlines() else ""
        if not first_line.startswith(f"# ADR-{number:04d}"):
            errors.append(f"{path.name} 首行应为 '# ADR-{number:04d}…'，实际：{first_line!r}")
        if "状态" not in content:
            errors.append(f"{path.name} 缺少状态行")
        if path.name not in readme_text:
            errors.append(f"{path.name} 未登记到 docs/adr/README.md 索引")
        if number >= NEW_ADR_FROM:
            for section in NEW_ADR_SECTIONS:
                if section not in content:
                    errors.append(f"{path.name} 缺少章节：{section}")

    numbers = [number for number, _ in numbered]
    expected = list(range(1, len(numbers) + 1))
    if numbers != expected:
        errors.append(f"ADR 编号必须从 0001 连续递增，当前为：{numbers}")
    for referenced in sorted(set(ADR_REF_RE.findall(readme_text))):
        if not (adr_dir / referenced).is_file():
            errors.append(f"docs/adr/README.md 引用了不存在的 ADR：{referenced}")
    return errors


def check(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    errors.extend(check_agents(root))
    errors.extend(check_module_map(root))
    errors.extend(check_adrs(root))
    return errors


def main() -> int:
    errors = check()
    if errors:
        print("规则与档案校验失败：", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    agents_lines = len((ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines())
    print(f"规则与档案校验通过：AGENTS.md {agents_lines}/{AGENTS_MAX_LINES} 行；模块地图与 ADR 索引正常")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
