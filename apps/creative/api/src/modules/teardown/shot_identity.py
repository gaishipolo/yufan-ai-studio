"""镜头稳定编号：拆分/重排不影响其他镜头的引用。

报告里的 index 是展示顺序（1 起连续），每次拆分都会变化；shot_id 是镜头创建时分配、
之后不再变化的编号。脚本选择、拆分父子关系都用 shot_id 识别镜头。
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any


def new_shot_id() -> str:
    return uuid.uuid4().hex[:12]


def ensure_shot_ids(payload: dict[str, Any]) -> None:
    """给缺少 shot_id 的旧报告/镜头补稳定编号（原地修改，旧数据按 legacy-序号 持久化）。"""
    shots = payload.get("shots")
    if not isinstance(shots, list):
        return
    seen: set[str] = set()
    for position, shot in enumerate(shots, start=1):
        if not isinstance(shot, dict):
            continue
        try:
            index = int(shot.get("index") or position)
        except (TypeError, ValueError):
            index = position
        sid = str(shot.get("shot_id") or "").strip()
        if not sid or sid in seen:
            sid = f"legacy-{index}"
            suffix = 0
            while sid in seen:
                suffix += 1
                sid = f"legacy-{index}-{suffix}"
            shot["shot_id"] = sid
        seen.add(sid)


def shot_id_of(shot: Mapping[str, Any]) -> str:
    return str(shot.get("shot_id") or "").strip()


def shot_id_or_legacy(shot: Mapping[str, Any]) -> str:
    sid = shot_id_of(shot)
    if sid:
        return sid
    try:
        return f"legacy-{int(shot.get('index') or 0)}"
    except (TypeError, ValueError):
        return "legacy-0"


def find_shot_by_id(payload: Mapping[str, Any], shot_id: str) -> dict[str, Any] | None:
    target = shot_id.strip()
    if not target:
        return None
    for shot in payload.get("shots") or []:
        if isinstance(shot, dict) and shot_id_of(shot) == target:
            return shot
    return None
