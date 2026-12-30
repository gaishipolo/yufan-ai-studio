"""脚本库（编导成稿）出入参：字段与前端 schema.ts 一一对应（camelCase）。

状态机（ADR-0030）：draft（草稿）→ pending_review（待审）→ changes_requested（需改）→ approved（通过）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

ScriptStatus = Literal["draft", "pending_review", "changes_requested", "approved"]


class CreativeScriptShotIn(CamelModel):
    """一个分镜。字段沿用翻拍脚本 `ScriptBodyIn` 的口径（voiceover / visualPrompt /
    speaker / durationSec），另加「段落」—— 段落名来自结构段落词表。"""

    index: int = Field(default=1, ge=1, le=999)
    segment: str = Field(default="", max_length=40)
    duration_sec: float = Field(default=3.0, ge=0, le=600)
    speaker: str = Field(default="", max_length=40)
    voiceover: str = Field(default="", max_length=2000)
    visual_prompt: str = Field(default="", max_length=2000)


class CreativeScriptBodyIn(CamelModel):
    shots: list[CreativeScriptShotIn] = Field(default_factory=list, max_length=200)


class CreativeScriptReferenceIn(CamelModel):
    """从拆解报告引用的段落 / 镜头（带出处；报告重拆后由 04 标失效）。"""

    report_id: str = Field(default="", max_length=32)
    item_id: str = Field(default="", max_length=32)
    kind: Literal["segment", "shot"] = "segment"
    shot_id: str = Field(default="", max_length=40)
    segment_index: int = Field(default=0, ge=0)
    label: str = Field(default="", max_length=80)
    excerpt: str = Field(default="", max_length=500)


class CreativeScriptCreateIn(CamelModel):
    title: str = Field(default="", max_length=160)
    category: str = Field(default="", max_length=40)
    body: CreativeScriptBodyIn = Field(default_factory=CreativeScriptBodyIn)
    references: list[CreativeScriptReferenceIn] = Field(default_factory=list, max_length=50)


class CreativeScriptUpdateIn(CamelModel):
    title: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=40)
    body: CreativeScriptBodyIn | None = None
    references: list[CreativeScriptReferenceIn] | None = Field(default=None, max_length=50)


class CreativeScriptCopyIn(CamelModel):
    title: str | None = Field(default=None, max_length=160)


class CreativeScriptOut(CamelModel):
    id: str
    owner_id: str = ""
    owner_name: str = ""
    title: str = ""
    category: str = ""
    body: CreativeScriptBodyIn = Field(default_factory=CreativeScriptBodyIn)
    status: ScriptStatus = "draft"
    references: list[CreativeScriptReferenceIn] = Field(default_factory=list)
    #: 已关联成片数（脚本级效果聚合在 02 接入）
    video_count: int = 0
    created_at: UtcDateTime
    updated_at: UtcDateTime


class CreativeScriptListOut(CamelModel):
    items: list[CreativeScriptOut] = Field(default_factory=list)
    total: int = 0
