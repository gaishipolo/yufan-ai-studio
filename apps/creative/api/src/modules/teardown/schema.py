"""创意拆解出入参：字段名与前端 entities/teardown/model/types.ts 一一对应（camelCase）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

TagStage = Literal["opening", "middle", "ending"] | None
TagPurpose = Literal["structure", "video", "shot"]
SelectionMode = Literal["single", "multi"]
ReportStatus = Literal["queued", "running", "succeeded", "failed"]


class TeardownTagOut(CamelModel):
    id: str
    group_id: str
    name: str
    stage: TagStage = None
    sort_order: int = 0
    active: bool = True


class TagGroupWithTagsOut(CamelModel):
    id: str
    name: str
    purpose: TagPurpose
    selection_mode: SelectionMode = "multi"
    ai_selectable: bool = True
    sort_order: int = 0
    tags: list[TeardownTagOut] = Field(default_factory=list)


class TemplateShotFieldOut(CamelModel):
    key: str
    label: str
    type: Literal["text", "list"] = "text"
    instruction: str = ""


class TemplateVideoFieldOut(CamelModel):
    key: str
    label: str
    type: Literal["text", "list"] = "text"
    source: Literal["text", "audio"] = "text"
    badge: Literal["", "ai_guess", "ai_draft"] = ""
    instruction: str = ""


class TeardownRuleParamsOut(CamelModel):
    """拆解规则参数（全部可空 / 有默认；缺省时等价于改造前的行为）。"""

    #: ffmpeg scdet 场景阈值（0–100，默认 9）
    scene_threshold: float | None = None
    #: 最短镜头秒数（默认 0.8）
    min_seconds: float | None = None
    #: 单镜头最长时长秒数（默认 15）；超过时按口播句子边界拆分（无口播时均分兜底）
    max_seconds: float | None = None
    #: 单帧抽帧位置（0–1，旧写法；frame_positions 非空时忽略）
    frame_position: float | None = None
    #: 抽帧位置数组（0–1，最多 6 个，默认 [0.15, 0.5, 0.85]）
    frame_positions: list[float] = Field(default_factory=list)
    #: 强制切点（秒，升序去重，最多 20 个）
    anchors: list[float] = Field(default_factory=list)
    #: 是否做语音转写（默认 True）
    asr: bool = True
    #: 指定语种（空 = 自动）
    language: str = ""
    #: 补充关注问题（追加进分析指导占位符，最多 10 条）
    questions: list[str] = Field(default_factory=list)
    #: 适配器名（Phase 6.2；空 = 不使用适配器）
    adapter: str = ""


class TeardownTemplateSpecOut(CamelModel):
    name: str
    description: str = ""
    analysis_guidance: str = ""
    structure_instruction: str = ""
    shot_fields: list[TemplateShotFieldOut] = Field(default_factory=list)
    video_fields: list[TemplateVideoFieldOut] = Field(default_factory=list)
    video_tag_group_ids: list[str] = Field(default_factory=list)
    shot_tag_group_id: str = ""
    #: 拆解规则参数（Phase 2；老模板无此字段时按默认值）
    params: TeardownRuleParamsOut = Field(default_factory=TeardownRuleParamsOut)


class TemplateOut(CamelModel):
    id: str
    name: str
    description: str = ""
    spec: TeardownTemplateSpecOut
    built_in: bool = False
    revision: int = 1
    #: 当前配置下模板能不能直接跑（缺视觉/文本模型、语音转写未配置时为 False；仅提示）
    ready: bool = True
    ready_reason: str = ""


class TagRefOut(CamelModel):
    tag_id: str
    name: str


class StructureSegmentOut(CamelModel):
    index: int
    start_sec: float
    end_sec: float
    tag_id: str | None = None
    label: str = ""
    stage: TagStage = None


class ReportEvidenceRefOut(CamelModel):
    """逐镜头证据引用（结论回指）。

    claim 结论 / source 来源 / quote 证据原文 / verified 是否经程序核对。
    """

    claim: str = ""
    source: str = ""  # ocr | transcript | frame
    quote: str = ""
    frame_index: int = 0
    verified: bool = False


class ReportTranscriptLineOut(CamelModel):
    """逐句台词行（带说话人/声线标注，可在报告页人工修改）。"""

    start_sec: float = 0.0
    end_sec: float = 0.0
    original: str = ""
    zh: str = ""
    speaker: str = ""
    voice: str = ""
    speaker_label: str = ""


class ReportShotOut(CamelModel):
    index: int
    #: 镜头稳定编号：拆分/重排后不变，脚本选择与拆分父子关系用它识别镜头
    shot_id: str = ""
    start_sec: float
    end_sec: float
    segment_index: int = 0
    transcript_original: str = ""
    transcript_zh: str = ""
    transcript_lines: list[ReportTranscriptLineOut] = Field(default_factory=list)
    on_screen_text: list[str] = Field(default_factory=list)
    proven_selling_points: str = ""
    function_tags: list[TagRefOut] = Field(default_factory=list)
    fields: dict[str, str] = Field(default_factory=dict)
    #: 视觉模型输出的结构化元素类别（主体 / 场景 / 动作 / 人物细分）；旧报告为空对象
    elements: dict[str, str] = Field(default_factory=dict)
    #: 结论回指证据（Phase 3）：ocr / transcript 已自动核对，frame 为画面描述无法自动核对
    evidence_refs: list[ReportEvidenceRefOut] = Field(default_factory=list)
    keyframe_seed: str = ""
    keyframe_url: str = ""
    #: 单镜头视觉分析失败、字段为占位；可对报告发起「补跑失败镜头」
    vision_failed: bool = False


class TranscriptSegmentOut(CamelModel):
    start_sec: float
    end_sec: float
    original: str = ""
    zh: str = ""


class VideoFieldValueOut(CamelModel):
    key: str
    label: str
    type: Literal["text", "list"] = "text"
    source: Literal["text", "audio"] = "text"
    badge: Literal["", "ai_guess", "ai_draft", "manual"] = ""
    value: str | list[str] | None = None
    #: 结论回指（Phase 3）：该整条字段依据的镜头号（从 1 开始；模型给出后经程序过滤）
    evidence_shots: list[int] = Field(default_factory=list)


class VideoTagGroupValueOut(CamelModel):
    group_id: str
    group_name: str
    selection_mode: SelectionMode = "multi"
    ai_selectable: bool = True
    tags: list[TagRefOut] = Field(default_factory=list)


class TeardownManualEditShotOut(CamelModel):
    index: int
    fields: list[str] = Field(default_factory=list)
    proven_selling_points: bool = False
    on_screen_text: bool = False
    #: 段落归属是否被人工改过（旧数据无此键按 False 处理）
    segment_index: bool = False
    #: 人工改过说话人的逐句行下标（0 起）
    transcript_speakers: list[int] = Field(default_factory=list)


class TeardownManualEditsOut(CamelModel):
    at: str = ""
    by: str = ""
    video_fields: list[str] = Field(default_factory=list)
    shots: list[TeardownManualEditShotOut] = Field(default_factory=list)


class ReportAsrOut(CamelModel):
    """本次拆解实际使用的语音识别信息（供详情页展示与排查）。"""

    status: str = "unknown"  # ok | failed | skipped | unknown
    provider: str = ""  # local / 云端供应商名（如 minimax）
    model: str = ""  # 上游模型名（如 asr-1.0 / small）
    model_version: str = ""
    degraded: bool = False
    error: str = ""


class ReportSplitRecordOut(CamelModel):
    """单镜头重新拆解记录：原镜头按断点拆成哪些新镜头。"""

    parent_shot_id: str = ""
    parent_index: int = 0
    shot_ids: list[str] = Field(default_factory=list)
    breakpoints: list[float] = Field(default_factory=list)


class ReportResultOut(CamelModel):
    transcript_language: str = ""
    translated: bool = False
    asr: ReportAsrOut = Field(default_factory=ReportAsrOut)
    transcript_segments: list[TranscriptSegmentOut] = Field(default_factory=list)
    shots: list[ReportShotOut] = Field(default_factory=list)
    structure_segments: list[StructureSegmentOut] = Field(default_factory=list)
    video_fields: list[VideoFieldValueOut] = Field(default_factory=list)
    video_tags: list[VideoTagGroupValueOut] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    manual_edits: TeardownManualEditsOut | None = None
    split_shots: list[ReportSplitRecordOut] = Field(default_factory=list)


class TeardownLlmCallUsageOut(CamelModel):
    stage: str = ""
    shot_index: int | None = None
    requested_model: str = ""
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float | None = None
    ok: bool = True
    fallback: bool = False


class TeardownLlmStageUsageOut(CamelModel):
    stage: str = ""
    calls: int = 0
    failed_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float | None = None
    unpriced_calls: int = 0


class TeardownReportUsageRunOut(CamelModel):
    kind: str = "analyze"
    at: str = ""
    calls: list[TeardownLlmCallUsageOut] = Field(default_factory=list)
    stages: list[TeardownLlmStageUsageOut] = Field(default_factory=list)
    total_tokens: int = 0
    cost: float | None = None
    unpriced_calls: int = 0


class TeardownReportUsageOut(CamelModel):
    version: int = 1
    runs: list[TeardownReportUsageRunOut] = Field(default_factory=list)
    stages: list[TeardownLlmStageUsageOut] = Field(default_factory=list)
    total_tokens: int = 0
    cost: float | None = None
    unpriced_calls: int = 0


class ReportOut(CamelModel):
    id: str
    item_id: str
    template_id: str
    template_revision: int = 1
    template_name: str = ""
    template_snapshot: TeardownTemplateSpecOut
    status: ReportStatus
    stage: str
    error_message: str = ""
    created_at: UtcDateTime
    finished_at: UtcDateTime | None = None
    models: str = ""
    usage: int | None = None
    contract_digest: str = ""
    #: 分阶段用量与费用明细（老报告为空）
    usage_detail: TeardownReportUsageOut | None = None
    progress_pct: int = 0
    shots_done: int = 0
    shots_total: int = 0
    result: ReportResultOut | None = None
    warnings: list[str] = Field(default_factory=list)


class ReportFeedbackOut(CamelModel):
    """一份拆解报告上的一条反馈（点赞或点踩，含评价文字与评价人显示名）。"""

    id: str
    report_id: str
    item_id: str = ""
    user_id: str
    user_name: str = ""
    #: 反馈类型：like（点赞）/ dislike（点踩）
    kind: str = "dislike"
    comment: str = ""
    #: 点踩是否已处理（运维闭环）
    handled: bool = False
    handled_note: str = ""
    handled_by: str = ""
    handled_at: UtcDateTime | None = None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ReportFeedbackIn(CamelModel):
    """对拆解报告整体结果反馈：点赞或点踩（互斥二选一）；点踩可写评价（选填，最多 1000 字）。"""

    kind: str = Field(
        default="dislike", pattern="^(like|dislike)$", description="like=点赞，dislike=点踩"
    )
    comment: str = Field(
        default="", max_length=1000, description="评价文字（选填，最多 1000 字；仅点踩可填）"
    )


class ReportFeedbackListOut(CamelModel):
    """一份拆解报告的反馈汇总：全部反馈（按时间倒序）、点踩总数与点赞总数。"""

    items: list[ReportFeedbackOut] = Field(default_factory=list)
    #: 点踩总数
    total: int = 0
    #: 点赞总数
    like_total: int = 0


class ReportFeedbackAdminItemOut(CamelModel):
    """运维面板「拆解结果反馈」的一行：点踩记录 + 视频标题 + 处理状态。"""

    id: str
    report_id: str
    item_id: str
    item_title: str = ""
    user_id: str
    user_name: str = ""
    comment: str = ""
    created_at: UtcDateTime
    updated_at: UtcDateTime
    handled: bool = False
    handled_note: str = ""
    handled_by: str = ""
    handled_by_name: str = ""
    handled_at: UtcDateTime | None = None


class ReportFeedbackAdminListOut(CamelModel):
    """运维面板反馈列表：筛选后的条目 + 待处理/已处理总数。"""

    items: list[ReportFeedbackAdminItemOut] = Field(default_factory=list)
    open_total: int = 0
    handled_total: int = 0


class ReportFeedbackHandleIn(CamelModel):
    """标记/撤销点踩反馈的处理状态（可带处理备注）。"""

    handled: bool = True
    note: str = Field(default="", max_length=500, description="处理备注（选填，最多 500 字）")


class CreativeTagSummaryOut(CamelModel):
    form: list[str] = Field(default_factory=list)
    technique: list[str] = Field(default_factory=list)
    custom: list[str] = Field(default_factory=list)


class CreativeItemOut(CamelModel):
    id: str
    title: str
    origin: str = "upload"
    source_label: str = "上传"
    source_url: str = ""
    keyword: str = ""
    platform: str = ""
    author_name: str = ""
    source_meta: dict[str, str] = Field(default_factory=dict)
    duration_sec: float = 0.0
    shot_count: int = 0
    word_count: int = 0
    rhythm_avg_sec: float = 0.0
    rhythm_label: str = ""
    cover_seed: str = ""
    product_id: str | None = None
    ownership_kind: str = ""
    competitor_id: str | None = None
    competitor_name: str = ""
    status: str = "pending"
    #: 导入/补片状态：ready / pending（链接待补片）/ importing / failed
    import_status: str = ""
    import_error: str = ""
    created_at: UtcDateTime
    #: 归属用户：创建（导入/上传/采集）这条创意条目的账号；历史空值前端显示未知用户
    owner_id: str = ""
    owner_name: str = ""
    video_url: str = ""
    #: 浏览器可播放副本状态：""（历史/不适用）/ pending / processing / ready / failed
    playback_status: str = ""
    cover_url: str = ""
    language: str = ""
    translated: bool = False
    latest_report_id: str | None = None
    report_count: int = 0
    latest_report_status: ReportStatus | None = None
    tags: CreativeTagSummaryOut = Field(default_factory=CreativeTagSummaryOut)
    structure_formula: str = ""
    #: 投放统计区间（展示文本，随匹配的投放快照带出）
    period: str = ""
    #: 匹配到的柚柚兔素材编号
    yyt_video_id: str = ""
    #: 投放匹配状态："" / matched / manual / unmatched
    match_status: str = ""
    #: 归类乐观锁版本
    revision: int = 1
    #: 常见开场（结构段落前两段标签拼接）
    opening_pattern: str = ""
    #: 已人工修改（报告存在未恢复的人工修订记录）
    manual_edited: bool = False
    #: 最新有效投放快照的消耗与 ROI（未匹配为 null）
    cost: float | None = None
    roi: float | None = None


class CreativeFacetsOut(CamelModel):
    """创意库服务端分面计数（口径同前端原 computeFacets：每个分面排除自身筛选）。"""

    total: int = 0
    product: dict[str, int] = Field(default_factory=dict)
    competitor: dict[str, int] = Field(default_factory=dict)
    form: dict[str, int] = Field(default_factory=dict)
    technique: dict[str, int] = Field(default_factory=dict)
    custom: dict[str, int] = Field(default_factory=dict)


class CreativeOwnerCountOut(CamelModel):
    id: str
    name: str = ""
    count: int = 0


class CreativeOwnerCountsOut(CamelModel):
    me: int = 0
    all: int = 0
    users: list[CreativeOwnerCountOut] = Field(default_factory=list)


class CreativeCompareOpeningOut(CamelModel):
    label: str = ""
    count: int = 0


class CreativeCompareGroupOut(CamelModel):
    key: str = ""
    label: str = ""
    count: int = 0
    avg_duration: float = 0.0
    openings: list[CreativeCompareOpeningOut] = Field(default_factory=list)


class CreativeCompareOut(CamelModel):
    """当前筛选结果的分组对比统计（不受分页影响；口径同前端 compareGroups）。"""

    product: list[CreativeCompareGroupOut] = Field(default_factory=list)
    ownership: list[CreativeCompareGroupOut] = Field(default_factory=list)
    competitor: list[CreativeCompareGroupOut] = Field(default_factory=list)


class CreativeLibraryPageOut(CamelModel):
    """创意库分页列表：当前页条目 + 筛选总数 + 归属用户/标签分面计数 + 对比统计。"""

    items: list[CreativeItemOut] = Field(default_factory=list)
    total: int = 0
    limit: int = 20
    offset: int = 0
    #: 仅按归属用户（与搜索词）过滤后的条数，对应页面上的「当前分类范围」
    scope_total: int = 0
    facets: CreativeFacetsOut = Field(default_factory=CreativeFacetsOut)
    owner_counts: CreativeOwnerCountsOut = Field(default_factory=CreativeOwnerCountsOut)
    compare: CreativeCompareOut = Field(default_factory=CreativeCompareOut)


class TeardownCreativeLinksIn(CamelModel):
    #: 整段分享文本或链接（可多行、可一行多条）
    text: str = Field(min_length=1, max_length=20_000)


class TeardownCreativeLinkItemOut(CamelModel):
    item_id: str
    title: str = ""
    source_url: str = ""


class TeardownCreativeLinkRejectedOut(CamelModel):
    input: str = ""
    url: str = ""
    reason: str = ""


class TeardownCreativeLinksOut(CamelModel):
    created: list[TeardownCreativeLinkItemOut] = Field(default_factory=list)
    already: list[TeardownCreativeLinkItemOut] = Field(default_factory=list)
    rejected: list[TeardownCreativeLinkRejectedOut] = Field(default_factory=list)


class TeardownCaptureRequestIn(CamelModel):
    """扩展发起设备配对申请（未登录可调）：只提交密钥指纹，不提交密钥明文。"""

    fingerprint: str = Field(min_length=64, max_length=64)
    name: str = Field(default="", max_length=64)
    browser: str = Field(default="", max_length=120)


class TeardownCaptureRequestCreatedOut(CamelModel):
    request_id: str
    status: str
    expires_at: UtcDateTime


class TeardownCaptureRequestOut(CamelModel):
    request_id: str
    name: str = ""
    browser: str = ""
    fingerprint: str = ""
    status: str = "pending"
    expires_at: UtcDateTime | None = None
    created_at: UtcDateTime | None = None


class TeardownCaptureDeviceOut(CamelModel):
    id: str
    name: str = ""
    browser: str = ""
    fingerprint: str = ""
    status: str = "approved"
    approved_at: UtcDateTime | None = None
    last_used_at: UtcDateTime | None = None
    created_at: UtcDateTime | None = None


class TeardownCaptureMeOut(CamelModel):
    """设备自检：扩展用它轮询配对状态/确认当前授权。"""

    status: str
    device_id: str = ""
    name: str = ""
    browser: str = ""
    fingerprint: str = ""
    owner_name: str = ""


class TeardownCaptureItemIn(CamelModel):
    """扩展提交的单条采集视频元数据（不含媒体地址与任何登录态）。"""

    platform: str = Field(max_length=32)
    video_id: str = Field(max_length=100)
    aweme_id: str | None = Field(default=None, max_length=30)
    page_url: str = Field(max_length=2000)
    title: str = Field(default="", max_length=255)
    author: str = Field(default="", max_length=80)
    metrics: dict[str, str] = Field(default_factory=dict)
    product_id: str | None = Field(default=None, max_length=32)
    ownership_kind: str = Field(default="", max_length=16)
    competitor_id: str | None = Field(default=None, max_length=32)


class TeardownCaptureOptionOut(CamelModel):
    id: str
    name: str


class TeardownLimitsOut(CamelModel):
    max_upload_mb: int = 200
    max_upload_bytes: int = 200 * 1024 * 1024
    max_duration_sec: float = 180.0
    youyou_max_original_mb: int = 200
    youyou_max_bytes: int = 200 * 1024 * 1024
    youyou_max_duration_sec: float = 180.0
    upload_part_mb: int = 8
    upload_part_bytes: int = 8 * 1024 * 1024
    upload_session_ttl_hours: int = 24


class TeardownCaptureOptionsOut(CamelModel):
    products: list[TeardownCaptureOptionOut] = Field(default_factory=list)
    competitors: list[TeardownCaptureOptionOut] = Field(default_factory=list)
    limits: TeardownLimitsOut = Field(default_factory=TeardownLimitsOut)


class CreateReportIn(CamelModel):
    #: 显式指定模板；省略或传空串 = 按「商品默认 → 公司默认 → builtin 兜底」解析
    template_id: str | None = Field(default=None, max_length=32)


class VideoTagSelectionIn(CamelModel):
    group_id: str
    tag_ids: list[str] = Field(default_factory=list)


class ShotFunctionTagsIn(CamelModel):
    shot_index: int
    tag_ids: list[str] = Field(default_factory=list)


class SegmentTagIn(CamelModel):
    segment_index: int
    tag_id: str | None = None


class ReportTagUpdateIn(CamelModel):
    video_tags: list[VideoTagSelectionIn] | None = None
    shot_function_tags: list[ShotFunctionTagsIn] | None = None
    segment_tags: list[SegmentTagIn] | None = None


class ClassificationIn(CamelModel):
    product_id: str | None = None
    ownership_kind: str = ""
    competitor_id: str | None = None
    #: 可选乐观锁版本；传入时与当前版本不一致返回 409
    revision: int | None = Field(default=None, ge=1)


class BatchClassificationItemIn(CamelModel):
    item_id: str = Field(min_length=1, max_length=32)
    revision: int = Field(ge=1)


class BatchClassificationIn(CamelModel):
    items: list[BatchClassificationItemIn] = Field(min_length=1, max_length=200)
    product_id: str | None = None
    ownership_kind: str = ""
    competitor_id: str | None = None


class BatchClassificationOut(CamelModel):
    updated: int = 0


class OkOut(CamelModel):
    ok: bool = True


# ---------------- 产品 / 竞品 / 标签 / 模板 写接口 ----------------


class TeardownProductIn(CamelModel):
    name: str = ""
    note: str = ""


class TeardownProductUpdateIn(CamelModel):
    name: str = ""
    note: str | None = None


class TeardownProductOut(CamelModel):
    id: str
    name: str
    note: str = ""


class TeardownProductWithCountOut(TeardownProductOut):
    creative_count: int = 0


class TeardownCompetitorIn(CamelModel):
    name: str = ""
    shop_account: str = ""
    douyin_url: str = ""
    note: str = ""


class TeardownCompetitorUpdateIn(CamelModel):
    name: str | None = None
    shop_account: str | None = None
    douyin_url: str | None = None
    note: str | None = None


class TeardownCompetitorOut(CamelModel):
    id: str
    name: str
    status: Literal["active", "archived"] = "active"
    shop_account: str = ""
    douyin_url: str = ""
    note: str = ""


class TeardownCompetitorWithCountOut(TeardownCompetitorOut):
    creative_count: int = 0
    report_count: int = 0


class TeardownCollectIn(CamelModel):
    creative_ids: list[str] = Field(default_factory=list)


class TeardownUpdatedOut(CamelModel):
    updated: int = 0


class TeardownTagIn(CamelModel):
    name: str = ""
    stage: TagStage = None


class TeardownTagUpdateIn(CamelModel):
    name: str | None = None
    stage: TagStage = None


class TeardownTemplateIn(CamelModel):
    name: str = ""
    description: str = ""
    spec: TeardownTemplateSpecOut


class TeardownTemplateUpdateIn(CamelModel):
    name: str | None = None
    description: str | None = None
    spec: TeardownTemplateSpecOut


class TeardownRemakeItemOut(CamelModel):
    creative_item_id: str
    title: str = ""
    duration_sec: float = 0.0
    source_label: str = ""
    product_name: str = ""
    competitor_name: str = ""
    added_at: UtcDateTime
    has_report: bool = False
    report_id: str | None = None
    cover_seed: str = ""
    cover_url: str = ""


class TeardownRemakeAddIn(CamelModel):
    creative_ids: list[str] = Field(default_factory=list)


class TeardownRemakeAddOut(CamelModel):
    added: int = 0
    already: int = 0


class TeardownYoumiStatusOut(CamelModel):
    status: str = "disabled"


class TeardownYoumiStatusIn(CamelModel):
    status: str = "disabled"


class TeardownLanAddressOut(CamelModel):
    url: str = ""
    candidates: list[str] = Field(default_factory=list)


class TeardownYoumiImportItemIn(CamelModel):
    external_id: str = ""
    title: str = ""


class TeardownYoumiSearchIn(CamelModel):
    mode: str = "keyword"
    query: str = ""
    type: str = ""
    page: int = 1
    category: str = ""


class TeardownYoumiImportIn(CamelModel):
    items: list[TeardownYoumiImportItemIn] = Field(default_factory=list)
    mode: str = "keyword"
    query: str = ""
    type: str = ""
    category: str = ""


class TeardownYoumiSearchResultOut(CamelModel):
    external_id: str
    title: str = ""
    duration_sec: float = 0.0
    author_name: str = ""
    platform: str = "抖音"
    cover_seed: str = ""
    metrics: str = ""
    source_url: str = ""
    cover_url: str = ""
    imported: bool = False


class TeardownYoumiSearchOut(CamelModel):
    items: list[TeardownYoumiSearchResultOut] = Field(default_factory=list)
    has_more: bool = False
    page: int = 1
    mode: str = "keyword"


class TeardownYoumiImportResultOut(CamelModel):
    external_id: str
    status: str = "failed"
    item_id: str | None = None


class TeardownYoumiImportOut(CamelModel):
    results: list[TeardownYoumiImportResultOut] = Field(default_factory=list)


class TeardownYoumiPreviewIn(CamelModel):
    external_id: str
    mode: str = "keyword"
    query: str = ""
    type: str = ""
    category: str = ""


class TeardownYoumiPreviewOut(CamelModel):
    url: str = ""
    title: str = ""


# ---------------- 拆片对比 / 同款脚本 ----------------


class TeardownCompareCreateIn(CamelModel):
    left_report_id: str
    right_report_id: str


class ComparisonBlockShotOut(CamelModel):
    index: int = 0
    start_sec: float = 0.0
    end_sec: float = 0.0
    transcript: str = ""
    proven_selling_points: str = ""
    function_tags: list[str] = Field(default_factory=list)
    on_screen_text: list[str] = Field(default_factory=list)


class ComparisonBlockOut(CamelModel):
    id: str
    segment_index: int = 0
    label: str = ""
    stage: Literal["opening", "middle", "ending", "unmarked"] = "unmarked"
    function_tags: list[str] = Field(default_factory=list)
    start_sec: float = 0.0
    end_sec: float = 0.0
    duration_sec: float = 0.0
    covered_sec: float = 0.0
    shots: list[ComparisonBlockShotOut] = Field(default_factory=list)


class ComparisonStageStatOut(CamelModel):
    stage: Literal["opening", "middle", "ending", "unmarked"]
    label: str = ""
    duration_sec: float = 0.0
    ratio: float = 0.0
    block_count: int = 0


class ComparisonStatsOut(CamelModel):
    total_duration_sec: float = 0.0
    shot_count: int = 0
    block_count: int = 0
    covered_sec: float = 0.0
    coverage_ratio: float = 0.0
    avg_block_duration_sec: float = 0.0
    stage_stats: list[ComparisonStageStatOut] = Field(default_factory=list)


class ComparisonBlockDiffOut(CamelModel):
    a_block_id: str | None = None
    b_block_id: str | None = None
    diff: str = ""


class ComparisonConclusionOut(CamelModel):
    summary: str = ""
    blocks_a: list[ComparisonBlockOut] = Field(default_factory=list)
    blocks_b: list[ComparisonBlockOut] = Field(default_factory=list)
    stats_a: ComparisonStatsOut = Field(default_factory=ComparisonStatsOut)
    stats_b: ComparisonStatsOut = Field(default_factory=ComparisonStatsOut)
    differences: list[ComparisonBlockDiffOut] = Field(default_factory=list)
    learnings: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)


class TeardownComparisonOut(CamelModel):
    id: str
    left_report_id: str
    right_report_id: str
    status: Literal["running", "succeeded", "failed"]
    conclusion: ComparisonConclusionOut | None = None
    model: str = ""
    #: 两侧源报告自生成对比后是否被修订/改标签（快照 hash 不一致）
    source_updated: bool = False
    created_at: UtcDateTime
    finished_at: UtcDateTime | None = None


class TeardownComparisonHistoryOut(CamelModel):
    id: str
    left_report_id: str
    right_report_id: str
    left_title: str = ""
    right_title: str = ""
    status: Literal["running", "succeeded", "failed"]
    model: str = ""
    error_message: str = ""
    created_at: UtcDateTime
    finished_at: UtcDateTime | None = None


class ScriptBriefIn(CamelModel):
    product_name: str = ""
    selling_points: str = ""
    audience: str = ""
    extra: str = ""
    #: 目标时长（秒）；0 表示按所选镜头合计时长，范围 1～15 秒
    duration_sec: float = 0.0
    #: 复刻的连续镜头序号（1 起、升序）；旧草稿/兼容用
    shot_indices: list[int] = Field(
        default_factory=list, description="复刻的连续镜头序号（1 起）"
    )
    #: 复刻镜头的稳定编号（优先于 shot_indices）；拆分重排后仍指向同一镜头
    shot_ids: list[str] = Field(default_factory=list, description="复刻的镜头稳定编号")
    insight_notes: list[str] = Field(default_factory=list)


class ScriptShotDialogueIn(CamelModel):
    """脚本分镜的一句台词及说话人标签（供下游提示词逐句归属）。"""

    speaker: str = ""
    text: str = ""


class ScriptShotIn(CamelModel):
    index: int = 1
    duration_sec: float = 3.0
    voiceover: str = ""
    visual_prompt: str = ""
    #: 本镜主说话人（男声 / 女声 / 带编号标签），多说话人时由 dialogue 逐句给出
    speaker: str = ""
    dialogue: list[ScriptShotDialogueIn] = Field(default_factory=list)


class ScriptReferenceSlotIn(CamelModel):
    index: int = 1
    role: str = ""
    note: str = ""


class ScriptBodyIn(CamelModel):
    title: str = ""
    summary: str = ""
    shots: list[ScriptShotIn] = Field(default_factory=list)
    video_prompt: str = ""
    reference_slots: list[ScriptReferenceSlotIn] = Field(default_factory=list)
    #: 生成或保存后仍未通过的硬性校验项（空 = 全部通过）；服务端重算，前端只读展示
    quality_issues: list[str] = Field(default_factory=list)


class TeardownScriptPackageIn(CamelModel):
    """复刻脚本封装为模板草稿的入参（名称/key/模型/参数/每个参考槽位的候选标签）。"""

    name: str = ""
    key: str = ""
    model: str = ""
    duration_sec: float | None = None
    aspect_ratio: str = "9:16"
    resolution: str = "720P"
    #: {"1": [资产库标签 id…]}，key 为参考槽位序号（1 起）
    slot_tag_ids: dict[str, list[str]] = Field(default_factory=dict)


class TeardownScriptOut(CamelModel):
    id: str
    report_id: str
    item_id: str
    brief: ScriptBriefIn
    script: ScriptBodyIn
    model: str = ""
    status: Literal["queued", "running", "succeeded", "failed"] = "succeeded"
    error_message: str = ""
    finished_at: UtcDateTime | None = None
    #: 已封装的模板草稿（空 = 还没封装过）；template_edit_url 按运维面板的 AI 工作台地址拼
    template_key: str = ""
    template_name: str = ""
    template_edit_url: str = ""
    #: 报告镜头已重新拆解/结构变化，旧选择失效，需要重新选择镜头
    selection_stale: bool = False
    selection_error: str = ""
    updated_at: UtcDateTime


class TeardownScriptShotOut(CamelModel):
    """复刻任务所选的单个镜头摘要（供翻拍任务列表查看）。"""

    index: int
    start_sec: float = 0.0
    end_sec: float = 0.0
    duration_sec: float = 0.0
    transcript: str = ""
    keyframe_url: str = ""


class TeardownScriptTaskOut(CamelModel):
    """翻拍任务列表里的复刻任务：脚本草稿 + 参考视频标题 + 所选镜头。"""

    id: str
    report_id: str
    item_id: str
    item_title: str = ""
    #: 参考视频的签名播放地址（悬停镜头缩略图时播放对应片段）
    video_url: str = ""
    brief: ScriptBriefIn
    script: ScriptBodyIn
    model: str = ""
    status: Literal["queued", "running", "succeeded", "failed"] = "succeeded"
    error_message: str = ""
    finished_at: UtcDateTime | None = None
    updated_at: UtcDateTime
    template_key: str = ""
    template_name: str = ""
    template_edit_url: str = ""
    selection_stale: bool = False
    selection_error: str = ""
    shots: list[TeardownScriptShotOut] = Field(default_factory=list)


class TeardownScriptUpdateIn(CamelModel):
    script: ScriptBodyIn


# ---------------- AI 洞察 ----------------


class TeardownInsightStageCountOut(CamelModel):
    stage: str = "unmarked"
    label: str = ""
    count: int = 0


class TeardownInsightSegmentCountOut(CamelModel):
    tag_id: str | None = None
    label: str = ""
    stage: str | None = None
    count: int = 0


class TeardownInsightTagCountOut(CamelModel):
    tag_id: str = ""
    name: str = ""
    count: int = 0


class TeardownInsightTagGroupCountOut(CamelModel):
    group_id: str = ""
    group_name: str = ""
    tags: list[TeardownInsightTagCountOut] = Field(default_factory=list)


class TeardownInsightStructureOut(CamelModel):
    formula: str = ""
    count: int = 0
    titles: list[str] = Field(default_factory=list)


class TeardownInsightVideoOut(CamelModel):
    item_id: str
    report_id: str
    title: str
    duration_sec: float = 0.0


class TeardownInsightStatsOut(CamelModel):
    total_videos: int = 0
    total_shots: int = 0
    total_segments: int = 0
    stage_counts: list[TeardownInsightStageCountOut] = Field(default_factory=list)
    segments: list[TeardownInsightSegmentCountOut] = Field(default_factory=list)
    video_tags: list[TeardownInsightTagGroupCountOut] = Field(default_factory=list)
    function_tags: list[TeardownInsightTagCountOut] = Field(default_factory=list)
    structures: list[TeardownInsightStructureOut] = Field(default_factory=list)
    videos: list[TeardownInsightVideoOut] = Field(default_factory=list)


class TeardownInsightPatternOut(CamelModel):
    title: str = ""
    detail: str = ""
    evidence: list[str] = Field(default_factory=list)


class TeardownInsightSummaryOut(CamelModel):
    summary: str = ""
    patterns: list[TeardownInsightPatternOut] = Field(default_factory=list)
    learnings: list[str] = Field(default_factory=list)
    model: str = ""
    created_at: UtcDateTime


class TeardownInsightOverviewOut(CamelModel):
    stats: TeardownInsightStatsOut
    summary: TeardownInsightSummaryOut | None = None
    fingerprint: str = ""


# ---------------- AI 洞察 Agent ----------------


class TeardownAgentThreadCreateIn(CamelModel):
    product_id: str = Field(default="", max_length=32)
    competitor_id: str = Field(default="", max_length=32)
    ownership_kind: str = Field(default="", max_length=16)
    #: 勾选的具体素材（1–30 条）；与筛选范围二选一
    item_ids: list[str] = Field(default_factory=list, max_length=30)
    #: 可选：创建对话时直接问第一句
    question: str = Field(default="", max_length=2000)


class TeardownAgentAskIn(CamelModel):
    question: str = Field(min_length=1, max_length=2000)


class TeardownAgentCiteCardOut(CamelModel):
    key: str = ""
    marker: str = ""
    report_id: str = ""
    item_id: str = ""
    title: str = ""
    ownership_kind: str = ""
    from_shot: int | None = None
    to_shot: int | None = None
    start_sec: float = 0.0
    end_sec: float = 0.0
    transcript: str = ""
    proven_selling_points: str = ""
    on_screen_text: str = ""
    reason: str = ""


class TeardownAgentStepOut(CamelModel):
    name: str = ""
    label: str = ""
    args_brief: str = ""
    state: str = "done"


class TeardownAgentUsageOut(CamelModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class TeardownAgentMessageOut(CamelModel):
    id: str
    thread_id: str
    turn_index: int = 0
    question: str = ""
    answer: str = ""
    status: Literal["running", "succeeded", "failed"] = "running"
    error_message: str = ""
    model: str = ""
    cards: list[TeardownAgentCiteCardOut] = Field(default_factory=list)
    bad_cites: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    steps: list[TeardownAgentStepOut] = Field(default_factory=list)
    llm_calls: int = 0
    usage: TeardownAgentUsageOut = Field(default_factory=TeardownAgentUsageOut)
    duration_ms: int = 0
    created_at: UtcDateTime
    finished_at: UtcDateTime | None = None


class TeardownAgentThreadSummaryOut(CamelModel):
    id: str
    title: str = ""
    scope_product_id: str = ""
    scope_competitor_id: str = ""
    scope_ownership_kind: str = ""
    scope_item_ids: list[str] = Field(default_factory=list)
    turn_count: int = 0
    running: bool = False
    created_at: UtcDateTime
    updated_at: UtcDateTime


class TeardownAgentThreadOut(CamelModel):
    id: str
    title: str = ""
    scope_product_id: str = ""
    scope_competitor_id: str = ""
    scope_ownership_kind: str = ""
    scope_item_ids: list[str] = Field(default_factory=list)
    created_at: UtcDateTime
    updated_at: UtcDateTime
    messages: list[TeardownAgentMessageOut] = Field(default_factory=list)


class TeardownAgentInsightOut(CamelModel):
    id: str
    thread_id: str = ""
    message_id: str = ""
    title: str = ""
    content: str = ""
    cards: list[TeardownAgentCiteCardOut] = Field(default_factory=list)
    scope_product_id: str = ""
    scope_competitor_id: str = ""
    scope_ownership_kind: str = ""
    scope_item_ids: list[str] = Field(default_factory=list)
    model: str = ""
    created_at: UtcDateTime


# ---------------- 拆解报告 → 混剪框架草稿 ----------------


class MixcutDraftLimitsOut(CamelModel):
    asset_max_uses_per_order: int = 0
    cut_max_duration_sec: float | None = None


class TeardownMixcutDraftSegmentOut(CamelModel):
    key: str
    category_id: str = ""
    tag_ids: list[str] = Field(default_factory=list)
    clip_duration_sec: float | None = None
    visual_requirement: str = ""
    source_label: str = ""
    source_stage: Literal["opening", "middle", "ending", "unmarked"] = "unmarked"
    source_function_tags: list[str] = Field(default_factory=list)
    start_sec: float = 0.0
    end_sec: float = 0.0
    shot_from: int | None = None
    shot_to: int | None = None


class TeardownMixcutDraftOut(CamelModel):
    name: str
    source_report_id: str
    source_item_id: str = ""
    source_title: str = ""
    source_duration_sec: float = 0.0
    segments: list[TeardownMixcutDraftSegmentOut] = Field(default_factory=list)
    limits: MixcutDraftLimitsOut = Field(default_factory=MixcutDraftLimitsOut)


# ---------------- 报告人工修订 ----------------


class TeardownReportRevisionVideoFieldIn(CamelModel):
    key: str
    value: str | list[str]


class TeardownReportRevisionTranscriptSpeakerIn(CamelModel):
    line_index: int
    speaker: str


class TeardownReportRevisionShotIn(CamelModel):
    shot_index: int
    fields: dict[str, str] | None = None
    proven_selling_points: str | None = None
    on_screen_text: list[str] | None = None
    #: 改到报告里已有的另一个结构段落（index）；不传表示不改段落
    segment_index: int | None = None
    #: 修改逐句台词的说话人标签（lineIndex 从 0 起）
    transcript_speakers: list[TeardownReportRevisionTranscriptSpeakerIn] | None = None


class TeardownReportRevisionIn(CamelModel):
    video_fields: list[TeardownReportRevisionVideoFieldIn] = Field(default_factory=list)
    shots: list[TeardownReportRevisionShotIn] = Field(default_factory=list)


class TeardownOriginalVideoFieldOut(CamelModel):
    value: str | list[str] | None = None
    badge: str = ""


class TeardownOriginalShotOut(CamelModel):
    fields: dict[str, str] = Field(default_factory=dict)
    proven_selling_points: str | None = None
    on_screen_text: list[str] | None = None
    #: 人工改归段落前，该镜头原来所属的段落 index
    segment_index: int | None = None
    #: 人工改过的逐句说话人原值：行下标字符串 → AI 原标签
    transcript_speakers: dict[str, str] = Field(default_factory=dict)


class TeardownOriginalSegmentOut(CamelModel):
    tag_id: str | None = None
    label: str = ""
    stage: TagStage = None


class TeardownReportOriginalsOut(CamelModel):
    """报告被人工修订过的条目对应的 AI 原值（未修订过的条目为空）。"""

    video_fields: dict[str, TeardownOriginalVideoFieldOut] = Field(default_factory=dict)
    shots: dict[str, TeardownOriginalShotOut] = Field(default_factory=dict)
    video_tags: dict[str, list[TagRefOut]] = Field(default_factory=dict)
    shot_function_tags: dict[str, list[TagRefOut]] = Field(default_factory=dict)
    segments: dict[str, TeardownOriginalSegmentOut] = Field(default_factory=dict)


class TeardownReportRawOriginalOut(CamelModel):
    kind: str
    target_key: str = ""
    value: Any = None
    badge: str = ""


class TeardownReportRawSourceOut(CamelModel):
    """报告对应创意条目的来源快照（已脱敏）。"""

    origin: str = ""
    source_label: str = ""
    source_url: str = ""
    source_meta: dict[str, Any] = Field(default_factory=dict)
    keyword: str = ""
    platform: str = ""
    author_name: str = ""
    product_id: str = ""
    ownership_kind: str = ""
    competitor_id: str = ""
    period: str = ""
    yyt_video_id: str = ""
    match_status: str = ""
    created_at: UtcDateTime | None = None


class TeardownReportRawBatchOut(CamelModel):
    """报告所属批次 / 条目 / 原表行（能定位时返回，已脱敏）。"""

    batch_id: str
    batch_name: str = ""
    batch_source: str = ""
    batch_status: str = ""
    plan: dict[str, Any] = Field(default_factory=dict)
    video_id: str = ""
    title: str = ""
    state: str = ""
    error: str = ""
    source_sheet: str = ""
    source_row: int = 0
    record: dict[str, Any] = Field(default_factory=dict)
    metric_rows: list[TeardownMetricSnapshotOut] = Field(default_factory=list)
    metric_rows_total: int = 0


class TeardownReportRawOut(CamelModel):
    """报告原始档案（只读、脱敏）：规则快照、当前结果 / AI 原值、来源与批次、用量明细。"""

    report_id: str
    item_id: str = ""
    item_title: str = ""
    template_id: str = ""
    template_revision: int = 0
    template_name: str = ""
    template_snapshot: dict[str, Any] = Field(default_factory=dict)
    template_digest: str = ""
    contract_digest: str = ""
    status: str = ""
    stage: str = ""
    error_message: str = ""
    models: str = ""
    usage: int | None = None
    usage_detail: Any = None
    warnings: list[str] = Field(default_factory=list)
    created_at: UtcDateTime | None = None
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
    result: Any = None
    originals: list[TeardownReportRawOriginalOut] = Field(default_factory=list)
    source: TeardownReportRawSourceOut | None = None
    batch: TeardownReportRawBatchOut | None = None
    truncated: bool = False


class TeardownReportEvidenceOut(CamelModel):
    """拆解证据包（只读）：逐镜头多帧拼图、词级时间、语速与停顿。"""

    report_id: str
    available: bool = False
    version: int = 0
    video: dict[str, Any] = Field(default_factory=dict)
    asr: dict[str, Any] = Field(default_factory=dict)
    shots: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: UtcDateTime | None = None


class TeardownReportRestoreShotIn(CamelModel):
    shot_index: int
    fields: list[str] = Field(default_factory=list)
    proven_selling_points: bool = False
    on_screen_text: bool = False
    segment_index: bool = False
    #: 要恢复 AI 原说话人的逐句行下标（0 起）
    transcript_speakers: list[int] = Field(default_factory=list)


class TeardownReportResplitIn(CamelModel):
    shot_id: str
    #: 镜头内断点时间（秒，1–4 个）；按断点把该镜头拆成 2–5 个新镜头
    breakpoints: list[float] = Field(default_factory=list)


class TeardownReportRestoreIn(CamelModel):
    """恢复 AI 原值：指定要恢复的字段/镜头/标签/段落；至少一项。"""

    video_fields: list[str] = Field(default_factory=list)
    shots: list[TeardownReportRestoreShotIn] = Field(default_factory=list)
    video_tags: list[str] = Field(default_factory=list)
    shot_function_tags: list[int] = Field(default_factory=list)
    segments: list[int] = Field(default_factory=list)


# ---------------- 批量拆解 ----------------


class TeardownBatchReportIn(CamelModel):
    item_ids: list[str] = Field(default_factory=list)
    #: 显式指定模板；省略或空串 = 每条视频按「商品默认 → 公司默认 → builtin 兜底」解析
    template_id: str = ""


class TeardownBatchSkippedOut(CamelModel):
    item_id: str
    title: str = ""
    reason: str = ""


class TeardownBatchReportOut(CamelModel):
    created: list[ReportOut] = Field(default_factory=list)
    skipped: list[TeardownBatchSkippedOut] = Field(default_factory=list)


# ---------------- LLM 配置与调试 ----------------


class TeardownLlmPlaceholderOut(CamelModel):
    name: str
    description: str = ""


class TeardownLlmFeatureOut(CamelModel):
    key: str
    label: str
    group: str = ""
    description: str = ""
    requires_image: bool = False
    default_system_prompt: str
    default_user_prompt_template: str
    #: 用户指令模板里允许出现的占位符名称（如 shots_json）
    placeholders: list[str] = Field(default_factory=list)
    #: 占位符 → 注入数据说明（与 placeholders 同序，调试页下方展示）
    placeholder_docs: list[TeardownLlmPlaceholderOut] = Field(default_factory=list)
    default_temperature: float
    default_max_tokens: int
    default_concurrency: int = 1
    #: 当前生产配置；model 为空串表示自动（按能力从全局模型链挑选）
    model: str = ""
    #: 备用模型：主模型这一轮失败后再试一轮；空串表示不配置
    fallback_model: str = ""
    system_prompt: str
    user_prompt_template: str
    temperature: float
    max_tokens: int
    concurrency: int = 1
    customized: bool = False


class TeardownLlmDebugSampleReportOut(CamelModel):
    id: str
    title: str = ""
    template_name: str = ""
    shots: int = 0


class TeardownLlmDebugSampleTemplateOut(CamelModel):
    id: str
    name: str = ""


class TeardownLlmDebugSampleScriptOut(CamelModel):
    id: str
    report_id: str
    title: str = ""


class TeardownLlmDebugOptionsOut(CamelModel):
    features: list[TeardownLlmFeatureOut] = Field(default_factory=list)
    reports: list[TeardownLlmDebugSampleReportOut] = Field(default_factory=list)
    templates: list[TeardownLlmDebugSampleTemplateOut] = Field(default_factory=list)
    scripts: list[TeardownLlmDebugSampleScriptOut] = Field(default_factory=list)


class TeardownLlmSettingsIn(CamelModel):
    model: str = Field(default="", max_length=120)
    fallback_model: str = Field(default="", max_length=120)
    system_prompt: str = Field(min_length=1, max_length=20_000)
    #: 用户指令模板，{{占位符}} 注入镜头/标签/报告等数据
    user_prompt_template: str = Field(min_length=1, max_length=20_000)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=4000, ge=1, le=128_000)
    #: 并发调用模型的镜头数（目前只有逐镜头视觉分析使用）
    concurrency: int = Field(default=1, ge=1, le=8)


class TeardownLlmDebugIn(CamelModel):
    feature: str = Field(min_length=1, max_length=32)
    model: str = Field(default="", max_length=120)
    system_prompt: str = Field(min_length=1, max_length=20_000)
    user_prompt_template: str = Field(min_length=1, max_length=20_000)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=4000, ge=1, le=128_000)
    #: 外文翻译：待翻译句子（一行一句）
    lines: list[str] = Field(default_factory=list, max_length=200)
    #: 通用：选一份已完成的拆解报告作为样例来源
    report_id: str = Field(default="", max_length=64)
    report_ids: list[str] = Field(default_factory=list, max_length=30)
    shot_index: int | None = Field(default=None, ge=1)
    #: 逐镜头视觉分析（手填）：图片 data URL / base64 与台词
    image_base64: str = Field(default="", max_length=16_000_000)
    transcript: str = Field(default="", max_length=8000)
    template_id: str = Field(default="", max_length=64)
    duration_sec: float | None = Field(default=None, gt=0, le=1800)
    item_title: str = Field(default="", max_length=120)
    #: 整条综合（手填）：逐镜头结果数组 JSON
    shots_json: str = Field(default="", max_length=400_000)
    left_report_id: str = Field(default="", max_length=64)
    right_report_id: str = Field(default="", max_length=64)
    left_title: str = Field(default="", max_length=120)
    right_title: str = Field(default="", max_length=120)
    left_result_json: str = Field(default="", max_length=400_000)
    right_result_json: str = Field(default="", max_length=400_000)
    #: AI 洞察归纳（手填）
    stats_json: str = Field(default="", max_length=400_000)
    videos_json: str = Field(default="", max_length=600_000)
    #: 同款脚本 / 分镜提示词：产品 brief
    brief: ScriptBriefIn | None = None
    #: 分镜提示词：复用已有脚本草稿，或手填脚本 JSON
    script_id: str = Field(default="", max_length=64)
    script_json: str = Field(default="", max_length=200_000)
    #: 同款脚本 / 分镜提示词（手填）：拆解结果 JSON（不选报告时用）
    result_json: str = Field(default="", max_length=400_000)


class TeardownLlmDebugUsageOut(CamelModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class TeardownLlmDebugOut(CamelModel):
    ok: bool
    error: str = ""
    feature: str
    #: 请求里填的模型（空串 = 自动）
    requested_model: str = ""
    model: str = ""
    platform_model: str = ""
    system_prompt: str = ""
    user_prompt: str = ""
    has_image: bool = False
    raw_output: str = ""
    parsed: dict[str, Any] = Field(default_factory=dict)
    finish_reason: str = ""
    usage: TeardownLlmDebugUsageOut = Field(default_factory=TeardownLlmDebugUsageOut)
    latency_ms: int = 0


# ---------------- 投放数据与批次（Phase 1） ----------------
class TeardownMetricSnapshotOut(CamelModel):
    id: str
    source: str
    video_id: str
    title: str = ""
    period_start: str = ""
    period_end: str = ""
    author_type: int = 0
    author_id: str = ""
    author_name: str = ""
    batch_id: str = ""
    row_no: int = 0
    source_sheet: str = ""
    excluded: str = ""
    contract_digest: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    fetched_at: UtcDateTime
    created_by: str = ""


class TeardownMetricSnapshotListOut(CamelModel):
    items: list[TeardownMetricSnapshotOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20


class TeardownMetricPullYytIn(CamelModel):
    start_date: str = Field(min_length=10, max_length=10)
    end_date: str = Field(min_length=10, max_length=10)
    #: 1 团队 / 2 小组 / 3 成员（与 yyt 素材接口一致）
    author_type: int = Field(default=1, ge=1, le=3)
    author_id: str = Field(min_length=1, max_length=64)
    refresh: bool = True


class TeardownMetricPullYytOut(CamelModel):
    pulled: int = 0
    created: int = 0
    updated: int = 0
    removed: int = 0
    author_type: int = 0
    author_id: str = ""
    author_name: str = ""
    period_start: str = ""
    period_end: str = ""
    matched: int = 0
    manual: int = 0
    unmatched: int = 0


class TeardownMetricBatchItemOut(CamelModel):
    video_id: str
    title: str = ""
    state: str = ""
    error: str = ""
    source_row: int = 0
    source_sheet: str = ""
    item_id: str = ""
    report_id: str = ""
    #: 关联报告状态：queued / running / succeeded / failed（无报告为空）
    report_status: str = ""
    #: 条目 info.download：queued / downloading / failed（无为空）
    download_state: str = ""
    #: 展示与筛选用进度桶：pending / queued / running / downloading / done / failed
    stage: str = "pending"
    attempts: int = 0
    updated_at: UtcDateTime | None = None


class TeardownBatchOut(CamelModel):
    id: str
    name: str = ""
    source: str = "excel"
    status: str = "imported"
    parent_batch_id: str = ""
    plan: dict[str, Any] = Field(default_factory=dict)
    source_rows: int = 0
    excluded_count: int = 0
    invalid_count: int = 0
    item_count: int = 0
    file_name: str = ""
    raw_key: str = ""
    source_sha256: str = ""
    contract_digest: str = ""
    created_by: str = ""
    created_at: UtcDateTime
    updated_at: UtcDateTime | None = None
    #: 条目进度汇总：total / pending / queued / running / downloading / done / failed
    summary: dict[str, int] = Field(default_factory=dict)


class TeardownBatchEventOut(CamelModel):
    video_id: str = ""
    event: str = ""
    note: str = ""
    created_at: UtcDateTime


class TeardownBatchItemStateOut(CamelModel):
    video_id: str
    state: str = ""
    attempts: int = 0
    total_attempts: int = 0
    error: str = ""
    lease: str = ""
    after: float = 0.0
    report_id: str = ""


class TeardownBatchClaimOut(CamelModel):
    batch_id: str
    video_id: str
    title: str = ""
    lease: str
    attempts: int = 0
    expires_in: int = 95
    #: 详情页链接（来自 Excel 原行「柚柚兔素材链接（详情页链接）」）
    detail_url: str = ""
    record: dict[str, Any] = Field(default_factory=dict)


class TeardownBatchFailIn(CamelModel):
    lease: str = Field(min_length=1, max_length=32)
    error: str = Field(default="", max_length=300)


class TeardownBatchTransferIn(CamelModel):
    lease: str = Field(min_length=1, max_length=32)


class TeardownBatchRerunIn(CamelModel):
    template_id: str = Field(default="", max_length=32)


class TeardownRuleBindingItemOut(CamelModel):
    product_id: str = ""
    product_name: str = ""
    template_id: str = ""
    template_name: str = ""
    updated_by: str = ""
    updated_at: UtcDateTime | None = None


class TeardownRuleBindingsOut(CamelModel):
    company: TeardownRuleBindingItemOut | None = None
    products: list[TeardownRuleBindingItemOut] = Field(default_factory=list)


class TeardownRuleBindingIn(CamelModel):
    #: 空串 = 公司默认；其余为产品 id
    product_id: str = Field(default="", max_length=32)
    template_id: str = Field(min_length=1, max_length=32)


class TeardownJobOut(CamelModel):
    id: str
    item_id: str
    #: analyze（拆解报告）| download（原片下载校验）
    kind: str = "analyze"
    batch_id: str = ""
    video_id: str = ""
    title: str = ""
    status: str
    stage: str = ""
    progress_pct: int = 0
    shots_done: int = 0
    shots_total: int = 0
    error_message: str = ""
    template_id: str = ""
    template_name: str = ""
    created_at: UtcDateTime
    updated_at: UtcDateTime
    finished_at: UtcDateTime | None = None


class TeardownJobListOut(CamelModel):
    items: list[TeardownJobOut] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)


class TeardownBatchDetailOut(TeardownBatchOut):
    items: list[TeardownMetricBatchItemOut] = Field(default_factory=list)
    excluded_rows: list[TeardownMetricSnapshotOut] = Field(default_factory=list)
    excluded_total: int = 0
    events: list[TeardownBatchEventOut] = Field(default_factory=list)


class TeardownMetricMatchOut(CamelModel):
    total: int = 0
    matched: int = 0
    manual: int = 0
    unmatched: int = 0


class TeardownMetricLinkIn(CamelModel):
    video_id: str = Field(min_length=1, max_length=100)


class TeardownItemMetricOut(CamelModel):
    item_id: str
    match_status: str = ""
    yyt_video_id: str = ""
    period: str = ""
    snapshots: list[TeardownMetricSnapshotOut] = Field(default_factory=list)


class TeardownMetricDefinitionOut(CamelModel):
    key: str
    label: str
    unit: str = ""
    note: str = ""


class TeardownDeferredMetricOut(CamelModel):
    key: str
    label: str
    status: str = "deferred"
    reason: str = ""
    planned: str = ""
    decided_at: str = ""


class TeardownMetricMethodologyOut(CamelModel):
    version: str = "2026-12-24"
    sources: list[dict[str, str]] = Field(default_factory=list)
    metrics: list[TeardownMetricDefinitionOut] = Field(default_factory=list)
    deferred: list[TeardownDeferredMetricOut] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# ---------------- 表现分析看板（Phase 3） ----------------
class TeardownPerformanceKeywordOut(CamelModel):
    label: str
    pattern: str


class TeardownPerformanceVocabOut(CamelModel):
    dimensions: list[str] = Field(default_factory=list)
    derived_dimensions: list[str] = Field(default_factory=list)
    options: list[list[str]] = Field(default_factory=list)
    terms: list[list[str]] = Field(default_factory=list)
    points: list[TeardownPerformanceKeywordOut] = Field(default_factory=list)
    speech: list[TeardownPerformanceKeywordOut] = Field(default_factory=list)
    version: str = ""
    is_default: bool = True


class TeardownPerformanceVocabIn(CamelModel):
    options: list[list[str]] | None = None
    points: list[TeardownPerformanceKeywordOut] | None = None
    speech: list[TeardownPerformanceKeywordOut] | None = None
    #: 传 true 时恢复 tang 默认词表（忽略其余字段）
    reset: bool = False


class TeardownPerformanceReviewIn(CamelModel):
    report_id: str = Field(min_length=1, max_length=32)
    shot_index: int = Field(ge=1)
    version: str = Field(min_length=1, max_length=64)
    rev: int = Field(ge=0)
    values: list[Any] = Field(min_length=1, max_length=9)
    note: str = Field(default="", max_length=300)


class TeardownPerformanceReviewOut(CamelModel):
    id: str = ""
    report_id: str
    shot_index: int
    element_version: str = ""
    rev: int
    values: list[Any] = Field(default_factory=list)
    note: str = ""
    created_by: str = ""
    created_at: UtcDateTime


class TeardownPerformanceReviewListOut(CamelModel):
    items: list[TeardownPerformanceReviewOut] = Field(default_factory=list)
    latest_rev: int = 0


class TeardownPerformanceShotOut(CamelModel):
    index: int
    start_sec: float = 0.0
    end_sec: float = 0.0
    segment: str = ""
    function_tags: list[str] = Field(default_factory=list)
    selling_point: str = ""
    line: str = ""
    caption: str = ""
    values: list[Any] = Field(default_factory=list)
    base: list[Any] = Field(default_factory=list)
    version: str = ""
    reviewed: bool = False
    history: list[dict[str, Any]] = Field(default_factory=list)
    keyframe_url: str = ""


class TeardownPerformanceItemOut(CamelModel):
    id: str
    report_id: str
    n: int
    title: str = ""
    vid: str = ""
    product_id: str = ""
    product: str = ""
    owner: str = "unknown"
    brand: str = ""
    period: str = ""
    source: str = "待匹配"
    duplicate: bool = False
    dur: float = 0.0
    cost: float | None = None
    pay: float | None = None
    net: float | None = None
    orders: float | None = None
    shows: float | None = None
    clicks: float | None = None
    roi: float | None = None
    status: str = "pending"
    frame: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    playback_url: str = ""
    shots: list[TeardownPerformanceShotOut] = Field(default_factory=list)
    report_updated_at: UtcDateTime | None = None


class TeardownPerformanceStatsOut(CamelModel):
    count: int = 0
    valid: int = 0
    hits: int = 0
    hit: float | None = None
    cost: float | None = None
    qualified: float | None = None
    weighted: float | None = None
    all: float | None = None
    trim: float | None = None
    net: float | None = None
    ctr: float | None = None
    ratio: float | None = None
    after: float | None = None
    median: float | None = None
    big_id: str = ""
    big_n: int | None = None
    big_title: str = ""
    big_cost: float | None = None
    top_id: str = ""


class TeardownPerformanceGroupOut(TeardownPerformanceStatsOut):
    key: str = ""
    frame: list[str] = Field(default_factory=list)
    big_images: list[str] = Field(default_factory=list)


class TeardownPerformanceGroupDetailOut(CamelModel):
    key: str = ""
    frame: list[str] = Field(default_factory=list)
    stats: TeardownPerformanceStatsOut = Field(default_factory=TeardownPerformanceStatsOut)
    items: list[TeardownPerformanceItemOut] = Field(default_factory=list)


class TeardownPerformanceFacetsOut(CamelModel):
    products: list[dict[str, str]] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    owners: list[str] = Field(default_factory=list)
    first_tags: list[str] = Field(default_factory=list)
    mid_tags: list[str] = Field(default_factory=list)
    last_tags: list[str] = Field(default_factory=list)
    periods: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class TeardownPerformanceCurvePointOut(CamelModel):
    threshold: float
    qualified: float = 0.0


class TeardownPerformanceOutlookItemOut(CamelModel):
    item_id: str
    report_id: str = ""
    n: int
    title: str = ""
    vid: str = ""
    product: str = ""
    owner: str = "unknown"
    brand: str = ""
    dur: float = 0.0
    cost: float | None = None
    pay: float | None = None
    net: float | None = None
    shows: float | None = None
    clicks: float | None = None
    roi: float | None = None
    status: str = ""
    frame: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    shot_count: int = 0


class TeardownPerformanceOutlookOut(CamelModel):
    threshold: float = 2.6
    qualified: float = 0.0
    loss: float = 0.0
    count: int = 0
    items: list[TeardownPerformanceOutlookItemOut] = Field(default_factory=list)


class TeardownPerformanceDataOut(CamelModel):
    version: str = "2026-12-24"
    generated_at: UtcDateTime
    vocab_version: str = ""
    dimensions: list[str] = Field(default_factory=list)
    terms: list[list[str]] = Field(default_factory=list)
    threshold: float = 2.5
    basis: str = "pay"
    stats: TeardownPerformanceStatsOut = Field(default_factory=TeardownPerformanceStatsOut)
    groups: list[TeardownPerformanceGroupOut] = Field(default_factory=list)
    curve: list[TeardownPerformanceCurvePointOut] = Field(default_factory=list)
    outlook: TeardownPerformanceOutlookOut | None = None
    items: list[TeardownPerformanceItemOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 100
    facets: TeardownPerformanceFacetsOut = Field(default_factory=TeardownPerformanceFacetsOut)
    scanned: bool = False
    scanner_version: str = ""
    scanned_at: UtcDateTime | None = None
    notices: list[str] = Field(default_factory=list)


class TeardownPerformancePivotCellOut(CamelModel):
    r: str
    c: str
    events: int = 0
    length: float = 0.0
    item_ids: list[str] = Field(default_factory=list)
    metrics: TeardownPerformanceStatsOut = Field(default_factory=TeardownPerformanceStatsOut)


class TeardownPerformancePivotOut(CamelModel):
    dimensions: list[str] = Field(default_factory=list)
    row_dim: int = 0
    col_dim: int = 0
    row_name: str = ""
    col_name: str = ""
    rows: list[str] = Field(default_factory=list)
    cols: list[str] = Field(default_factory=list)
    cells: list[TeardownPerformancePivotCellOut] = Field(default_factory=list)
    row_totals: list[TeardownPerformancePivotCellOut] = Field(default_factory=list)
    total_shots: int = 0
    seen: int = 0
    review_count: int = 0
    min_count: int = 1
    mode: str = "shot"
    metric: str = "qualified"
    threshold: float = 2.5
    basis: str = "pay"
    period_range: str = "all"
    dim_terms: list[list[str]] = Field(default_factory=list)


class TeardownPerformancePivotHitOut(CamelModel):
    item_id: str
    report_id: str
    n: int
    title: str = ""
    vid: str = ""
    product: str = ""
    owner: str = "unknown"
    brand: str = ""
    dur: float = 0.0
    cost: float | None = None
    pay: float | None = None
    roi: float | None = None
    status: str = "pending"
    playback_url: str = ""
    images: list[str] = Field(default_factory=list)
    shots: list[TeardownPerformanceShotOut] = Field(default_factory=list)


class TeardownPerformancePivotDetailOut(CamelModel):
    r: str
    c: str
    metrics: TeardownPerformanceStatsOut = Field(default_factory=TeardownPerformanceStatsOut)
    events: int = 0
    length: float = 0.0
    items: list[TeardownPerformancePivotHitOut] = Field(default_factory=list)


class TeardownPerformanceReuseSideOut(CamelModel):
    item_id: str
    report_id: str = ""
    n: int = 0
    title: str = ""
    vid: str = ""
    dur: float = 0.0
    cost: float | None = None
    pay: float | None = None
    roi: float | None = None
    playback_url: str = ""
    cover: str = ""


class TeardownPerformanceReuseOut(CamelModel):
    id: str
    a: TeardownPerformanceReuseSideOut
    b: TeardownPerformanceReuseSideOut
    shot_a: int = 0
    shot_b: int = 0
    start_a: float = 0.0
    end_a: float = 0.0
    start_b: float = 0.0
    end_b: float = 0.0
    score: float = 0.0
    scanner_version: str = ""
    scanned_at: UtcDateTime
    evidence: dict[str, Any] = Field(default_factory=dict)


class TeardownPerformanceReuseListOut(CamelModel):
    scanned: bool = False
    scanner_version: str = ""
    scanned_at: UtcDateTime | None = None
    items: list[TeardownPerformanceReuseOut] = Field(default_factory=list)
    total: int = 0


class TeardownPerformanceMethodologyOut(CamelModel):
    version: str = "2026-12-24"
    title: str = "表现分析口径"
    sections: list[dict[str, str]] = Field(default_factory=list)
    formulas: list[dict[str, str]] = Field(default_factory=list)
    disclaimer: str = ""
    deferred: list[TeardownDeferredMetricOut] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)


class TeardownPerformanceScanOut(CamelModel):
    queued: bool = False
    scanned: bool = False
    items: int = 0
    matches: int = 0
    scanner_version: str = ""
    scanned_at: UtcDateTime | None = None
    note: str = ""


# ---------------- 分块上传与柚柚兔单条采集（Phase 4） ----------------
class TeardownUploadStartIn(CamelModel):
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)
    content_type: str = Field(default="video/mp4", max_length=80)
    fingerprint: str = Field(default="", max_length=128)
    purpose: Literal["creative", "capture", "youyou"] = "creative"
    item_id: str = Field(default="", max_length=32)
    #: 客户端是否希望走对象存储预签名直传（CORS 不支持时客户端可再切换 relay）
    direct: bool = True


class TeardownUploadPartUrlIn(CamelModel):
    part_numbers: list[int] = Field(min_length=1, max_length=200)


class TeardownUploadPartOut(CamelModel):
    part_number: int
    etag: str = ""
    size: int = 0


class TeardownUploadStartOut(CamelModel):
    session_id: str
    mode: str = "relay"
    part_size: int
    total_parts: int
    filename: str = ""
    resumed: bool = False
    expires_at: UtcDateTime
    parts: list[TeardownUploadPartOut] = Field(default_factory=list)


class TeardownUploadPartUrlItemOut(CamelModel):
    part_number: int
    url: str = ""
    uploaded: bool = False
    etag: str = ""
    size: int = 0


class TeardownUploadPartUrlOut(CamelModel):
    session_id: str
    mode: str = "relay"
    part_size: int
    total_parts: int
    urls: list[TeardownUploadPartUrlItemOut] = Field(default_factory=list)


class TeardownUploadCompleteIn(CamelModel):
    parts: list[TeardownUploadPartOut] = Field(default_factory=list)
    sha256: str = Field(default="", max_length=64)
    #: relay 模式可省略分块清单（服务器已记录每块）
    filename: str = Field(default="", max_length=255)


class TeardownUploadSessionOut(CamelModel):
    session_id: str
    state: str = "active"
    mode: str = "relay"
    filename: str = ""
    size_bytes: int = 0
    part_size: int = 0
    total_parts: int = 0
    sha256: str = ""
    parts: list[TeardownUploadPartOut] = Field(default_factory=list)
    expires_at: UtcDateTime | None = None
    error: str = ""


class TeardownYouyouLinkIn(CamelModel):
    detail_url: str = Field(min_length=1, max_length=2000)
    title: str = Field(default="", max_length=120)
    product_id: str = Field(default="", max_length=32)


class TeardownYouyouSubmitIn(CamelModel):
    video_id: str = Field(min_length=1, max_length=20)
    detail_url: str = Field(min_length=1, max_length=2000)
    title: str = Field(default="", max_length=120)
    author: str = Field(default="", max_length=80)
    original_url: str = Field(default="", max_length=4096)
    backup_url: str = Field(default="", max_length=4096)
    duration: float | None = None
    duration_source: str = Field(default="", max_length=40)
    switch_clicks: int = Field(default=0, ge=0, le=100)
    captured_at: str = Field(default="", max_length=40)
    observation: dict[str, Any] = Field(default_factory=dict)
    product_id: str = Field(default="", max_length=32)
    ownership_kind: str = Field(default="", max_length=16)
    competitor_id: str = Field(default="", max_length=32)
    batch_id: str = Field(default="", max_length=32)
    lease: str = Field(default="", max_length=64)


class TeardownYouyouSubmitOut(CamelModel):
    item_id: str = ""
    batch_id: str = ""
    need_relay: bool = False
    existing: bool = False
    queued: bool = False
    message: str = ""
    title: str = ""
    max_bytes: int = 0


class TeardownYouyouRelayIn(CamelModel):
    upload_id: str = Field(default="", max_length=32)
    batch_id: str = Field(default="", max_length=32)
    lease: str = Field(default="", max_length=64)
    video_id: str = Field(default="", max_length=20)
    detail_url: str = Field(default="", max_length=2000)
    source_version: str = Field(default="原片", max_length=16)
    duration: float | None = None
    filename: str = Field(default="", max_length=255)


class TeardownCaptureTemplateOut(CamelModel):
    id: str
    name: str = ""


class TeardownCaptureTemplatesOut(CamelModel):
    items: list[TeardownCaptureTemplateOut] = Field(default_factory=list)


# ---------------- 分享链接与入口票据（Phase 6.3） ----------------


class TeardownShareLinkIn(CamelModel):
    #: all（全部已拆解素材）| items（指定素材 1–30 条）
    scope_type: Literal["all", "items"] = "all"
    item_ids: list[str] = Field(default_factory=list, max_length=30)
    writable: bool = False
    expires_in_hours: int | None = Field(default=None, ge=1, le=24 * 30)
    label: str = Field(default="", max_length=120)


class TeardownShareLinkOut(CamelModel):
    id: str
    label: str = ""
    scope_type: str = "all"
    item_ids: list[str] = Field(default_factory=list)
    writable: bool = False
    expires_at: UtcDateTime | None = None
    revoked_at: UtcDateTime | None = None
    expired: bool = False
    last_used_at: UtcDateTime | None = None
    use_count: int = 0
    created_at: UtcDateTime
    #: 仅创建时返回一次（明文 token 与访问地址，库里只存哈希）
    token: str = ""
    access_url: str = ""


class TeardownShareEventOut(CamelModel):
    event: str
    detail: str = ""
    client_ip: str = ""
    created_at: UtcDateTime


class TeardownShareLinkDetailOut(TeardownShareLinkOut):
    events: list[TeardownShareEventOut] = Field(default_factory=list)


class TeardownSharedViewOut(CamelModel):
    link_id: str
    label: str = ""
    scope_type: str = "all"
    writable: bool = False
    expires_at: UtcDateTime | None = None
    items: list[CreativeItemOut] = Field(default_factory=list)


class TeardownShareClassifyOut(CamelModel):
    item: CreativeItemOut


class TeardownEntryTicketIn(CamelModel):
    scope_type: Literal["all", "items"] = "all"
    item_ids: list[str] = Field(default_factory=list, max_length=30)
    #: 60 秒有效（允许 1–60 秒，默认 60）
    expires_sec: int = Field(default=60, ge=1, le=60)


class TeardownEntryTicketOut(CamelModel):
    ticket: str
    expires_at: UtcDateTime
    scope_type: str = "all"
    item_ids: list[str] = Field(default_factory=list)
    owner_id: str = ""


class TeardownEntryTicketExchangeOut(CamelModel):
    ok: bool = True
    owner_id: str = ""
    scope_type: str = "all"
    item_ids: list[str] = Field(default_factory=list)
    link_id: str = ""
    redirect: str = "/teardown/library"


# ---------------- 适配器（Phase 6.2） ----------------


class TeardownAdapterOut(CamelModel):
    name: str
    version: str = ""
    kind: str = ""
    description: str = ""
    enabled: bool = False
    ready: bool = False
    reason: str = ""
    sha256: str = ""
    admin_only: bool = True
    timeout_sec: int = 30
    memory_mb: int = 256
    max_output_bytes: int = 0


class TeardownAdapterToggleIn(CamelModel):
    enabled: bool = False


class TeardownAdapterRunIn(CamelModel):
    base: dict[str, Any] = Field(default_factory=dict)
    input: dict[str, Any] = Field(default_factory=dict)
    expected_digest: str = Field(default="", max_length=64)


class TeardownAdapterRunOut(CamelModel):
    name: str
    kind: str
    sha256: str
    output: Any


class TeardownEntryTicketExchangeIn(CamelModel):
    ticket: str = Field(min_length=1, max_length=256)


# ---------------- 柚柚兔素材明细 → 批量拆解 ----------------


class TeardownYytMaterialIn(CamelModel):
    """柚柚兔素材明细里勾选的一行（字段与 /yyt/materials 的素材行同口径）。"""

    video_id: str = Field(min_length=1, max_length=100)
    file_name: str = Field(default="", max_length=255)
    cover_path: str = Field(default="", max_length=1024)
    video_path: str = Field(default="", max_length=1024)
    link_url: str | None = Field(default=None, max_length=2000)
    category: str = Field(default="", max_length=255)
    tags: list[str] = Field(default_factory=list, max_length=50)
    team_name: str = Field(default="", max_length=80)
    group_name: str = Field(default="", max_length=80)
    author_name: str = Field(default="", max_length=80)
    material_ids: list[str] = Field(default_factory=list, max_length=50)
    stat_cost: float = 0.0
    pay_order_amount: float = 0.0
    pay_order_count: int = 0
    roi: float | None = None
    show_count: int = 0
    click_count: int = 0
    click_rate: float | None = None
    convert_count: int = 0
    convert_rate: float | None = None
    convert_cost: float | None = None
    pay_order_cost: float | None = None
    total_play: int = 0
    play_over_rate: float | None = None
    like_count: int = 0
    comment_count: int = 0
    launch_status: int | None = None
    launch_status_text: str = Field(default="", max_length=40)
    audit_reason: str = Field(default="", max_length=500)
    create_time: str = Field(default="", max_length=40)


class TeardownYytBatchIn(CamelModel):
    items: list[TeardownYytMaterialIn] = Field(min_length=1, max_length=50)
    start_date: str = Field(min_length=10, max_length=10)
    end_date: str = Field(min_length=10, max_length=10)
    #: 1 团队 / 2 小组 / 3 成员（与 yyt 素材接口一致），随投放快照记录当前下钻维度
    author_type: int = Field(default=1, ge=1, le=3)
    author_id: str = Field(default="", max_length=64)
    author_name: str = Field(default="", max_length=80)
    template_id: str = Field(default="", max_length=32)


class TeardownYytBatchItemOut(CamelModel):
    video_id: str
    item_id: str = ""
    #: created（新建并入队）/ retried（重新发起拆解或重新下载）/ skipped（已拆解或拆解中）/ failed
    status: str = ""
    message: str = ""


class TeardownYytBatchOut(CamelModel):
    created: int = 0
    retried: int = 0
    skipped: int = 0
    failed: int = 0
    items: list[TeardownYytBatchItemOut] = Field(default_factory=list)
