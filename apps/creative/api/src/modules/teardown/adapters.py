"""拆解适配器注册表与执行器（Phase 6.2）。

- 固定目录（TEARDOWN_ADAPTER_DIR）+ 管理员放置：每个子目录含 adapter.json 清单与入口脚本；
- 启用状态存 <root>/_state.json（仅管理员接口可改，示例默认关闭）；
- 输入只读证据目录（base.json / input.json），输出 JSON 按 kind 校验；
- 脚本 sha256 摘要绑定版本：expected_digest 不匹配即拒绝；
- 子进程超时、输出大小上限（POSIX 下另设内存上限）、只读工作目录。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.config import get_settings
from core.logging import get_logger
from core.redact import redact_text

logger = get_logger(__name__)

ADAPTER_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
OUTPUT_KINDS = frozenset(
    {"summary", "shots", "segment", "vision", "function_tag", "selling_point", "answers"}
)
DEFAULT_TIMEOUT_SEC = 30
MAX_TIMEOUT_SEC = 300
DEFAULT_MAX_OUTPUT_BYTES = 1024 * 1024
SAMPLE_NAMES = ("structure", "vision")


class AdapterError(RuntimeError):
    """适配器不可用 / 执行失败 / 输出不合法。"""


class AdapterNotFound(AdapterError):
    """适配器不存在或清单无效。"""


class AdapterDisabled(AdapterError):
    """适配器未启用。"""


class AdapterDigestMismatch(AdapterError):
    """适配器脚本摘要与期望不一致（脚本在领取 / 建批后发生变化）。"""


class AdapterTimeout(AdapterError):
    """适配器执行超时。"""


class AdapterOutputError(AdapterError):
    """适配器输出超过上限或未通过结构校验。"""


@dataclass(frozen=True, slots=True)
class AdapterInfo:
    name: str
    version: str
    kind: str
    description: str
    entry: str
    enabled: bool
    ready: bool
    reason: str
    sha256: str
    admin_only: bool
    timeout_sec: int
    memory_mb: int
    max_output_bytes: int
    path: str


def adapter_root() -> Path:
    raw = str(getattr(get_settings(), "teardown_adapter_dir", "") or "").strip()
    return Path(raw) if raw else Path("var/teardown-adapters")


def _state_path() -> Path:
    return adapter_root() / "_state.json"


def _load_state() -> dict[str, bool]:
    path = _state_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): bool(v) for k, v in data.items()}


def _save_state(state: dict[str, bool]) -> None:
    root = adapter_root()
    root.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
    )


def _read_manifest(path: Path) -> tuple[dict[str, Any] | None, str]:
    manifest_path = path / "adapter.json"
    if not manifest_path.is_file():
        return None, "缺少 adapter.json"
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"adapter.json 解析失败：{type(exc).__name__}"
    if not isinstance(data, dict):
        return None, "adapter.json 必须是对象"
    return data, ""


def _inspect_dir(path: Path, state: dict[str, bool]) -> AdapterInfo:
    name = path.name
    manifest, error = _read_manifest(path)
    if manifest is None:
        return AdapterInfo(
            name=name,
            version="",
            kind="",
            description="",
            entry="",
            enabled=False,
            ready=False,
            reason=error,
            sha256="",
            admin_only=True,
            timeout_sec=DEFAULT_TIMEOUT_SEC,
            memory_mb=0,
            max_output_bytes=DEFAULT_MAX_OUTPUT_BYTES,
            path=str(path),
        )
    version = str(manifest.get("version") or "").strip()
    kind = str(manifest.get("kind") or "").strip()
    entry = str(manifest.get("entry") or "adapter.py").strip()
    description = str(manifest.get("description") or "").strip()[:200]
    admin_only = bool(manifest.get("admin_only", True))
    try:
        timeout_sec = max(
            1, min(MAX_TIMEOUT_SEC, int(manifest.get("timeout_sec") or DEFAULT_TIMEOUT_SEC))
        )
    except (TypeError, ValueError):
        timeout_sec = DEFAULT_TIMEOUT_SEC
    try:
        memory_mb = max(0, int(manifest.get("memory_mb") or 256))
    except (TypeError, ValueError):
        memory_mb = 256
    try:
        max_output_bytes = max(
            1024,
            min(8 * 1024 * 1024, int(manifest.get("max_output_bytes") or DEFAULT_MAX_OUTPUT_BYTES)),
        )
    except (TypeError, ValueError):
        max_output_bytes = DEFAULT_MAX_OUTPUT_BYTES
    reason = ""
    if not ADAPTER_NAME_RE.match(name):
        reason = "目录名不合法（需小写字母开头，允许 a-z0-9_-，2–32 位）"
    elif manifest.get("name") and str(manifest.get("name")) != name:
        reason = "清单 name 与目录名不一致"
    elif not version:
        reason = "缺少 version"
    elif kind not in OUTPUT_KINDS:
        reason = f"不支持的 kind：{kind or '空'}"
    elif not entry or ".." in entry or "/" in entry.replace("\\", "/").strip("/"):
        reason = "entry 不合法"
    entry_path = path / entry
    if not reason and not entry_path.is_file():
        reason = "入口脚本不存在"
    sha256 = ""
    if not reason:
        try:
            sha256 = hashlib.sha256(entry_path.read_bytes()).hexdigest()
        except OSError:
            reason = "入口脚本不可读"
    ready = not reason
    enabled = bool(state.get(name, manifest.get("enabled", False)))
    return AdapterInfo(
        name=name,
        version=version,
        kind=kind,
        description=description,
        entry=entry,
        enabled=enabled,
        ready=ready,
        reason=reason,
        sha256=sha256,
        admin_only=admin_only,
        timeout_sec=timeout_sec,
        memory_mb=memory_mb,
        max_output_bytes=max_output_bytes,
        path=str(path),
    )


def list_adapters() -> list[AdapterInfo]:
    root = adapter_root()
    if not root.is_dir():
        return []
    state = _load_state()
    infos: list[AdapterInfo] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        infos.append(_inspect_dir(child, state))
    return infos


def get_adapter(name: str) -> AdapterInfo | None:
    if not ADAPTER_NAME_RE.match(name or ""):
        return None
    root = adapter_root()
    path = root / name
    if not path.is_dir():
        return None
    return _inspect_dir(path, _load_state())


def adapter_digest(name: str) -> str:
    if not name:
        return ""
    info = get_adapter(name)
    return info.sha256 if info is not None and info.ready else ""


def adapter_ready(name: str) -> tuple[bool, str]:
    info = get_adapter(name)
    if info is None:
        return False, f"适配器不存在：{name}"
    if not info.ready:
        return False, info.reason or "适配器未就绪"
    if not info.enabled:
        return False, "适配器未启用"
    return True, ""


def set_adapter_enabled(name: str, enabled: bool) -> AdapterInfo:
    info = get_adapter(name)
    if info is None:
        raise AdapterNotFound(f"适配器不存在：{name}")
    if enabled and not info.ready:
        raise AdapterError(f"适配器未就绪：{info.reason}")
    state = _load_state()
    state[name] = bool(enabled)
    _save_state(state)
    updated = get_adapter(name)
    assert updated is not None
    return updated


def seed_sample_adapters() -> list[str]:
    """把自带示例（structure / vision）放到适配器目录，默认不启用；返回新写入的目录名。"""
    root = adapter_root()
    root.mkdir(parents=True, exist_ok=True)
    sample_root = Path(__file__).resolve().parent / "adapter_samples"
    created: list[str] = []
    for name in SAMPLE_NAMES:
        src = sample_root / name
        dst = root / name
        if not src.is_dir():
            continue
        if not (dst / "adapter.py").is_file() or not (dst / "adapter.json").is_file():
            dst.mkdir(parents=True, exist_ok=True)
            for item in ("adapter.json", "adapter.py"):
                if (src / item).is_file():
                    shutil.copyfile(src / item, dst / item)
            created.append(name)
    if created and not _state_path().is_file():
        _save_state({name: False for name in SAMPLE_NAMES})
    return created


# ---------------- 输出校验 ----------------


def validate_adapter_output(kind: str, data: Any) -> Any:
    """按 kind 校验适配器输出；不合法抛 AdapterOutputError。"""
    if kind == "summary":
        if not isinstance(data, dict) or not any(
            k in data for k in ("summary", "patterns", "learnings")
        ):
            raise AdapterOutputError("summary 输出需为对象且包含 summary / patterns / learnings")
        if "summary" in data and not isinstance(data.get("summary"), str):
            raise AdapterOutputError("summary.summary 必须是字符串")
        return data
    if kind == "shots":
        items = data.get("shots") if isinstance(data, dict) else data
        if not isinstance(items, list) or not all(
            isinstance(item, dict) and "index" in item for item in items
        ):
            raise AdapterOutputError("shots 输出需为镜头对象数组（含 index）")
        return data
    if kind == "segment":
        items = data.get("segments") if isinstance(data, dict) else data
        if not isinstance(items, list) or not all(
            isinstance(item, dict) and "index" in item and "start_sec" in item and "end_sec" in item
            for item in items
        ):
            raise AdapterOutputError("segment 输出需为段落数组（含 index / start_sec / end_sec）")
        return data
    if kind == "vision":
        items = data.get("shots") if isinstance(data, dict) else data
        if (
            not isinstance(items, list)
            or not items
            or not all(
                isinstance(item, dict)
                and "index" in item
                and any(k in item for k in ("fields", "elements", "transcript", "on_screen_text"))
                for item in items
            )
        ):
            raise AdapterOutputError(
                "vision 输出需为非空镜头数组（含 index 与 fields/elements 等）"
            )
        return data
    if kind == "function_tag":
        items = data.get("tags") if isinstance(data, dict) else data
        if not isinstance(items, list) or not all(isinstance(item, (str, dict)) for item in items):
            raise AdapterOutputError("function_tag 输出需为标签数组")
        return data
    if kind == "selling_point":
        if isinstance(data, str):
            return data
        value = data.get("selling_points") if isinstance(data, dict) else data
        if not isinstance(value, (str, list)):
            raise AdapterOutputError("selling_point 输出需为字符串或字符串数组")
        return data
    if kind == "answers":
        if not isinstance(data, dict) or not isinstance(data.get("answers"), (dict, list)):
            raise AdapterOutputError("answers 输出需为对象且包含 answers 对象/数组")
        return data
    raise AdapterOutputError(f"不支持的输出类型：{kind}")


def _limit_resources(memory_mb: int) -> Any:
    if os.name == "nt" or memory_mb <= 0:
        return None

    def apply() -> None:
        try:
            import importlib

            resource_mod = importlib.import_module("resource")
            setrlimit = getattr(resource_mod, "setrlimit", None)
            limit_as = getattr(resource_mod, "RLIMIT_AS", None)
            if setrlimit is not None and limit_as is not None:
                limit = memory_mb * 1024 * 1024
                setrlimit(limit_as, (limit, limit))
        except Exception:  # noqa: BLE001 - 资源限制失败不阻断执行
            pass

    return apply


async def run_adapter(
    name: str,
    *,
    base: Mapping[str, Any],
    input_data: Mapping[str, Any],
    expected_digest: str = "",
) -> dict[str, Any]:
    """执行适配器：只读证据目录 + 输出校验 + 摘要校验 + 超时/输出/内存上限。"""
    info = get_adapter(name)
    if info is None:
        raise AdapterNotFound(f"适配器不存在：{name}")
    if not info.ready:
        raise AdapterError(f"适配器未就绪：{info.reason}")
    if not info.enabled:
        raise AdapterDisabled(f"适配器未启用：{name}")
    if expected_digest and expected_digest != info.sha256:
        raise AdapterDigestMismatch("适配器脚本摘要不匹配（脚本已变化），请换新版本名或重新领取")
    entry = Path(info.path) / info.entry
    with tempfile.TemporaryDirectory(prefix="teardown-adapter-") as folder:
        root = Path(folder)
        evidence = root / "evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "base.json").write_text(
            json.dumps(dict(base), ensure_ascii=False, default=str), encoding="utf-8"
        )
        (evidence / "input.json").write_text(
            json.dumps(dict(input_data), ensure_ascii=False, default=str), encoding="utf-8"
        )
        output_path = root / "output.json"
        for file_path in (evidence / "base.json", evidence / "input.json"):
            with suppress(OSError):
                os.chmod(file_path, 0o444)
        with suppress(OSError):
            os.chmod(evidence, 0o555)
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(entry),
            str(evidence),
            str(output_path),
            cwd=str(evidence),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_limit_resources(info.memory_mb),
        )
        try:
            _stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=float(info.timeout_sec)
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise AdapterTimeout(f"适配器执行超时（{info.timeout_sec}s）") from exc
        if proc.returncode != 0:
            detail = redact_text((stderr or b"").decode("utf-8", "replace"), 200)
            raise AdapterError(f"适配器执行失败（退出码 {proc.returncode}）：{detail}")
        if not output_path.is_file():
            raise AdapterOutputError("适配器没有产出 output.json")
        size = output_path.stat().st_size
        if size > info.max_output_bytes:
            raise AdapterOutputError(f"适配器输出超过上限（{size} > {info.max_output_bytes} 字节）")
        try:
            data = json.loads(output_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AdapterOutputError("适配器输出不是合法 JSON") from exc
        validate_adapter_output(info.kind, data)
        return {
            "name": info.name,
            "kind": info.kind,
            "sha256": info.sha256,
            "output": data,
        }
