"""把运维页的 `GENERATION_*` 运行时配置应用到进程内的全局 `Settings`。

`generation/runner.py` 与 task pipeline 读的是 `settings.generation_*`（进程启动时
环境变量/默认值已进 Settings 单例）。运维页把这六个键写进 `runtime_settings` 后，
本模块在 resolver 刷新快照时把库里的值写回**同一个单例**：保存的副本下一次读取即
生效，不重启；其它副本靠 revision 轮询各自收敛（约 1–2 秒）。

优先级保持「环境变量 > 数据库 > 默认值」：`os.environ` 里有这个键就跳过
（Settings 启动时已经取了环境变量值，页面也会把它标成只读）。环境变量没有、库里
也没有时**不动** Settings（保持默认值，或测试里 monkeypatch 过的值）；库里曾有、
后来被清空（页面留空恢复默认）则重置回 `Settings` 的字段默认值。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from core.config import Settings, get_settings
from core.logging import get_logger

logger = get_logger(__name__)

#: 运行时配置键 → (Settings 字段名, 解析器)。键名 = 环境变量名 = runtime_settings.key。
_KEYS: tuple[tuple[str, str, type], ...] = (
    ("GENERATION_POLL_INTERVAL_SEC", "generation_poll_interval_sec", float),
    ("GENERATION_MAX_POLLS", "generation_max_polls", int),
    ("GENERATION_TIMEOUT_SEC", "generation_timeout_sec", int),
    ("GENERATION_MAX_WALL_CLOCK_SEC", "generation_max_wall_clock_sec", int),
    ("GENERATION_PERSIST_TIMEOUT_SEC", "generation_persist_timeout_sec", int),
    ("GENERATION_THROTTLE_DELAYS", "generation_throttle_delays", str),
)
#: 当前由数据库覆盖的键：覆盖行被删除时要靠它知道该回退到默认值。
_applied: set[str] = set()


def _coerce(attr: str, raw: str, kind: type) -> Any:
    """把库里的字符串转成 Settings 字段该有的类型；非法值抛 ValueError。"""
    text = raw.strip()
    if kind is str:
        return text
    number: float
    if kind is int:
        if not text.isdigit():
            raise ValueError("不是正整数")
        number = int(text)
    else:
        number = float(text)
    if not (number > 0):
        raise ValueError("必须大于 0")
    return number


def apply_generation_overrides(values: Mapping[str, str]) -> None:
    """resolver 快照刷新后调用：按「环境变量 > 数据库 > 默认值」更新 Settings 单例。"""
    live = get_settings()
    for key, attr, kind in _KEYS:
        if key in os.environ:
            # 环境变量优先：Settings 启动/重载时已取 env 值，数据库覆盖不生效。
            continue
        if key not in values:
            if key in _applied:
                setattr(live, attr, Settings.model_fields[attr].default)
                _applied.discard(key)
            continue
        try:
            coerced = _coerce(attr, values[key], kind)
        except (TypeError, ValueError):
            logger.warning("运行时配置 %s 的值无法解析，按默认值生效", key)
            setattr(live, attr, Settings.model_fields[attr].default)
            _applied.discard(key)
            continue
        setattr(live, attr, coerced)
        _applied.add(key)


def reset_generation_overrides() -> None:
    """测试 / resolver 重置用：把应用过的键恢复为 Settings 字段默认值。"""
    live = get_settings()
    for key, attr, _kind in _KEYS:
        if key in _applied:
            setattr(live, attr, Settings.model_fields[attr].default)
    _applied.clear()


__all__ = ["apply_generation_overrides", "reset_generation_overrides"]
