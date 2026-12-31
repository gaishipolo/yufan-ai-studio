"""脚本库（编导成稿）出入参：字段与前端 schema.ts 一一对应（camelCase）。

状态机（ADR-0030）：
draft（草稿）→ pending_review（待审）→ changes_requested（需改）→ approved（通过）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime
from modules.teardown.schema import ScriptBriefIn

ScriptStatus = Literal["draft", "pending_review", "changes_requested", "approved"]


class CreativeScriptShotReferenceIn(CamelModel):
    """分镜行左侧展示的参考来源：报告的一段或一个镜头，可带插入/拖入的句子原文。"""

    report_id: str = Field(default="", max_length=32)
    item_id: str = Field(default="", max_length=32)
    kind: Literal["segment", "shot"] = "shot"
    shot_id: str = Field(default="", max_length=40)
    #: 报告内镜头序号（从 1 起；0 = 未指定，只按 shotId 定位）
    shot_index: int = Field(default=0, ge=0, le=9999)
    #: 报告内结构段落 index（从 0 起）
    segment_index: int = Field(default=0, ge=0, le=9999)
    label: str = Field(default="", max_length=80)
    #: 插入/拖入的参考句子原文（前端在整镜口播原文里高亮这一句）
    excerpt: str = Field(default="", max_length=500)


class CreativeScriptShotIn(CamelModel):
    """一个分镜。字段沿用翻拍脚本 `ScriptBodyIn` 的口径（voiceover / visualPrompt /
    speaker / durationSec），另加「段落」—— 段落名来自结构段落词表。"""

    index: int = Field(default=1, ge=1, le=999)
    segment: str = Field(default="", max_length=40)
    duration_sec: float = Field(default=3.0, ge=0, le=600)
    speaker: str = Field(default="", max_length=40)
    voiceover: str = Field(default="", max_length=2000)
    visual_prompt: str = Field(default="", max_length=2000)
    #: 从句式样本插入的行标「参考」；改写完由编导清除，提交审核时提示仍带标记的行
    reference: bool = False
    #: 这一行左侧的参考来源；空 = 暂无参考（可从「找参考」拖一条进来填充）
    reference_source: CreativeScriptShotReferenceIn | None = None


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


class CreativeScriptReferenceOut(CreativeScriptReferenceIn):
    """引用出参：多两个派生字段 —— 来源视频标题、是否已因报告重拆而失效。"""

    item_title: str = ""
    stale: bool = False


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


class CreativeScriptVideoIn(CamelModel):
    """把成片关联到脚本（成片用柚柚兔 videoId）。"""

    video_ids: list[str] = Field(default_factory=list, max_length=50)


class CreativeScriptEffectOut(CamelModel):
    """脚本级效果：关联成片在区间内的聚合（口径与复盘一致，不落指标列）。

    `matched_count < video_count` 表示有关联成片没匹配上投放数据 —— 界面必须标注
    「关联 n 条，不代表全部投放」。ROI 只展示、不参与排序（实测 ROI 检不出差异）。
    """

    video_count: int = 0
    matched_count: int = 0
    cost: float = 0.0
    pay: float = 0.0
    roi: float | None = None
    plays: int = 0
    rate_3s: float | None = None
    rate_5s: float | None = None
    rate_10s: float | None = None
    passed: int = 0
    pass_base: int = 0
    start_date: str = ""
    end_date: str = ""


class CreativeScriptVideoOut(CamelModel):
    """脚本关联的一条成片（含档案名与区间内指标）。"""

    video_id: str
    file_name: str = ""
    author_name: str = ""
    launch_status_text: str = ""
    cost: float = 0.0
    pay: float = 0.0
    roi: float | None = None
    rate_3s: float | None = None
    passed: bool | None = None
    #: 是否匹配到投放数据（没有的成片不计入聚合，只列名单）
    matched: bool = True


class CreativeScriptOut(CamelModel):
    id: str
    owner_id: str = ""
    owner_name: str = ""
    title: str = ""
    category: str = ""
    body: CreativeScriptBodyIn = Field(default_factory=CreativeScriptBodyIn)
    status: ScriptStatus = "draft"
    references: list[CreativeScriptReferenceOut] = Field(default_factory=list)
    #: 已关联成片数
    video_count: int = 0
    effect: CreativeScriptEffectOut = Field(default_factory=CreativeScriptEffectOut)
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ScriptCommentIn(CamelModel):
    """一条批注：落在某个分镜行（1 起，0 = 整条脚本）。"""

    shot_index: int = Field(default=0, ge=0, le=999)
    text: str = Field(default="", max_length=1000)


class ScriptReviewIn(CamelModel):
    """审核动作：通过 / 退回修改，可同时带若干条分镜行批注。"""

    action: Literal["approve", "request_changes"]
    comments: list[ScriptCommentIn] = Field(default_factory=list, max_length=50)
    note: str = Field(default="", max_length=200)


class ScriptCommentOut(CamelModel):
    id: str
    shot_index: int = 0
    text: str = ""
    author_id: str = ""
    author_name: str = ""
    created_at: UtcDateTime


class ScriptStatusLogOut(CamelModel):
    id: str
    from_status: str = ""
    to_status: str = ""
    actor_id: str = ""
    actor_name: str = ""
    note: str = ""
    created_at: UtcDateTime


TaskStatus = Literal["queued", "in_progress", "submitted", "cancelled"]
TaskKind = Literal["shoot", "edit"]


class ScriptTaskCreateIn(CamelModel):
    """派发任务：执行方是固定的两个环节（shoot = 拍摄 · AI 生成，edit = 剪辑 · 混剪工作台）。"""

    kind: TaskKind
    due_date: str = Field(default="", max_length=10)
    note: str = Field(default="", max_length=200)


class ScriptTaskUpdateIn(CamelModel):
    status: TaskStatus | None = None
    due_date: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=200)


class ScriptTaskLogOut(CamelModel):
    id: str
    from_status: str = ""
    to_status: str = ""
    actor_id: str = ""
    actor_name: str = ""
    note: str = ""
    created_at: UtcDateTime


class ScriptTaskOut(CamelModel):
    id: str
    script_id: str
    #: shoot（拍摄 · AI 生成）| edit（剪辑 · 混剪工作台）
    kind: TaskKind = "shoot"
    due_date: str = ""
    #: queued（待拍）| in_progress（拍摄中）| submitted（已交片）| cancelled（已取消）
    status: TaskStatus = "queued"
    note: str = ""
    created_by: str = ""
    created_at: UtcDateTime
    updated_at: UtcDateTime
    logs: list[ScriptTaskLogOut] = Field(default_factory=list)


class CreativeScriptDetailOut(CreativeScriptOut):
    """详情 = 列表项 + 关联成片清单 + 批注 + 状态流水 + 派发任务。"""

    videos: list[CreativeScriptVideoOut] = Field(default_factory=list)
    comments: list[ScriptCommentOut] = Field(default_factory=list)
    status_logs: list[ScriptStatusLogOut] = Field(default_factory=list)
    tasks: list[ScriptTaskOut] = Field(default_factory=list)


class DuplicateCheckLineIn(CamelModel):
    """实时查重的一行台词（写作台分镜）。"""

    shot_index: int = Field(default=0, ge=0, le=999)
    segment: str = Field(default="", max_length=40)
    voiceover: str = Field(default="", max_length=2000)


class DuplicateCheckIn(CamelModel):
    """实时查重入参：当前脚本 id（排除自己）+ 待查的台词行。"""

    script_id: str = Field(default="", max_length=32)
    lines: list[DuplicateCheckLineIn] = Field(default_factory=list, max_length=100)


class DuplicateMatchOut(CamelModel):
    """一条撞车候选：库内脚本分镜（script）或拆解报告句子（sentence）。"""

    kind: str = "sentence"
    similarity: float = 0.0
    text: str = ""
    script_id: str = ""
    script_title: str = ""
    shot_index: int = 0
    segment: str = ""
    report_id: str = ""
    item_id: str = ""
    item_title: str = ""
    segment_label: str = ""
    sentence_index: int = 0


class DuplicateLineResultOut(CamelModel):
    shot_index: int = 0
    matches: list[DuplicateMatchOut] = Field(default_factory=list)


class DuplicateCheckOut(CamelModel):
    items: list[DuplicateLineResultOut] = Field(default_factory=list)


class AssembleBriefIn(ScriptBriefIn):
    """拼装生成入参的 brief：限长，避免任意长的文本原样进付费模型提示词。

    不直接给 `ScriptBriefIn` 加约束：读取历史 brief 也要 `model_validate`，
    旧数据里的长文本不能把读路径打 500；给入参单独收紧即可。
    """

    product_name: str = Field(default="", max_length=80)
    selling_points: str = Field(default="", max_length=1000)
    audience: str = Field(default="", max_length=500)
    extra: str = Field(default="", max_length=1000)
    insight_notes: list[str] = Field(default_factory=list, max_length=20)


class CreativeScriptAssembleIn(CamelModel):
    """拼装生成：选中的段落模块（可跨成片）+ 产品 brief。"""

    module_ids: list[str] = Field(min_length=1, max_length=20)
    brief: AssembleBriefIn = Field(default_factory=AssembleBriefIn)


class ScriptComparisonWinnerOut(CamelModel):
    """同结构赢家：同结构、消耗过复盘门槛（¥500）的成片里前 3 秒播放率最高的一条。"""

    report_id: str
    item_id: str
    item_title: str = ""
    #: 赢家开头首句（来自句子索引）
    text: str = ""
    segment_label: str = ""
    cost: float = 0.0
    rate_3s: float | None = None
    rate_5s: float | None = None
    rate_10s: float | None = None


class ScriptComparisonOut(CamelModel):
    """同结构对照：我的开头 vs 同结构赢家；没有样本时 status 非 ok，不编造。"""

    #: ok（有对照）| no_structure（脚本还没选段落）| no_sample（没有同结构对照样本）
    status: str = "no_sample"
    mine_text: str = ""
    mine_segment: str = ""
    #: 我的前 3 秒播放率 = 脚本关联成片按播放量加权的聚合；未关联成片为空
    mine_rate_3s: float | None = None
    mine_matched: bool = False
    winner: ScriptComparisonWinnerOut | None = None
    #: 我的 - 赢家（百分点）；任一方没有数据时为空
    diff_3s: float | None = None
    start_date: str = ""
    end_date: str = ""


class CreativeScriptListOut(CamelModel):
    items: list[CreativeScriptOut] = Field(default_factory=list)
    total: int = 0
