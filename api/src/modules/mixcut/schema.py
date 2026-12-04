"""混剪出入参。字段 snake_case，序列化自动转 camelCase。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime
from modules.mixcut.frameworks import MixcutOrderConfig, MixcutOrderSegment


class MixcutCategoryOut(CamelModel):
    id: str
    name: str
    sort_order: int
    asset_count: int
    framework_count: int = 0


class MixcutTagOut(CamelModel):
    id: str
    category_id: str
    name: str
    sort_order: int
    asset_count: int
    framework_count: int = 0


class MixcutTaxonomyOut(CamelModel):
    categories: list[MixcutCategoryOut] = Field(default_factory=list)
    tags: list[MixcutTagOut] = Field(default_factory=list)
    #: 当前范围内未分类的引用数：类别计数之和 + 它 = 范围内有效引用数
    unclassified: int = 0


class MixcutAssetSummaryOut(CamelModel):
    """产品墙特殊卡的全站计数。"""

    all_references: int = 0
    unassigned: int = 0
    unfiled: int = 0
    unclassified: int = 0
    invalid: int = 0


class MixcutProductPreviewOut(CamelModel):
    """产品卡上的视频缩略图（取最近加入、可用且有封面的视频）。"""

    reference_id: str
    name: str
    duration_sec: float | None = None
    cover_url: str | None = None


class MixcutProductOut(CamelModel):
    id: str
    name: str
    sort_order: int
    archived: bool = False
    #: 引用数（不是去重后的素材数）
    asset_count: int = 0
    folder_count: int = 0
    video_count: int = 0
    image_count: int = 0
    total_duration_sec: float = 0
    updated_at: UtcDateTime | None = None
    preview_assets: list[MixcutProductPreviewOut] = Field(default_factory=list)


class MixcutFolderOut(CamelModel):
    id: str
    product_id: str
    #: 空串 = 产品根目录
    parent_id: str = ""
    name: str
    sort_order: int
    asset_count: int = 0


class MixcutProductIn(CamelModel):
    name: str = Field(min_length=1, max_length=80)
    sort_order: int = 0


class MixcutProductPatchIn(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    sort_order: int | None = None
    archived: bool | None = None


class MixcutFolderIn(CamelModel):
    product_id: str = Field(min_length=1, max_length=32)
    #: 空串 = 建在产品根目录
    parent_id: str = ""
    name: str = Field(min_length=1, max_length=80)
    sort_order: int = 0


class MixcutFolderPatchIn(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    #: 传空串表示移到产品根目录；移动会校验深度与循环
    parent_id: str | None = None
    sort_order: int | None = None


class MixcutAssetOut(CamelModel):
    #: 引用 id：接口与前端从此用它定位一条剪辑素材
    id: str
    library_asset_id: str
    #: 空串 = 未归属产品 / 未归档
    product_id: str = ""
    folder_id: str = ""
    name: str
    kind: str
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False
    cover_url: str | None = None
    stream_url: str | None = None
    #: None = 未分类（此时 `tag_ids` 一定为空）
    category_id: str | None
    tag_ids: list[str] = Field(default_factory=list)
    valid: bool
    created_at: UtcDateTime


class MixcutAssetsIn(CamelModel):
    library_asset_ids: list[str] = Field(min_length=1, max_length=200)
    #: 不传 = 暂不分类；此时不能再传标签
    category_id: str | None = None
    tag_ids: list[str] = Field(default_factory=list)
    product_id: str = ""
    folder_id: str = ""


class MixcutAssetsAddedOut(CamelModel):
    added: int
    skipped: int


class MixcutAssetCopyIn(CamelModel):
    """把选中的引用复制到目标位置：类别与标签从源引用克隆，不复制字节。"""

    #: 引用 id（不是素材库原片 id）
    asset_ids: list[str] = Field(min_length=1, max_length=200)
    #: 目标产品；空串 = 未归属产品
    product_id: str = ""
    #: 目标文件夹；空串 = 未归档。非空时必须属于目标产品
    folder_id: str = ""


class MixcutAssetMoveIn(CamelModel):
    """把选中的引用移动到目标位置（剪贴板的剪切/粘贴；跨产品也允许）。"""

    asset_ids: list[str] = Field(min_length=1, max_length=200)
    product_id: str = ""
    folder_id: str = ""


class MixcutAssetsCopiedOut(CamelModel):
    #: 真正新建的引用条数
    copied: int
    #: 目标位置已有同一原片而未复制的条数
    skipped: int


class MixcutAssetsMovedOut(CamelModel):
    #: 真正落位的引用条数（已在目标位置也算落位）
    moved: int
    #: 目标位置已有同一原片而留在原地的条数
    skipped: int


class MixcutFolderCopyIn(CamelModel):
    """复制文件夹：新目录 + 目录结构 + 其中引用的新引用。"""

    #: 目标产品；空串 = 复制到源文件夹所在产品
    product_id: str = ""
    #: 目标父目录；空串 = 目标产品根目录
    parent_id: str = ""
    #: 不传则沿用原名；与目标父级同名时自动加「（副本）」
    name: str | None = Field(default=None, min_length=1, max_length=80)


class MixcutFolderCopyOut(CamelModel):
    folder: MixcutFolderOut
    #: 新建的目录数（含根）
    copied_folders: int
    #: 新建的引用数
    copied_assets: int
    #: 因同一目录已有同一原片而跳过的条数
    skipped: int


class MixcutAssetPatchIn(CamelModel):
    category_id: str | None = None
    tag_ids: list[str] | None = None


class MixcutAssetRemovedOut(CamelModel):
    removed: bool


class MixcutRemovedOut(CamelModel):
    removed: bool


class MixcutTaxonomyNameIn(CamelModel):
    name: str = Field(min_length=1, max_length=40)
    sort_order: int = 0


class MixcutTagCreateIn(MixcutTaxonomyNameIn):
    category_id: str = Field(min_length=1, max_length=32)


class MixcutTaxonomyPatchIn(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    sort_order: int | None = None


class MixcutBulkIn(CamelModel):
    #: 引用 id（不是素材库原片 id）
    asset_ids: list[str] = Field(min_length=1, max_length=200)
    action: Literal[
        "setCategory",
        "addTags",
        "removeTags",
        "remove",
        "setProduct",
        "moveFolder",
    ]
    category_id: str | None = None
    tag_ids: list[str] = Field(default_factory=list)
    #: setProduct 的目标产品；空串 = 移回未归属
    product_id: str | None = None
    #: moveFolder 的目标文件夹；空串 = 移回未归档
    folder_id: str | None = None


class MixcutBulkOut(CamelModel):
    #: 真正落位/生效的条数
    affected: int
    #: 因目标位置已有同一原片而未移动的条数（只有移动类动作会非零）
    skipped: int


class MixcutShortageOut(CamelModel):
    """某一段不够用：`available` 是去重后可用的原片数，缺口 = 条数 - 可出条数。"""

    segment_key: str
    available: int
    missing: int = 0


class MixcutSegmentEstimateOut(CamelModel):
    """单段估算：候选数、补充/取消数、按本段单独能出几条、缺口。"""

    segment_key: str
    category_id: str
    #: 去重后的可用原片数（候选池大小，已去掉取消、加上补充）
    candidate_count: int
    #: 手动补充 / 取消的原片条数（选了多少，不是生效了多少）
    include_count: int = 0
    exclude_count: int = 0
    #: 只按这一段算，最多能凑出几条整单（候选数 × 同一素材最多用几次）
    max_cuts: int
    #: = max(0, 条数 - 可出条数)
    shortage: int = 0


class MixcutEstimateIn(CamelModel):
    #: 工单必选产品：段的硬边界从它开始，所以估算也要它
    product_id: str = Field(min_length=1, max_length=32)
    framework_id: str | None = None
    config: MixcutOrderConfig | None = None
    cut_count: int = Field(default=1, ge=1, le=50)
    preview_seed: str | None = None


class MixcutEstimateOut(CamelModel):
    max_cuts: int
    preview_seed: str
    segments: list[MixcutSegmentEstimateOut] = Field(default_factory=list)
    shortages: list[MixcutShortageOut] = Field(default_factory=list)


class MixcutPoolPreviewIn(CamelModel):
    """补充/取消选择器的数据源：一次只解析一段。"""

    product_id: str = Field(min_length=1, max_length=32)
    segment: MixcutOrderSegment
    #: 范围内、范围外**各**最多返回多少条原片；某一侧更多时前端按该侧的
    #: `scopeCount` / `outsideCount` 与 `*Truncated` 说明「只显示前 N 条」
    limit: int = Field(default=200, ge=1, le=500)


class MixcutPoolAssetOut(CamelModel):
    """池子里的一个原片（按原片去重，带代表引用所在目录与标签）。"""

    library_asset_id: str
    reference_id: str
    name: str
    duration_sec: float | None = None
    folder_id: str = ""
    folder_name: str = ""
    tag_ids: list[str] = Field(default_factory=list)
    #: 是否落在当前文件夹/标签范围内：在范围内就不必再「补充」
    in_scope: bool = False
    #: 是否在最终候选池里（取消优先：取消了就不在）
    in_pool: bool = False


class MixcutPoolPreviewOut(CamelModel):
    """两组成员分开返回：范围内（取消侧）与范围外（补充侧）各自截断、各自计数。

    分开是为了让「范围内」的素材不被范围外的素材挤出前 N 条：大产品 + 小范围时，
    取消侧仍能拿到要取消的那几条，补充侧收窄目录/标签也确实会换一批条目。
    """

    segment_key: str
    category_id: str
    #: 最终候选池的原片数
    candidate_count: int
    #: 硬边界内（当前产品 + 类别）的原片总数：「能补充的范围」有多大
    eligible_count: int
    #: 落在当前目录/标签范围内的原片总数
    scope_count: int = 0
    #: `scope_assets` 是否被 `limit` 截断
    scope_truncated: bool = False
    #: 范围内原片的明细（取消侧的数据源）
    scope_assets: list[MixcutPoolAssetOut] = Field(default_factory=list)
    #: 硬边界内、目录/标签范围外的原片总数
    outside_count: int = 0
    #: `outside_assets` 是否被 `limit` 截断
    outside_truncated: bool = False
    #: 范围外原片的明细（补充侧的数据源）
    outside_assets: list[MixcutPoolAssetOut] = Field(default_factory=list)


class MixcutOrderIn(CamelModel):
    title: str | None = Field(default=None, max_length=120)
    #: 工单必选产品；框架本身不存产品，可以跨产品复用
    product_id: str = Field(min_length=1, max_length=32)
    framework_id: str | None = None
    config: MixcutOrderConfig | None = None
    cut_count: int = Field(default=1, ge=1, le=50)
    preview_seed: str | None = None
    reviewer_id: str | None = None
    submit: bool = False
    #: 「同款再下单」的来源工单：归档产品只能靠它新建。只是请求字段，不落单
    reuse_order_id: str | None = Field(default=None, max_length=32)


class MixcutPickOut(CamelModel):
    segment_key: str
    category_id: str
    asset_id: str
    name: str
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False


class MixcutRenderOut(CamelModel):
    id: str
    attempt: int
    status: str
    progress: int
    video_url: str | None = None
    library_asset_id: str = ""
    duration_sec: float | None = None
    error: str = ""


class MixcutCutOut(CamelModel):
    id: str
    index: int
    status: str
    picks: list[MixcutPickOut] = Field(default_factory=list)
    render: MixcutRenderOut | None = None
    review_decision: str = ""
    review_reason: str = ""
    reviewed_at: UtcDateTime | None = None


class MixcutSegmentCountOut(CamelModel):
    """工单详情里的段池规模：只给数量，不回传大池。"""

    segment_key: str
    library_asset_count: int


class MixcutOrderOut(CamelModel):
    id: str
    title: str
    owner_id: str
    reviewer_id: str
    framework_id: str
    product_id: str
    status: str
    cut_count: int
    state_version: int = 0
    error: str = ""
    config: MixcutOrderConfig
    segment_counts: list[MixcutSegmentCountOut] = Field(default_factory=list)
    cuts: list[MixcutCutOut] = Field(default_factory=list)
    created_at: UtcDateTime
    submitted_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None


class MixcutOrderReuseOut(CamelModel):
    title: str
    reviewer_id: str
    #: 默认沿用原工单产品；用户换产品后由前端清空文件夹与手选例外
    product_id: str
    config: MixcutOrderConfig
    cut_count: int


class MixcutReviewIn(CamelModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(default="", max_length=300)
    on_reject: Literal["remake", "discard"] | None = None


class MixcutReviewResultOut(CamelModel):
    cut_id: str
    ok: bool
    message: str = ""


class MixcutReviewBatchOut(CamelModel):
    results: list[MixcutReviewResultOut] = Field(default_factory=list)


class MixcutReviewerOut(CamelModel):
    id: str
    name: str


class MixcutReviewOut(CamelModel):
    id: str
    order_id: str
    cut_id: str
    render_id: str
    reviewer_id: str
    decision: str
    reason: str
    created_at: UtcDateTime


class MixcutOrderReviewOut(CamelModel):
    order: MixcutOrderOut
    reviews: list[MixcutReviewOut] = Field(default_factory=list)
    approved_count: int = 0
    rejected_count: int = 0
    pending_count: int = 0


class MixcutOrderPatchIn(CamelModel):
    title: str | None = Field(default=None, max_length=120)
    config: MixcutOrderConfig | None = None
    cut_count: int | None = Field(default=None, ge=1, le=50)
    reviewer_id: str | None = None
