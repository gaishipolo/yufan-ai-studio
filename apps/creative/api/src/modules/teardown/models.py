"""创意拆解 ORM 实体。

表结构按「词表 / 模板 / 创意视频 / 报告」四块切分：
- 标签组与标签：内置种子写入，标签带阶段属性（结构段落名用）；
- 模板：内置默认模板 + 用户模板（本期只读内置，表结构支持后续编辑）；
- 创意视频：上传来源的原始视频与基础元数据；
- 报告：一次拆解的输入快照、进度状态与完整结果（result 为 JSON）。

项目约定不建外键，引用完整性由 service 显式检查。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin, utcnow


class TeardownTagGroup(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "teardown_tag_groups"

    name: Mapped[str] = mapped_column(String(60), nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)  # structure | video | shot
    selection_mode: Mapped[str] = mapped_column(String(8), default="multi", nullable=False)
    ai_selectable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TeardownTag(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "teardown_tags"
    __table_args__ = (Index("ix_teardown_tags_group", "group_id"),)

    group_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    stage: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )  # opening | middle | ending
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TeardownTemplate(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "teardown_templates"

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    built_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class TeardownProduct(Base, UUIDMixin, TimestampMixin):
    """拆解归属的产品（创意库筛选、归类用）。"""

    __tablename__ = "teardown_products"

    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)


class TeardownCompetitor(Base, UUIDMixin, TimestampMixin):
    """拆解归属的竞品/账号；归档后不再可选，可恢复。"""

    __tablename__ = "teardown_competitors"

    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    shop_account: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    douyin_url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)


class TeardownItem(Base, UUIDMixin, TimestampMixin):
    """一条创意视频（本期只有上传来源）。"""

    __tablename__ = "teardown_items"
    __table_args__ = (Index("ix_teardown_items_created", "created_at"),)

    owner_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="upload", nullable=False)
    source_label: Mapped[str] = mapped_column(String(40), default="上传", nullable=False)
    source_url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    keyword: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    platform: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    author_name: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    source_meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    #: 浏览器可直接播放的副本 key（H.264 8-bit/AAC）；空 = 回退原片地址
    playback_key: Mapped[str] = mapped_column(
        String(512), default="", server_default="", nullable=False
    )
    #: 转码状态：""（历史/不适用）/ pending / processing / ready / failed
    playback_status: Mapped[str] = mapped_column(
        String(16), default="", server_default="", nullable=False
    )
    file_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    content_type: Mapped[str] = mapped_column(String(80), default="video/mp4", nullable=False)
    cover_seed: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    product_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ownership_kind: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    competitor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    import_status: Mapped[str] = mapped_column(String(16), default="ready", nullable=False)
    import_error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    translated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: 归类乐观锁版本（每次归类 +1）
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    #: 搜索文本（标题 / 编号 / 台词），写时维护
    search_text: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    #: 投放统计区间（展示文本，随匹配的投放快照带出；空 = 未匹配）
    period: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    #: 匹配到的柚柚兔素材编号（自动匹配或手动关联）
    yyt_video_id: Mapped[str] = mapped_column(
        String(100), default="", server_default="", nullable=False
    )
    #: 投放匹配状态：""（未计算）/ matched（自动匹配）/ manual（手动关联）/ unmatched（待匹配）
    match_status: Mapped[str] = mapped_column(
        String(16), default="", server_default="", nullable=False
    )


class TeardownComparison(Base, UUIDMixin, TimestampMixin):
    """两条拆解报告的对比结论（异步生成）。"""

    __tablename__ = "teardown_comparisons"

    left_report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    right_report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 生成对比时的两侧报告生效结果快照 hash（sha256），用于提示源报告已修订
    left_snapshot_hash: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    right_snapshot_hash: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), default="running", nullable=False)
    conclusion: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeardownScript(Base, UUIDMixin, TimestampMixin):
    """同款脚本草稿：brief 固定生成输入，script 可反复编辑保存。

    status 跟踪后台生成：queued|running|succeeded|failed；历史行按 succeeded 处理。
    """

    __tablename__ = "teardown_scripts"
    __table_args__ = (Index("ix_teardown_scripts_report", "report_id"),)

    report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    brief: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    script: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="succeeded", server_default="succeeded", nullable=False
    )  # queued|running|succeeded|failed
    error_message: Mapped[str] = mapped_column(
        String(300), default="", server_default="", nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: 已封装的模板草稿 key / 名称（空 = 还没封装过；只记草稿，不代表已发布）
    template_key: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    template_name: Mapped[str] = mapped_column(
        String(160), default="", server_default="", nullable=False
    )


class TeardownInsight(Base, UUIDMixin, TimestampMixin):
    """AI 洞察缓存：fingerprint = 参与统计的报告集合与更新时间摘要。"""

    __tablename__ = "teardown_insights"

    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)


class TeardownAgentThread(Base, UUIDMixin, TimestampMixin):
    """AI 洞察 Agent 对话线程：记录创建时固定的筛选范围与标题（所有人可见）。"""

    __tablename__ = "teardown_agent_threads"
    __table_args__ = (Index("ix_teardown_agent_threads_updated", "updated_at"),)

    title: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    scope_product_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    scope_competitor_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    scope_ownership_kind: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    #: 勾选的具体素材 id（1–30 条）；非空表示按勾选范围对话
    scope_item_ids: Mapped[list[Any]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )


class TeardownAgentMessage(Base, UUIDMixin, TimestampMixin):
    """Agent 对话的一轮：用户问题 + 助手回答/引用卡片/工具步骤/用量。"""

    __tablename__ = "teardown_agent_messages"
    __table_args__ = (
        UniqueConstraint("thread_id", "turn_index", name="uq_teardown_agent_messages_turn"),
        Index("ix_teardown_agent_messages_thread", "thread_id"),
    )

    thread_id: Mapped[str] = mapped_column(String(32), nullable=False)
    turn_index: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    question: Mapped[str] = mapped_column(Text, default="", nullable=False)
    answer: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: running | succeeded | failed
    status: Mapped[str] = mapped_column(String(16), default="running", nullable=False)
    error_message: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    cards: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    bad_cites: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    warnings: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    steps: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeardownAgentInsight(Base, UUIDMixin, TimestampMixin):
    """从 Agent 对话存下来的洞察（与缓存表 teardown_insights 分开）。"""

    __tablename__ = "teardown_agent_insights"
    __table_args__ = (Index("ix_teardown_agent_insights_thread", "thread_id"),)

    thread_id: Mapped[str] = mapped_column(String(32), nullable=False)
    message_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(60), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cards: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    scope_product_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    scope_competitor_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    scope_ownership_kind: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    scope_item_ids: Mapped[list[Any]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)


class TeardownRemakeItem(Base, TimestampMixin):
    """翻拍片单：只记录被收藏的创意视频，标题/封面等读取时从创意上取。"""

    __tablename__ = "teardown_remake_items"

    creative_item_id: Mapped[str] = mapped_column(String(32), primary_key=True)


class TeardownReportEvidence(Base, TimestampMixin):
    """拆解证据包：采集层原始信号（逐镜头多帧拼图、词级时间、语速/停顿），与 LLM 结论分开存。

    一条报告至多一行；旧报告没有该行时接口返回 available=false（不臆造）。
    """

    __tablename__ = "teardown_report_evidence"

    report_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class TeardownItemFeature(Base, TimestampMixin):
    """成片级内容特征：把报告 `result` 里决策要用的字段落表。

    为什么单独一张表：内容复盘要按「创意形式 / 手法 / 段落 / 卖点」做跨成片聚合，
    每次请求现解析 597 份报告的 `result` JSON 既慢又不稳（报告被重拆后口径会漂）。
    这里只存**跨成片聚合用得到**的字段；单片诊断仍读报告原文。

    镜头级元素刻意不落表：镜头级只做描述与诊断、不参与效果归因（见 ADR-0029），
    存进来只会让这张表随镜头数膨胀。

    `template_revision` 用于分层：旧模板的报告整条字段不全（抽 30 份里 6 份只有
    6 个字段），新旧字段不能混在一个池子里算。
    """

    __tablename__ = "teardown_item_features"

    item_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    yyt_video_id: Mapped[str] = mapped_column(
        String(100), default="", nullable=False, index=True
    )
    report_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    template_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # 整条标签（受控词表：创意形式 6 值 / 开头 4 值 / 中段 3 值 / 结尾 4 值）
    form_tags: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    open_tags: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    mid_tags: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    end_tags: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)

    # 整条字段（文本类）
    content_direction: Mapped[str] = mapped_column(Text, default="", nullable=False)
    hook_5s: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pain_points: Mapped[str] = mapped_column(Text, default="", nullable=False)
    trust_evidence: Mapped[str] = mapped_column(Text, default="", nullable=False)
    price_mechanism: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ending_guide: Mapped[str] = mapped_column(Text, default="", nullable=False)
    audience: Mapped[str] = mapped_column(Text, default="", nullable=False)
    viral_attribution: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # 整条字段（列表类）
    core_selling_points: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    mid_selling_points: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)

    # 结构与节奏
    segment_seq: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    segment_labels: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    shot_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    first3_shot_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_shot_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class TeardownReport(Base, UUIDMixin, TimestampMixin):
    """一次拆解：输入模板快照 + 异步进度 + 完整结果 JSON。"""

    __tablename__ = "teardown_reports"
    __table_args__ = (Index("ix_teardown_reports_item_created", "item_id", "created_at"),)

    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    template_id: Mapped[str] = mapped_column(String(32), nullable=False)
    template_revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    template_name: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    template_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    #: 模板规则摘要（spec_digest；用于同条件复用判断；老报告为空串）
    template_digest: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    #: 同条件复用摘要（模板摘要 + 视频 storage_key + 归属；老报告为空串不复用）
    reuse_digest: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    #: 数据契约摘要（Phase 6.4；旧数据为空串仍可读）
    contract_digest: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="queued", nullable=False
    )  # queued|running|succeeded|failed
    stage: Mapped[str] = mapped_column(String(16), default="preflight", nullable=False)
    progress_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shots_done: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shots_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    models: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    usage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 分阶段用量与费用明细（逐次调用 + 按阶段汇总 + 多轮运行）
    usage_detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeardownReportOriginal(Base, UUIDMixin, TimestampMixin):
    """人工修订前某个目标的 AI 原值（与报告 result 分开存，一目标一行）。

    kind / target_key 约定：
    - video_field / 字段 key
    - shot_field / "{镜头序号}:{字段key}"
    - shot_proven / "{镜头序号}"
    - shot_on_screen / "{镜头序号}"
    - video_tags / 标签组 id
    - shot_function_tags / "{镜头序号}"
    - segment / "{结构段落序号}"
    value 存原值（字符串/数组/对象，按 kind 定），badge 只给 video_field 存原 badge。
    首次人工修订某目标时写入，重复修订不覆盖；恢复原值后删除对应行。
    """

    __tablename__ = "teardown_report_originals"
    __table_args__ = (
        UniqueConstraint(
            "report_id",
            "kind",
            "target_key",
            name="uq_teardown_report_originals_target",
        ),
        Index("ix_teardown_report_originals_report", "report_id"),
    )

    report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    target_key: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    badge: Mapped[str] = mapped_column(String(16), default="", server_default="", nullable=False)


class TeardownReportFeedback(Base, UUIDMixin, TimestampMixin):
    """一份拆解报告整体结果的反馈（点踩 + 评价）。

    存在即表示该用户对这份报告点了踩；每个用户对每份报告最多一条
    （再次提交是修改评价，取消点踩则删除）。
    """

    __tablename__ = "teardown_report_feedback"
    __table_args__ = (
        UniqueConstraint("report_id", "user_id", name="uq_teardown_report_feedback_report_user"),
        Index("ix_teardown_report_feedback_report", "report_id"),
        Index("ix_teardown_report_feedback_item", "item_id"),
        Index("ix_teardown_report_feedback_user", "user_id"),
    )

    report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 反馈类型：like（点赞）/ dislike（点踩）；同一用户对同一报告只能二选一
    kind: Mapped[str] = mapped_column(
        String(16), default="dislike", server_default="dislike", nullable=False
    )
    #: 评价文字（选填，仅点踩可填；空串 = 只点踩没写评价）
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: 点踩的处理状态（运维面板闭环用；点赞不需要处理）
    handled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    #: 处理备注（选填，标记已处理时填写）
    handled_note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    handled_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeardownCaptureDevice(Base, UUIDMixin, TimestampMixin):
    """浏览器采集插件设备。

    扩展本地生成随机设备密钥，库内只保存密钥的 SHA-256 指纹（不存明文密钥）；
    配对时管理员/编辑在创意库批准后绑定账号，撤销后立即失效。
    """

    __tablename__ = "teardown_capture_devices"
    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_teardown_capture_devices_fingerprint"),
        Index("ix_teardown_capture_devices_owner", "owner_id"),
    )

    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    browser: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    #: pending（待授权）/ approved（已授权）/ revoked（已撤销/已拒绝）
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    owner_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeardownMetricSnapshot(Base, UUIDMixin, TimestampMixin):
    """投放素材表现快照：按视频 + 统计区间 + 来源保存一份投放数据。

    - 来源 yyt：来自当前 yyt 模块的素材表现接口（/yyt/materials），同一维度 + 区间刷新覆盖；
    - 来源 excel：来自柚柚兔导出表导入，同一视频的多条观察行分别保留（不累加），
      用 batch_id + source_sheet + row_no 区分；row_no 是原表行号。
    """

    __tablename__ = "teardown_metric_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "batch_id",
            "video_id",
            "period_start",
            "period_end",
            "author_type",
            "author_id",
            "source_sheet",
            "row_no",
            name="uq_teardown_metric_snapshot",
        ),
        Index("ix_teardown_metric_video", "video_id"),
        Index("ix_teardown_metric_batch", "batch_id"),
    )

    #: yyt | excel | page
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    #: 来源批次（Excel 导入批次；yyt / 页面快照为空串）
    batch_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    video_id: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    period_start: Mapped[str] = mapped_column(
        String(10), default="", server_default="", nullable=False
    )
    period_end: Mapped[str] = mapped_column(
        String(10), default="", server_default="", nullable=False
    )
    #: yyt 维度：1 团队 / 2 小组 / 3 成员；Excel / 页面快照为 0
    author_type: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    author_id: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    author_name: Mapped[str] = mapped_column(
        String(80), default="", server_default="", nullable=False
    )
    row_no: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    source_sheet: Mapped[str] = mapped_column(
        String(80), default="", server_default="", nullable=False
    )
    #: 不参与投放统计的原因：空 = 有效；无正消耗 / 视频 ID 与详情链接不匹配
    excluded: Mapped[str] = mapped_column(String(40), default="", server_default="", nullable=False)
    #: 数据契约摘要（Phase 6.4；旧数据为空串仍可读）
    contract_digest: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    #: 来源原始字段（Excel 原行 / yyt 素材返回 / 页面指标）
    fields: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    #: 归一化指标：cost / pay / orders / roi / shows / clicks / ...（支付口径）
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )


class TeardownBatch(Base, UUIDMixin, TimestampMixin):
    """投放数据导入批次（Phase 1 只由 Excel 导入生成；后续阶段扩展单条 / 重拆等来源）。"""

    __tablename__ = "teardown_batches"

    name: Mapped[str] = mapped_column(String(180), default="", server_default="", nullable=False)
    #: excel | yyt | detail | creative | rerun
    source: Mapped[str] = mapped_column(
        String(16), default="excel", server_default="excel", nullable=False
    )
    #: imported（已导入）/ 后续阶段：draft / running / paused / completed / failed
    status: Mapped[str] = mapped_column(
        String(16), default="imported", server_default="imported", nullable=False
    )
    #: 重拆来源批次（source=rerun 时指向原批次）
    parent_batch_id: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    created_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    #: 导入计划快照：periodStart / periodEnd / period / includeUnspent / productId 等
    plan: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    #: 数据契约摘要（Phase 6.4；旧数据为空串仍可读）
    contract_digest: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    source_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    excluded_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    invalid_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    item_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    source_sha256: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    raw_key: Mapped[str] = mapped_column(String(512), default="", server_default="", nullable=False)
    file_name: Mapped[str] = mapped_column(
        String(255), default="", server_default="", nullable=False
    )


class TeardownBatchItem(Base, UUIDMixin, TimestampMixin):
    """批次里的待处理视频：按 (batch_id, video_id) 唯一；同一视频的多条观察行在快照表。"""

    __tablename__ = "teardown_batch_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "video_id", name="uq_teardown_batch_item"),
        Index("ix_teardown_batch_item_batch", "batch_id"),
    )

    batch_id: Mapped[str] = mapped_column(String(32), nullable=False)
    video_id: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    #: pending（待处理）/ 后续阶段：解析中 / 已复用 / 已完成 / 失败
    state: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    #: 关联的创意条目（后续阶段回填）
    item_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    #: 关联的拆解报告（排队 / 复用指向的 TeardownReport.id）
    report_id: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    #: 第一条有效观察的原行记录（video_id / source_sheet / source_row / fields / excluded）
    record: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    last_failure: Mapped[str] = mapped_column(
        String(300), default="", server_default="", nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    total_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    lease: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    after: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    info: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class TeardownBatchEvent(Base, UUIDMixin, TimestampMixin):
    """批次事件流水（导入 / 后续阶段：领取、失败、中转、重试、重拆）。"""

    __tablename__ = "teardown_batch_events"
    __table_args__ = (Index("ix_teardown_batch_event_batch", "batch_id"),)

    batch_id: Mapped[str] = mapped_column(String(32), nullable=False)
    video_id: Mapped[str] = mapped_column(
        String(100), default="", server_default="", nullable=False
    )
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )


class TeardownRuleBinding(Base, TimestampMixin):
    """拆解规则绑定：product_id 为空串 = 公司默认模板，其余 = 某个产品的默认模板。"""

    __tablename__ = "teardown_rule_bindings"

    product_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    template_id: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )


class TeardownPerformanceReview(Base, UUIDMixin, TimestampMixin):
    """表现分析的元素复核：按 (报告, 镜头, 元素版本) 追加版本，不改报告正文。"""

    __tablename__ = "teardown_performance_reviews"
    __table_args__ = (
        UniqueConstraint(
            "report_id",
            "shot_index",
            "element_version",
            "rev",
            name="uq_teardown_perf_review",
        ),
        Index("ix_teardown_perf_review_report", "report_id", "shot_index"),
    )

    report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    shot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    #: 镜头元素证据摘要（镜头内容 + 元素词表版本），改报告后旧复核自然失效
    element_version: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    rev: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    values: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    note: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )


class TeardownSimilarityMatch(Base, UUIDMixin, TimestampMixin):
    """相似片段对（关键帧 + 口播近似扫描，Phase 3.5）：一行 = 一段连续相似区间。"""

    __tablename__ = "teardown_similarity_matches"
    __table_args__ = (
        UniqueConstraint(
            "item_a",
            "item_b",
            "shot_a",
            "shot_b",
            "scanner_version",
            name="uq_teardown_similarity_match",
        ),
        Index("ix_teardown_similarity_item_a", "item_a"),
        Index("ix_teardown_similarity_item_b", "item_b"),
    )

    item_a: Mapped[str] = mapped_column(String(32), nullable=False)
    item_b: Mapped[str] = mapped_column(String(32), nullable=False)
    shot_a: Mapped[int] = mapped_column(Integer, nullable=False)
    shot_b: Mapped[int] = mapped_column(Integer, nullable=False)
    start_a: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    end_a: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    start_b: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    end_b: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    scanner_version: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    scanned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class TeardownUploadSession(Base, UUIDMixin, TimestampMixin):
    """分块上传会话（Phase 4.3）：直传 multipart 或服务器中转，支持同名同大小续传与过期清理。"""

    __tablename__ = "teardown_upload_sessions"
    __table_args__ = (Index("ix_teardown_upload_session_owner_state", "owner_id", "state"),)

    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(80), default="application/octet-stream", nullable=False
    )
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    part_size: Mapped[int] = mapped_column(Integer, nullable=False)
    total_parts: Mapped[int] = mapped_column(Integer, nullable=False)
    #: 客户端文件指纹（文件名 + 大小 + 修改时间等摘要），用于同文件续传
    fingerprint: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    #: creative（工作台）/ capture（浏览器采集）/ youyou（柚柚兔原片中转）
    purpose: Mapped[str] = mapped_column(
        String(24), default="creative", server_default="creative", nullable=False
    )
    #: direct（对象存储 multipart 预签名直传）/ relay（经服务器中转分块）
    mode: Mapped[str] = mapped_column(
        String(16), default="relay", server_default="relay", nullable=False
    )
    #: 收件箱对象 key（完成校验后作为提交凭据，由业务接口领取并移入正式目录）
    storage_key: Mapped[str] = mapped_column(
        String(512), default="", server_default="", nullable=False
    )
    upload_id: Mapped[str] = mapped_column(
        String(256), default="", server_default="", nullable=False
    )
    #: 已上传分块 [{partNumber, etag, size}]
    parts: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    #: active / completed / aborted / expired
    state: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active", nullable=False
    )
    sha256: Mapped[str] = mapped_column(String(64), default="", server_default="", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class TeardownExport(Base, UUIDMixin, TimestampMixin):
    """导出文件登记：四表工作簿 / 批次 JSONL 台账写对象存储后留档。"""

    __tablename__ = "teardown_exports"
    __table_args__ = (Index("ix_teardown_exports_ref", "ref_id", "kind"),)

    #: report_xlsx | batch_xlsx | batch_jsonl
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    #: 报告 id 或批次 id
    ref_id: Mapped[str] = mapped_column(String(32), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class TeardownShareLink(Base, UUIDMixin, TimestampMixin):
    """分享链接（Phase 6.3）：库内只存 token 哈希、范围、只读/可写、过期与撤销。"""

    __tablename__ = "teardown_share_links"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_teardown_share_links_token"),
        Index("ix_teardown_share_links_token", "token_hash"),
    )

    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    #: all（全部已拆解素材）| items（指定素材 1–30 条）
    scope_type: Mapped[str] = mapped_column(
        String(16), default="all", server_default="all", nullable=False
    )
    scope_item_ids: Mapped[list[Any]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )
    writable: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )


class TeardownShareEvent(Base, UUIDMixin, TimestampMixin):
    """分享链接审计流水：创建 / 使用 / 写入 / 撤销 / 拒绝。"""

    __tablename__ = "teardown_share_events"
    __table_args__ = (Index("ix_teardown_share_events_link", "link_id"),)

    link_id: Mapped[str] = mapped_column(String(32), nullable=False)
    event: Mapped[str] = mapped_column(String(24), nullable=False)
    detail: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    client_ip: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )


class TeardownEntryTicket(Base, UUIDMixin, TimestampMixin):
    """一次性入口票据（Phase 6.3）：60 秒有效，只能由所属账号/已配对设备兑换一次。"""

    __tablename__ = "teardown_entry_tickets"
    __table_args__ = (
        UniqueConstraint("ticket_hash", name="uq_teardown_entry_tickets_hash"),
        Index("ix_teardown_entry_tickets_hash", "ticket_hash"),
    )

    ticket_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    scope_type: Mapped[str] = mapped_column(
        String(16), default="all", server_default="all", nullable=False
    )
    scope_item_ids: Mapped[list[Any]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)

    @property
    def active(self) -> bool:
        return self.used_at is None


class TeardownExperiment(Base, UUIDMixin, TimestampMixin):
    """内容实验台账：记录「采纳哪条建议 → 关联哪些成片 → 结果如何」。

    建议来自复盘结论（维度 × 取值 × 指标 + 当时的 lift），也可手工新建；
    结果指标不落表：读取时按关联成片实时聚合（口径与复盘同源），
    指标回填后看到的始终是最新数字，不会留一份过期快照。
    """

    __tablename__ = "teardown_experiments"
    __table_args__ = (Index("ix_teardown_experiments_status", "status"),)

    title: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: 来源结论：复盘里的 维度 × 取值 × 指标（手工新建时可空）
    source_dimension: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    source_term: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    source_metric: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    source_lift: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: suggested（待采纳）| adopted（已采纳）| done（有结果）| dropped（已放弃）
    status: Mapped[str] = mapped_column(String(16), default="suggested", nullable=False)
    owner: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    adopted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class TeardownExperimentItem(Base, TimestampMixin):
    """实验关联的成片（引用 teardown_items.id，不建外键）。"""

    __tablename__ = "teardown_experiment_items"
    __table_args__ = (Index("ix_teardown_experiment_items_item_id", "item_id"),)

    experiment_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(32), primary_key=True)


class TeardownContentScript(Base, UUIDMixin, TimestampMixin):
    """创意脚本（V9.2 04）：按段成稿的主对象，版本快照见 TeardownContentScriptVersion。"""

    __tablename__ = "teardown_content_scripts"
    __table_args__ = (Index("ix_teardown_content_scripts_owner", "owner_id"),)

    owner_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    #: 分类复用现有「创意形式」词表；空 = 未分类
    category: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    #: 段组合展示（如 A+C+D），随最新版本保存更新
    framework_code: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    #: 当前版本指针（每次保存生成新版本，旧版本只读）
    current_version_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    current_version_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: 草稿（后续批次接入卡审/审稿/下单后扩展状态）
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)


class TeardownContentScriptVersion(Base, UUIDMixin, TimestampMixin):
    """创意脚本版本快照：只增不改，送审/下单以后续批次绑定具体 version_id。"""

    __tablename__ = "teardown_content_script_versions"
    __table_args__ = (
        Index("ix_teardown_content_script_versions_script", "script_id"),
        UniqueConstraint(
            "script_id", "version_no", name="uq_teardown_content_script_versions_script_no"
        ),
    )

    script_id: Mapped[str] = mapped_column(String(32), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    #: 按段正文：`[{key, benchmark, content, visual, subtitle, assign}]`（camelCase JSON）
    segments: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    #: 拆解本引用（带出处，版内快照）
    references: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    #: 来源引用（F/D/V/N/E，后续批次「带来源另起」用）
    source_refs: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class TeardownObjectSequence(Base):
    """业务编号序列（事务内取号）：K-0001、Q0001 …"""

    __tablename__ = "teardown_object_sequences"

    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class TeardownComplianceRule(Base, UUIDMixin, TimestampMixin):
    """卡审规则库 K（V9.2 10）：词表 / 变体 / 正则的文案预检规则。"""

    __tablename__ = "teardown_compliance_rules"
    __table_args__ = (
        Index("ix_teardown_compliance_rules_status", "status"),
        UniqueConstraint("code", name="uq_teardown_compliance_rules_code"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    #: 违规类型（如 广告法极限词）
    violation_type: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    #: high / medium / low
    risk_level: Mapped[str] = mapped_column(String(8), default="medium", nullable=False)
    platforms: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    industries: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    #: literal / variant / regex（P1 再加 ai_semantic）
    match_type: Mapped[str] = mapped_column(String(16), default="literal", nullable=False)
    terms: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    #: voiceover / subtitle / title / visual_prompt（P0 只跑前三个文本字段）
    field_scope: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    basis_case: Mapped[str] = mapped_column(Text, default="", nullable=False)
    safe_replacement: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: active / inactive
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    #: historical / manual / rejection / inspection …
    source_channel: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    source_ref: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    history_hits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    maintainer_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class TeardownComplianceCheck(Base, UUIDMixin, TimestampMixin):
    """卡审预检记录：实时提示不落库，正式预检落库并供送审单绑定。"""

    __tablename__ = "teardown_compliance_checks"
    __table_args__ = (
        Index("ix_teardown_compliance_checks_script", "script_id"),
        Index("ix_teardown_compliance_checks_version", "version_id"),
    )

    script_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    version_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    target_kind: Mapped[str] = mapped_column(String(20), default="script_version", nullable=False)
    #: realtime / formal
    trigger: Mapped[str] = mapped_column(String(16), default="formal", nullable=False)
    rule_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    high: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    medium: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    low: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class TeardownComplianceHit(Base, UUIDMixin, TimestampMixin):
    """预检命中明细：按段 + 字段定位，供前端逐条展示与清零。"""

    __tablename__ = "teardown_compliance_hits"
    __table_args__ = (Index("ix_teardown_compliance_hits_check", "check_id"),)

    check_id: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    risk_level: Mapped[str] = mapped_column(String(8), default="medium", nullable=False)
    segment_key: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    #: voiceover / subtitle / title
    field: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    matched_text: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    quote: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    suggestion: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    #: open / fixed（P0 以重检结果为准，保留字段供后续处置留痕）
    status: Mapped[str] = mapped_column(String(12), default="open", nullable=False)
    resolved_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeardownCardSubmission(Base, UUIDMixin, TimestampMixin):
    """送审单 Q：绑定脚本版本，记录平台 / 账号、绑定预检与通过 / 驳回结论。"""

    __tablename__ = "teardown_card_submissions"
    __table_args__ = (
        Index("ix_teardown_card_submissions_script", "script_id"),
        Index("ix_teardown_card_submissions_version", "version_id"),
        Index("ix_teardown_card_submissions_status", "status"),
        UniqueConstraint("code", name="uq_teardown_card_submissions_code"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    script_id: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[str] = mapped_column(String(32), nullable=False)
    platform: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    account: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    precheck_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: pending_submit / submitted / approved / rejected
    status: Mapped[str] = mapped_column(String(20), default="submitted", nullable=False)
    submitted_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    result_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reject_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reject_attachments: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)


class TeardownReviewOrder(Base, UUIDMixin, TimestampMixin):
    """审稿单 P（V9.2 11）：Q 通过后自动生成，按轮次审稿（三关 + 6 项检查单 + 段字段批注）。"""

    __tablename__ = "teardown_review_orders"
    __table_args__ = (
        Index("ix_teardown_review_orders_script", "script_id"),
        Index("ix_teardown_review_orders_status", "status"),
        UniqueConstraint("code", name="uq_teardown_review_orders_code"),
        UniqueConstraint("version_id", name="uq_teardown_review_orders_version"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    script_id: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[str] = mapped_column(String(32), nullable=False)
    q_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    round_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    #: pending / in_review / returned / recheck / approved
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    assignee_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: 三关：{case_video, framework, script}
    gates: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    #: 6 项检查单：{case_valid, original_ok, framework_match, audience_match, hook_3s, cta_product}
    checklist: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    submitted_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: 乐观版本号：认领/勾选/批注/结论并发写时按版本条件更新，防止覆盖
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TeardownReviewComment(Base, UUIDMixin, TimestampMixin):
    """审稿批注：必须挂「段 + 字段（口播/画面/字幕）」或「案例/框架」关。"""

    __tablename__ = "teardown_review_comments"
    __table_args__ = (Index("ix_teardown_review_comments_review", "review_id"),)

    review_id: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    segment_key: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    #: voiceover / visual / subtitle / case / framework
    field: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    issue: Mapped[str] = mapped_column(Text, default="", nullable=False)
    suggestion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    author_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class TeardownReviewEvent(Base, UUIDMixin, TimestampMixin):
    """审稿状态流水：建单 / 认领 / 通过 / 退回，按轮次留痕。"""

    __tablename__ = "teardown_review_events"
    __table_args__ = (Index("ix_teardown_review_events_review", "review_id"),)

    review_id: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    round_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    from_status: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    actor_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)


class TeardownWorkOrder(Base, UUIDMixin, TimestampMixin):
    """制作单 W（V9.2 05）：只绑定 Q 通过且 P 通过的最新版本，锁定版本按段派发。"""

    __tablename__ = "teardown_work_orders"
    __table_args__ = (
        Index("ix_teardown_work_orders_script", "script_id"),
        Index("ix_teardown_work_orders_version", "version_id"),
        Index("ix_teardown_work_orders_status", "status"),
        Index(
            "uq_teardown_work_orders_active_version",
            "version_id",
            unique=True,
            sqlite_where=text("status != 'cancelled'"),
            postgresql_where=text("status != 'cancelled'"),
        ),
        UniqueConstraint("code", name="uq_teardown_work_orders_code"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    script_id: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[str] = mapped_column(String(32), nullable=False)
    q_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    p_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: 整单交期 YYYY-MM-DD；空 = 未定
    due_at: Mapped[str] = mapped_column(String(10), default="", nullable=False)
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    #: pending_dispatch / preparing / waiting_material / rework / delivered / cancelled
    status: Mapped[str] = mapped_column(String(20), default="pending_dispatch", nullable=False)


class TeardownWorkOrderSegment(Base, UUIDMixin, TimestampMixin):
    """制作单段位：建单时由锁定版本快照复制段位清单，之后不随脚本改版变化。"""

    __tablename__ = "teardown_work_order_segments"
    __table_args__ = (Index("ix_teardown_work_order_segments_order", "work_order_id"),)

    work_order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    segment_key: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    #: aigc / live / edit / existing；空 = 暂未选做法
    method: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    #: 执行人（P0 自由文本名称/称呼，不绑定系统账号）
    assignee_id: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    #: 段交期 YYYY-MM-DD；空 = 沿用整单交期
    due_at: Mapped[str] = mapped_column(String(10), default="", nullable=False)
    #: pending / in_progress / delivered / accepted
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    #: P0 引用现有资产库的素材 ID（不复制文件）
    library_asset_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: P1 M-ID，本批固定留空
    material_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)


class TeardownDeliverable(Base, UUIDMixin, TimestampMixin):
    """成片 F（V9.2 06）：挂在制作单 W 与锁定版本上的实际交付成片（同一 W 可多条）。"""

    __tablename__ = "teardown_deliverables"
    __table_args__ = (
        Index("ix_teardown_deliverables_work_order", "work_order_id"),
        Index("ix_teardown_deliverables_script", "script_id"),
        UniqueConstraint("code", name="uq_teardown_deliverables_code"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    work_order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    script_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    version_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: 成片链接（与上传文件至少填一个）
    link_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    #: 上传成片在对象存储里的 key（复用现有存储）
    storage_key: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    file_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    #: 实际做法：mixcut / live / aigc / other（必填，可与计划不同）
    actual_method: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivered_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    #: P1 成片复检状态预留字段（P0 为空）
    recheck_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
