"""混剪剪辑素材库：产品、文件夹、类别、标签与对素材库原片的引用。

**一条引用一行**：同一个素材库原片可以在不同产品/文件夹下各有一条引用，
每条引用有自己的类别和标签。`library_asset_id` 因此不再是主键，`id` 才是——
接口和前端认引用 id，素材库原片 id 只在深链和元数据投影里出现。

**不复制素材元数据**：名称、时长、封面由 `MixcutAssetProjection` 按原片维护；
原片被删或进回收站时，引用显示为失效。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin, utcnow


class MixcutCategory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_categories"

    name: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutTag(Base, UUIDMixin, TimestampMixin):
    """二级标签：挂在类别下；不同类别允许同名标签。"""

    __tablename__ = "mixcut_tags"
    __table_args__ = (
        UniqueConstraint("category_id", "name", name="uq_mixcut_tags_category_name"),
        Index("ix_mixcut_tags_category", "category_id"),
    )

    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutProduct(Base, UUIDMixin, TimestampMixin):
    """业务分组：一张工单一个产品；产品全站共享，被引用后只能归档。"""

    __tablename__ = "mixcut_products"

    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class MixcutFolder(Base, UUIDMixin, TimestampMixin):
    """产品下的目录树；`parent_id` 为空串表示产品根目录。"""

    __tablename__ = "mixcut_folders"
    __table_args__ = (
        UniqueConstraint(
            "product_id", "parent_id", "name", name="uq_mixcut_folders_product_parent_name"
        ),
        Index("ix_mixcut_folders_product", "product_id"),
        Index("ix_mixcut_folders_parent", "parent_id"),
    )

    product_id: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutAsset(Base, UUIDMixin, TimestampMixin):
    """一条剪辑素材引用：指向一个素材库原片 + 一个产品/文件夹位置。"""

    __tablename__ = "mixcut_assets"
    __table_args__ = (
        # 同一产品、同一文件夹内，同一个原片最多一条引用；不同文件夹/产品可以各有一条。
        # 空串哨兵保证「未归属产品 / 未归档」也参与唯一性（PG 与 SQLite 语义一致）。
        UniqueConstraint(
            "product_id",
            "folder_id",
            "library_asset_id",
            name="uq_mixcut_assets_product_folder_library",
        ),
        Index("ix_mixcut_assets_library", "library_asset_id"),
        Index("ix_mixcut_assets_category", "category_id"),
        Index("ix_mixcut_assets_product", "product_id"),
        Index("ix_mixcut_assets_folder", "folder_id"),
    )

    # 可重复：同一原片可以在不同产品/文件夹下各有一条引用。
    library_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # 空串哨兵而不是 NULL：未归属产品 / 未归档，且 PG 与 SQLite 语义一致。
    product_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    folder_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    # 可空 = 「未分类」：允许先入库再补类别；不变量是未分类行**没有**标签。
    category_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str] = mapped_column(String(32), nullable=False)
    # 分类状态的版本：改类别 / 改标签时递增，**其他写（移动、复制）不动它**。
    #
    # 为什么需要：AI 建议是「发起时的判断」，人工可能在这期间已经把素材归好类。
    # 应用建议时必须能证明「这条素材从发起到现在没被人动过」，只比 `category_id`
    # 不够——人工把类别改成 B 又改回 A，两次写之间 AI 的结论已经不能代表现在。
    # 分类任务在建任务时把当前版本抄进建议（`asset_version`），应用时做 CAS。
    # 刻意**不叫** `state_version`：工单与素材库资产的 `state_version` 是通用乐观锁，
    # 这里只在分类状态（类别/标签）写入时前进，两者语义不同，别混用。
    classification_version: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )


class MixcutAssetProjection(Base, TimestampMixin):
    """素材库元数据的本地投影：列表/搜索/有效性判断不再跨模块实时查询。"""

    __tablename__ = "mixcut_asset_projections"
    __table_args__ = (
        Index("ix_mixcut_asset_projections_valid", "valid"),
        Index("ix_mixcut_asset_projections_synced", "synced_at"),
    )

    library_asset_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="video", nullable=False)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_cover: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    valid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    library_state: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class MixcutFramework(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_frameworks"
    __table_args__ = (Index("ix_mixcut_frameworks_owner", "owner_id"),)

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class MixcutOrder(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_orders"
    __table_args__ = (
        Index("ix_mixcut_orders_owner", "owner_id"),
        Index("ix_mixcut_orders_status", "status"),
        Index("ix_mixcut_orders_product", "product_id"),
    )

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(32), nullable=False)
    framework_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: 工单必选产品：段的硬边界从它开始（框架本身不存产品）
    product_id: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    cut_count: Mapped[int] = mapped_column(Integer, nullable=False)
    seed: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MixcutCut(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_cuts"
    __table_args__ = (
        UniqueConstraint("order_id", "index", name="uq_mixcut_cuts_order_index"),
        Index("ix_mixcut_cuts_order", "order_id"),
        # 工单内组合唯一：assetId 集合的 SHA-256。部分唯一索引排除「旧行（NULL）」
        # 与「已废弃 cut」——它们不该占住组合；并发靠这个索引兜底。
        Index(
            "uq_mixcut_cuts_order_combo",
            "order_id",
            "combo_signature",
            unique=True,
            sqlite_where=text(
                "combo_signature IS NOT NULL AND status != 'discarded'"
            ),
            postgresql_where=text(
                "combo_signature IS NOT NULL AND status != 'discarded'"
            ),
        ),
    )

    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    seed: Mapped[str] = mapped_column(String(40), nullable=False)
    picks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    #: B 画面扰动参数（版本 + zoom/rotation/调色/speed）；NULL = 旧数据不扰动。
    effects: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    #: 工单内组合签名：assetId 集合排序去重后的 SHA-256（64 hex）。
    #: 旧行为 NULL（部分唯一索引不约束旧行）；不做一次性回填。
    combo_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 自动字幕识别文本（ADR-0017）：审片渲染成功时写入；NULL = 旧单/无文本。
    subtitle_cues: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    #: 字幕文本版本（乐观锁）；编辑成功后 +1。
    subtitle_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    subtitle_edited_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    subtitle_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MixcutAssetTranscript(Base, TimestampMixin):
    """语音转写缓存：复合键 = 原片 + 模型 + 模型版本 + 语言。

    只读 `succeeded`；pending/running/failed 都不可用于选材。缓存键包含模型版本，
    换模型/精度/beam/vad/包版本后旧文本不会被误当新结果。空文本 + succeeded
    表示「无台词」，仍算转写成功。
    """

    __tablename__ = "mixcut_asset_transcripts"
    __table_args__ = (
        PrimaryKeyConstraint(
            "library_asset_id",
            "model",
            "model_version",
            "language",
            name="pk_mixcut_asset_transcripts",
        ),
        Index("ix_mixcut_asset_transcripts_status", "status"),
    )

    library_asset_id: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(32))
    model_version: Mapped[str] = mapped_column(String(80))
    language: Mapped[str] = mapped_column(String(16), default="zh")
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    segments: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    computed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MixcutCutAsset(Base, UUIDMixin):
    __tablename__ = "mixcut_cut_assets"
    __table_args__ = (
        # 一条成片里「同一段只能有一条素材」；同一素材允许出现在不同段
        # （组合去重由 cut 级签名与同区间检查负责，不再按 assetId 禁止复用）。
        UniqueConstraint(
            "cut_id", "segment_key", name="uq_mixcut_cut_assets_cut_segment"
        ),
        Index("ix_mixcut_cut_assets_asset", "asset_id"),
    )

    cut_id: Mapped[str] = mapped_column(String(32), nullable=False)
    segment_key: Mapped[str] = mapped_column(String(40), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)


class MixcutSegmentPool(Base, UUIDMixin, TimestampMixin):
    """段候选池快照：下单时按**素材库原片**去重后冻结，重做与审片可复现。

    同一原片只留一行，`mixcut_asset_id` 是当时那条代表引用；之后目录移动或
    引用被删都不影响这里 —— 历史工单仍靠 `library_asset_id` 找原片。
    """

    __tablename__ = "mixcut_segment_pools"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "segment_key",
            "library_asset_id",
            name="uq_mixcut_segment_pools_order_segment_asset",
        ),
        Index("ix_mixcut_segment_pools_order", "order_id"),
        Index("ix_mixcut_segment_pools_library", "library_asset_id"),
    )

    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    segment_key: Mapped[str] = mapped_column(String(40), nullable=False)
    library_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 代表引用 id（可空语义用空串）：引用删除后快照仍靠原片 id 渲染
    mixcut_asset_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class MixcutRender(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_renders"
    __table_args__ = (
        UniqueConstraint("cut_id", "attempt", name="uq_mixcut_renders_cut_attempt"),
        Index("ix_mixcut_renders_order", "order_id"),
        Index("ix_mixcut_renders_status", "status"),
    )

    cut_id: Mapped[str] = mapped_column(String(32), nullable=False)
    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    #: 渲染阶段（ADR-0017）：review=审片成片（默认）；final=通过后烧录字幕。
    kind: Mapped[str] = mapped_column(String(16), default="review", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    temp_key: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    temp_size_bytes: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_code: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    #: 受控错误详情（code/message/stage/exitCode/stderrTail/createdAt）；
    #: stderr 只存最后 4KB 且已脱敏。旧行为 NULL，接口用 error/error_code 兜底。
    error_detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    library_asset_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class MixcutReview(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_reviews"
    __table_args__ = (
        Index("ix_mixcut_reviews_cut", "cut_id"),
        Index("ix_mixcut_reviews_order", "order_id"),
    )

    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    cut_id: Mapped[str] = mapped_column(String(32), nullable=False)
    render_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), default="", nullable=False)


class MixcutSubmitLock(Base):
    """混剪提交容量锁：每 owner 一行，容量校验前 `SELECT ... FOR UPDATE`。

    **为什么需要一张表**：`_assert_render_capacity` 是「先 count 再插入」，
    50 个并发提交会一起看到 0 条在途、一起通过，超过单人在途上限。
    PG 的行锁必须落在一行已提交的记录上（`FOR UPDATE` 不能锁「不存在的行」），
    所以先 `INSERT ... ON CONFLICT DO NOTHING` 确保 owner 行存在，再锁它。
    同一 owner 的提交/重试/驳回重做因此串行化，锁在事务提交时释放。

    没有时间戳与业务字段：锁行只做互斥，长期保留、不需要清理。
    """

    __tablename__ = "mixcut_submit_locks"

    owner_id: Mapped[str] = mapped_column(String(32), primary_key=True)


class MixcutAssetTag(Base, UUIDMixin):
    """标签挂在**引用**上，不是原片上：同一原片的两条引用可以有不同标签。"""

    __tablename__ = "mixcut_asset_tags"
    __table_args__ = (
        UniqueConstraint("mixcut_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"),
        Index("ix_mixcut_asset_tags_tag", "tag_id"),
    )

    mixcut_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    tag_id: Mapped[str] = mapped_column(String(32), nullable=False)


class MixcutClassificationTask(Base, UUIDMixin, TimestampMixin):
    """一次手动发起的批量分类运行（最多 50 条素材；后台按每批 10 条拆成多个 job，串行调用）。

    **历史独立于素材**：任务与建议都不建外键、不随素材删除级联清理。删掉一条
    素材之后，"谁在什么时候用哪个模型给它判过什么" 仍然要查得到（对账与追溯
    的对象是那次付费调用，不是那条素材）。

    设置快照在**发起时**冻结：之后配置页改了模型或提示词，重开历史任务看到的
    仍是当时真正发出去的那一份，而不是现在生效的配置。
    """

    __tablename__ = "mixcut_classification_tasks"
    __table_args__ = (
        Index("ix_mixcut_classification_tasks_user", "created_by"),
        Index("ix_mixcut_classification_tasks_status", "status"),
    )

    #: 发起人（谁付的这次调用）
    created_by: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    #: 平台模型 id（已标「视频」能力的那一个）
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    #: 内置任务说明 + JSON schema 的版本号；改了提示词结构就换一个新值。
    #: 它和 system prompt（可配置，快照里另存）不是一回事：后者是用户的话，前者是契约。
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    #: 发起时生效的设置快照：模型、温度、token、超时/预算、额外参数、system prompt。
    #: 出参只回前几项，system prompt 只在库里留底（页面读它去配置页）。
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: 任务级失败原因（整批无法继续时）；单条失败写在建议的 `error` 上。
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MixcutClassificationSuggestion(Base, UUIDMixin, TimestampMixin):
    """模型对**一条素材**给出的建议；建议不是事实，只有应用后才写素材。

    `asset_id` 是剪辑素材**引用** id；`library_asset_id` 是发起时的原片 id，
    只做溯源快照（引用被删后仍能回答"当时分类的是哪个文件"）。两者都不做外键。

    ## 「同一素材最多一条待处理建议」由数据库兜底

    `uq_mixcut_classification_suggestions_active_asset` 是**部分唯一索引**：只对
    `pending` / `running` 的行生效。应用层先查一遍再插，但两人同时发起时两次
    「查无占用」都能通过；只有索引能让第二条插入失败（转成 422，而不是双收费）。
    """

    __tablename__ = "mixcut_classification_suggestions"
    __table_args__ = (
        Index("ix_mixcut_classification_suggestions_task", "task_id"),
        Index("ix_mixcut_classification_suggestions_asset", "asset_id"),
        Index("ix_mixcut_classification_suggestions_status", "status"),
        # 部分唯一索引：同一素材同时最多一条「待处理 / 运行中」建议。
        # `sqlite_where` 与 `postgresql_where` 都要给：测试跑 sqlite、生产跑 PG。
        Index(
            "uq_mixcut_classification_suggestions_active_asset",
            "asset_id",
            unique=True,
            sqlite_where=text("status IN ('pending', 'running')"),
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
    )

    task_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 剪辑素材引用 id（接口与前端认这个）
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 发起时的素材库原片 id（溯源用，不做外键）
    library_asset_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: 任务内的顺序 = 发起时用户勾选的顺序；读取按它排序（时间戳在同批里会打平）。
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    #: 空值 = 模型判断不出类别（或还没跑）；此时 `tag_ids` 必为空。
    category_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tag_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    #: 模型原始回复：留底用于「是模型问题还是解析问题」；读取接口默认不返回。
    raw_response: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: 模型调用耗时（毫秒）；没跑过是 0
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: 发起时的素材分类版本（`MixcutAsset.classification_version`）：应用时用它做 CAS。
    asset_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: 应用信息：谁、何时、真正写进素材的类别/标签（人工可改建议后再应用）
    applied_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    applied_category_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    applied_tag_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)


class MixcutSceneBoundary(Base, TimestampMixin):
    """素材库原片的镜头边界缓存（ADR-0004）。

    一条原片一行，按 `library_asset_id` 直接做主键：检测是**全片解码**量级，
    缓存只服务「片段时长 + 随机入点」这一个读者。`detector_version` 与
    `duration_sec` 一起构成幂等键——检测算法升级或素材时长变化都应重算，
    旧缓存不能被当成新素材的结果。
    """

    __tablename__ = "mixcut_scene_boundaries"

    library_asset_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: 检测时的原片时长（秒）：时长变化说明素材被替换，缓存要重算。
    duration_sec: Mapped[float] = mapped_column(Float, nullable=False)
    #: 检测器版本（`scene.DETECTOR_VERSION`）；升级后旧缓存自然失效。
    detector_version: Mapped[str] = mapped_column(
        String(32), default="", nullable=False
    )
    #: 镜头边界时间点（秒），升序；不含 0 与结尾。
    boundaries: Mapped[list[float]] = mapped_column(JSON, default=list, nullable=False)
    #: ok（有边界）/ empty（静帧无边界）/ failed（检测失败，避免每次重试）
    status: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    computed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
