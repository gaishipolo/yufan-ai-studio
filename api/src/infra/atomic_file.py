"""原子写文本文件：同目录临时文件 + fsync + 原子替换。

`.env` 这类配置由运维/备份脚本一起读，保存时不能悄悄改写权限，也不能让
「崩溃在 replace 前后」留下半截内容。两处调用（LLM 供应商、模型驱动）共用
这一份实现，避免一处修了另一处没修。
"""

from __future__ import annotations

import os
import tempfile
from contextlib import suppress
from pathlib import Path

__all__ = ["atomic_write_text"]


def atomic_write_text(
    path: Path,
    text: str,
    *,
    prefix: str = ".env-tmp-",
) -> None:
    """写 `text` 到 `path`；保留原文件权限，并在 POSIX 上 fsync 目录项。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        mode = None
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            # mkstemp 固定 0600；不还原会让「服务写完一次，备份脚本就读不到」。
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
        _fsync_dir(path.parent)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp_name)
        raise


def _fsync_dir(directory: Path) -> None:
    if os.name == "nt":  # Windows 不支持对目录 open/fsync
        return
    fd = None
    try:
        fd = os.open(directory, os.O_RDONLY)
        os.fsync(fd)
    except OSError:
        pass
    finally:
        if fd is not None:
            with suppress(OSError):
                os.close(fd)