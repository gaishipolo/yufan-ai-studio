"""模板帧候选批次的 HTTP 契约（入参严格、出参 camelCase）。"""

from __future__ import annotations

from pydantic import Field

from core.schema import CamelModel, UtcDateTime
from modules.template_pack.spec_schema import StrictIn


class FrameBatchIn(StrictIn):
    """创建候选批次：`version` 缺省取当前发布版本；`slotValues` 给各目标参考图槽 1 张图。"""

    version: int | None = Field(default=None, ge=1)
    slot_values: dict[str, list[str]] = Field(default_factory=dict)


class FrameBatchSelectIn(StrictIn):
    """选择候选：`{frameSlotKey: candidateId}`（只允许 succeeded 候选）。"""

    selections: dict[str, str] = Field(default_factory=dict)


class FrameBatchRetryIn(StrictIn):
    """重试失败候选；`candidateIds` 为空 = 全部失败候选。"""

    candidate_ids: list[str] = Field(default_factory=list)


class FrameCandidateOut(CamelModel):
    id: str
    frame_slot_key: str
    frame_index: int
    candidate_index: int
    status: str
    image_job_id: str | None = None
    mime_type: str = ""
    size_bytes: int = 0
    width: int = 0
    height: int = 0
    error: str = ""
    attempts: int = 0
    created_at: UtcDateTime
    updated_at: UtcDateTime


class FrameBatchFrameOut(CamelModel):
    frame_slot_key: str
    frame_index: int
    time_sec: float
    target_slot_keys: list[str] = Field(default_factory=list)
    prompt: str
    candidates: list[FrameCandidateOut] = Field(default_factory=list)


#: 计划里的别名（同形）。
FrameFrameOut = FrameBatchFrameOut


class FrameBatchOut(CamelModel):
    id: str
    spec_key: str
    spec_version: int
    status: str
    image_model: str
    candidate_count: int
    owner_id: str
    error: str = ""
    selections: dict[str, str] = Field(default_factory=dict)
    frames: list[FrameBatchFrameOut] = Field(default_factory=list)
    created_at: UtcDateTime
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
    expires_at: UtcDateTime | None = None
