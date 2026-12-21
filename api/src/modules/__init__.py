"""业务模块包（公共模块 + 产品模块合并）。

公共模块在 `api/src/modules`；产品模块在 `apps/<product>/api/src/modules`。
本文件在三个源码根里内容相同：无论哪个根先被 import，都把全部根挂进
`__path__`，使 `import modules.<name>` 与 `pkgutil` 扫描都能看到它们；
按产品筛选由 `api.discovery` 依据 `APP_PRODUCTS` 完成。
"""

from __future__ import annotations

from pathlib import Path

_here = Path(__file__).resolve().parent
_root = _here
while _root.parent != _root and not (_root / "api" / "src" / "modules").is_dir():
    _root = _root.parent
_candidates = [
    _root / "api" / "src" / "modules",
    *sorted((_root / "apps").glob("*/api/src/modules")),
]
for _candidate in _candidates:
    if _candidate.is_dir() and str(_candidate) not in __path__:
        __path__.append(str(_candidate))
