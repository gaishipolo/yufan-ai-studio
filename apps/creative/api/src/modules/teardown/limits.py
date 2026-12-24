"""拆解模块的护栏配置（Phase 4 D-1）：上传大小、拆解时长、柚柚兔原片上限统一出口。

默认值保持改造前行为：上传 200MB、拆解 1–180 秒、柚柚兔原片 200MB / 180 秒；
全部可通过环境变量覆盖（字段名大写，例如 TEARDOWN_MAX_UPLOAD_MB=500）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.config import get_settings


@dataclass(frozen=True, slots=True)
class TeardownLimits:
    max_upload_mb: int
    max_upload_bytes: int
    max_duration_sec: float
    youyou_max_original_mb: int
    youyou_max_bytes: int
    youyou_max_duration_sec: float
    upload_part_mb: int
    upload_part_bytes: int
    upload_session_ttl_sec: int
    youyou_lan_fetch: bool
    youyou_lan_cidrs: tuple[str, ...]

    def out(self) -> dict[str, Any]:
        return {
            "max_upload_mb": self.max_upload_mb,
            "max_upload_bytes": self.max_upload_bytes,
            "max_duration_sec": self.max_duration_sec,
            "youyou_max_original_mb": self.youyou_max_original_mb,
            "youyou_max_bytes": self.youyou_max_bytes,
            "youyou_max_duration_sec": self.youyou_max_duration_sec,
            "upload_part_mb": self.upload_part_mb,
            "upload_part_bytes": self.upload_part_bytes,
            "upload_session_ttl_hours": self.upload_session_ttl_sec // 3600,
        }


def get_limits() -> TeardownLimits:
    settings = get_settings()
    cidrs = tuple(
        part.strip()
        for part in str(settings.teardown_youyou_lan_cidrs or "").split(",")
        if part.strip()
    )
    return TeardownLimits(
        max_upload_mb=int(settings.teardown_max_upload_mb),
        max_upload_bytes=int(settings.teardown_max_upload_mb) * 1024 * 1024,
        max_duration_sec=float(settings.teardown_max_duration_sec),
        youyou_max_original_mb=int(settings.teardown_youyou_max_original_mb),
        youyou_max_bytes=int(settings.teardown_youyou_max_original_mb) * 1024 * 1024,
        youyou_max_duration_sec=float(settings.teardown_youyou_max_duration_sec),
        upload_part_mb=int(settings.teardown_upload_part_mb),
        upload_part_bytes=int(settings.teardown_upload_part_mb) * 1024 * 1024,
        upload_session_ttl_sec=int(settings.teardown_upload_session_ttl_hours) * 3600,
        youyou_lan_fetch=bool(settings.teardown_youyou_lan_fetch),
        youyou_lan_cidrs=cidrs,
    )
