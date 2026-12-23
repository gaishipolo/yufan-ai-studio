"""混剪出入参。字段 snake_case，序列化自动转 camelCase。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator

from core.response import DEFAULT_PAGE_SIZE
from core.schema import CamelModel, UtcDateTime
from modules.mixcut.classification_config import (
    DEFAULT_BUDGET_SEC,
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SEC,
    MAX_CLASSIFY_SELECTION_SIZE,
    MAX_MODEL_ID_LENGTH,
    MAX_SYSTEM_PROMPT,
    MAX_TOKENS_LIMIT,
    TIMEOUT_LIMIT_SEC,
)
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
    created_at: UtcDateTime | None = None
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


class MixcutReferencedIdsOut(CamelModel):
    """某个目标位置已经引用过的素材库原片 id（去重、按 id 升序、不分页）。

    只给 id、不给元数据：调用方（素材选择器）只拿它做「已在该位置」的
    排除/禁用判断，返回整行会把几千条引用的响应白白放大一个数量级。
    """

    #: 始终返回（无引用时是空数组），因此不设默认值 —— 让契约里也保持必需。
    library_asset_ids: list[str]
    total: int


class MixcutClassifyTestIn(CamelModel):
    """LLM 配置页「素材分类测试」的一次运行参数。

    测试只读：不写素材、不写建议、不改生产配置。`asset_id` 是剪辑素材**引用**
    id；原片超过全局上下限时直接 400，不做抽帧、压缩或换 File ID。
    """

    #: 剪辑素材引用 id（不是素材库原片 id）
    asset_id: str = Field(
        min_length=1, max_length=32, description="剪辑素材引用 id（不是素材库原片 id）"
    )
    #: 平台模型 id（必须已标记「视频」能力，形如 primary/qwen-vl）
    model_id: str = Field(
        min_length=1,
        max_length=120,
        description="平台模型 id；必须已在 LLM 配置里标记 video 能力",
    )
    #: 备用模型（可选）：主模型调用或解析失败后再试一次；同样必须标记「视频」能力
    fallback_model: str = Field(
        default="",
        max_length=120,
        description="备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力",
    )
    #: 临时 system prompt；留空用内置默认提示词（任务说明与输出 schema 始终内置）
    system_prompt: str = Field(
        default="",
        description="临时 system prompt；留空用内置默认（任务说明与 JSON schema 始终内置）",
    )
    #: 临时用户指令模板；留空用内置默认模板。可用占位符见 description
    user_prompt_template: str = Field(
        default="",
        description=(
            "临时用户指令模板；留空用内置默认"
            "（可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}}）"
        ),
    )
    temperature: float = Field(
        default=DEFAULT_TEMPERATURE, ge=0, le=2, description="采样温度 0–2"
    )
    max_tokens: int = Field(
        default=DEFAULT_MAX_TOKENS,
        ge=1,
        le=MAX_TOKENS_LIMIT,
        description="最大输出 token",
    )
    #: 单次请求超时（秒）；总预算更小时以总预算为准
    timeout_sec: float = Field(
        default=DEFAULT_TIMEOUT_SEC,
        gt=0,
        le=TIMEOUT_LIMIT_SEC,
        description="单次请求超时（秒），上限 600",
    )
    #: 整次测试的总预算（秒），从发起时刻算起
    budget_sec: float = Field(
        default=DEFAULT_BUDGET_SEC,
        gt=0,
        le=TIMEOUT_LIMIT_SEC,
        description="整次测试总预算（秒），上限 600",
    )
    #: 额外透传给供应商的请求参数（如 top_p / seed）；不能覆盖结构字段与专用参数
    extra_params: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "额外供应商参数（如 top_p）；不能包含 "
            "model/messages/stream/temperature/max_tokens"
        ),
    )


class MixcutClassifyParsedOut(CamelModel):
    """模型输出里解析出来的建议（测试不落库）。"""

    #: 空串 = 模型判断不出类别（此时 tag_ids 必为空）
    category_id: str = Field(description="建议类别 id；空串表示判断不出")
    category_name: str = Field(default="", description="建议类别名")
    tag_ids: list[str] = Field(default_factory=list, description="建议标签 id 列表")
    tag_names: list[str] = Field(default_factory=list, description="建议标签名列表")
    confidence: float = Field(description="置信度 0–1")
    reason: str = Field(description="模型给出的简短理由")


class MixcutClassifyUsageOut(CamelModel):
    prompt_tokens: int = Field(default=0, description="输入 token")
    completion_tokens: int = Field(default=0, description="输出 token")
    total_tokens: int = Field(default=0, description="合计 token")


class MixcutClassifyTestOut(CamelModel):
    """分类测试结果：解析结果、原始响应、用量与耗时。

    `ok=false` 表示**模型回复解析失败**（HTTP 仍是 200，因为调用本身成功且已计费）；
    这时 `raw_response` 与 `error` 一定同时返回，页面必须把两者都显示出来。
    """

    ok: bool = Field(description="模型回复是否解析成功；false 时看 error 与 rawResponse")
    #: 实际使用的平台模型 id（响应里没有时回填请求值）
    model: str = Field(default="", description="实际使用的平台模型 id")
    #: 解析成功时的建议；解析失败为 None
    result: MixcutClassifyParsedOut | None = Field(
        default=None, description="解析后的建议；ok=false 时为 null"
    )
    raw_response: str = Field(default="", description="模型原始回复")
    finish_reason: str = Field(default="", description="上游 finish_reason")
    usage: MixcutClassifyUsageOut = Field(
        default_factory=MixcutClassifyUsageOut, description="token 用量"
    )
    elapsed_ms: int = Field(default=0, description="模型调用耗时（毫秒）")
    #: 解析失败原因；`ok=true` 时为空串
    error: str = Field(default="", description="解析失败原因；ok=true 时为空")


class MixcutClassifyTaskIn(CamelModel):
    """从未分类素材发起一次分类任务。

    只传素材：模型、提示词与参数来自 LLM 配置页保存的生产配置，并在发起时冻结
    成任务快照——否则「确认弹窗里的模型」和「真正发出去的模型」可能不是同一个。
    """

    #: 剪辑素材引用 id（不是素材库原片 id）；1–50 条、重复直接拒绝
    asset_ids: list[str] = Field(
        default_factory=list,
        description=(
            f"剪辑素材引用 id 列表；{MAX_CLASSIFY_SELECTION_SIZE} 条以内、重复直接拒绝"
            "（不去重）、且必须都是未分类视频"
        ),
    )


class MixcutClassifyTaskSettingsOut(CamelModel):
    """发起时冻结的分类设置快照（不含 system prompt：提示词在 LLM 配置页管）。"""

    model: str = Field(description="发起时使用的平台模型 id")
    #: 发起时冻结的备用模型 id（可选，空串表示未配置）
    fallback_model: str = Field(default="", description="发起时使用的备用模型 id；空串表示未配置")
    temperature: float = Field(description="采样温度 0–2")
    max_tokens: int = Field(description="最大输出 token")
    timeout_sec: float = Field(description="单条请求超时（秒）")
    #: 逐条预算：一条素材从读盘到模型调用结束的总时长上限（整批串行、按条累计）
    budget_sec: float = Field(description="单条素材调用的总预算（秒）；整批串行按条累计")
    extra_params: dict[str, Any] = Field(
        default_factory=dict, description="发起时使用的额外供应商参数"
    )


class MixcutClassifySuggestionOut(CamelModel):
    """一条素材的建议与它的执行结果。

    `raw_response` 默认不返回（可能几 KB，一屏 50 条纯浪费带宽）：
    需要定位「模型问题还是解析问题」时带 `includeRaw=true` 再读。
    """

    id: str
    #: 剪辑素材引用 id；引用被删后历史仍保留这一行
    asset_id: str
    #: 发起时的素材库原片 id（溯源用）
    library_asset_id: str = ""
    #: 任务内顺序 = 发起时用户勾选的顺序；读取按它排序
    position: int = 0
    #: 待处理 / 运行 / 成功 / 失败 / 已应用 / 已跳过
    status: str
    #: 空值 = 模型判断不出类别（或还没跑）；此时 `tag_ids` 为空
    category_id: str | None = None
    tag_ids: list[str] = Field(default_factory=list)
    confidence: float | None = None
    reason: str = ""
    #: 失败或跳过的原因（成功时为空）
    error: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    elapsed_ms: int = 0
    #: 发起时的素材分类版本：应用时用它判断素材是否已被人工改过
    asset_version: int = 0
    applied_by: str = ""
    #: 应用人显示名（按当前昵称现取；未应用时为空）
    applied_by_name: str = ""
    applied_at: UtcDateTime | None = None
    applied_category_id: str | None = None
    applied_tag_ids: list[str] = Field(default_factory=list)
    #: 模型原始回复；只有 `includeRaw=true` 时才有值
    raw_response: str = ""


class MixcutClassifyTaskOut(CamelModel):
    """任务状态、汇总与逐条建议。

    汇总计数由执行方维护（总数在建任务时确定；跳过条数按建议现算）；逐条状态才是
    界面上的进度来源——`succeeded + failed + skipped` 与任务总数不一定相等（还在
    排队/运行的条目既不算成功也不算跳过）。
    """

    id: str
    #: 排队 / 运行 / 完成 / 取消 / 失败
    status: str
    #: 发起人
    created_by: str
    #: 发起人显示名（按当前昵称现取；查不到时退回昵称/用户名，为空则只显示 id）
    created_by_name: str = ""
    model: str
    #: 内置任务说明与 JSON schema 的版本
    prompt_version: str
    settings: MixcutClassifyTaskSettingsOut
    total_count: int = 0
    #: 成功条数；**已应用的也算成功**（应用只是建议的下一步，不是失败）
    succeeded_count: int = 0
    failed_count: int = 0
    #: 已跳过条数：取消时还没开始的、应用时素材已被人工处理/删除/明确不采纳的；
    #: 按建议真实状态现算，与 `suggestions[].status == "skipped"` 的条数一致
    skipped_count: int = 0
    #: 任务级失败原因（整批无法继续时）；单条失败看 `suggestions[].error`
    error: str = ""
    created_at: UtcDateTime
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
    suggestions: list[MixcutClassifySuggestionOut] = Field(default_factory=list)


class MixcutClassifyTaskSummaryOut(CamelModel):
    """任务历史列表里的一行：只回答「谁、何时、用哪个模型、几成几败」。

    刻意不带逐条建议：分页默认一页 24 条（素材库历史弹窗显式要 10 条）、每条最多
    50 条建议，全带上就是一页 1200 行的读取，而这个页面只用来挑一条任务重新打开。
    要看建议就点进去读详情。
    """

    id: str
    #: 排队 / 运行 / 完成 / 取消 / 失败
    status: str
    #: 发起人 id 与显示名（显示名按当前昵称现取）
    created_by: str
    created_by_name: str = ""
    model: str
    #: 内置任务说明与 JSON schema 的版本（不是可配的 system prompt）
    prompt_version: str
    total_count: int = 0
    #: 成功条数；已应用的也算成功（与详情同一口径）
    succeeded_count: int = 0
    failed_count: int = 0
    #: 定案为跳过的条数（取消时未开始的、应用时素材已被人工处理/明确不采纳的）
    skipped_count: int = 0
    #: 任务级失败原因；单条失败看详情里的逐条建议
    error: str = ""
    created_at: UtcDateTime
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None


class MixcutClassifyApplyItemIn(CamelModel):
    """应用一条建议时**人工编辑后**的类别与标签。

    `category_id` 为空 = 操作人明确不采纳这条建议：服务端把建议置为「已跳过」，
    素材保持未分类，不写任何标签（未分类素材不能带标签）。`tag_ids` 可以留空，
    表示只写类别；换类别时标签必须一起换成新类别词表里的项，否则整条跳过。
    """

    #: 要应用的建议 id（必须属于路径里的任务）
    suggestion_id: str = Field(description="分类建议 id")
    #: 空 = 跳过这条建议，素材保持未分类
    category_id: str | None = Field(
        default=None,
        description="人工确认后的类别 id；null 表示跳过这条建议、素材保持未分类",
    )
    #: 人工勾选后的标签；空数组 = 只写类别
    tag_ids: list[str] = Field(
        default_factory=list,
        description="人工勾选后的标签 id；必须属于所选类别，空数组表示只写类别",
    )


class MixcutClassifyApplyIn(CamelModel):
    """应用一批（部分或全部）已完成的建议。

    一次请求只处理这个任务里被勾选的条目；未出现的建议保持原状。批内某条冲突
    （素材已被人工分类、版本已变、标签非法等）不会让整批失败，结果里逐条给出原因。
    """

    items: list[MixcutClassifyApplyItemIn] = Field(
        default_factory=list,
        description=(
            f"要应用的建议及人工编辑后的类别/标签；{MAX_CLASSIFY_SELECTION_SIZE} 条以内"
        ),
    )


class MixcutClassifyApplyResultOut(CamelModel):
    """单条建议的应用结果：`applied` 才真正写入素材。"""

    suggestion_id: str
    #: 剪辑素材引用 id（建议上的那份快照）
    asset_id: str
    #: applied = 已写入素材；skipped = 未写入，原因见 reason
    status: Literal["applied", "skipped"]
    #: 实际写入素材的类别；跳过时为 null
    category_id: str | None = None
    #: 实际写入素材的标签；跳过时为空
    tag_ids: list[str] = Field(default_factory=list)
    #: 跳过原因（已应用 / 已分类 / 版本变化 / 标签非法等）；应用成功为空串。
    #: `skipped` 不等于建议被定案：已分类/已删除/明确不采纳才把建议置 `skipped`，
    #: 类别或标签写错的条目建议保持可应用，改对后可重试
    reason: str = ""


class MixcutClassifyApplyOut(CamelModel):
    """一次应用的结果汇总 + 刷新后的任务（建议状态与任务计数一致）。

    `skipped` 是**这次请求**没写成的条数（含「类别写错、改对重试」这类校验失败），
    与 `task.skippedCount`（建议真正定案为已跳过的条数）不是同一口径。
    """

    applied: int = 0
    skipped: int = 0
    results: list[MixcutClassifyApplyResultOut] = Field(default_factory=list)
    #: 应用后的任务详情：建议状态、逐条建议与重新计算的汇总都在这里
    task: MixcutClassifyTaskOut


class MixcutClassificationSettingsOut(CamelModel):
    """素材分类的生产配置：模型、提示词、参数与预算。

    `customized=false` 表示库里没有保存过，返回的是代码默认值；`model` 为空串
    说明还没有选择视频模型，生产任务发起前必须显式保存。
    """

    #: 平台模型 id；空串 = 还没保存过视频模型
    model: str = Field(default="", description="平台模型 id；空串表示还没保存")
    #: 备用模型 id；空串 = 未配置
    fallback_model: str = Field(default="", description="备用模型 id（可选）；空串表示未配置")
    system_prompt: str = Field(description="生产分类的 system prompt")
    user_prompt_template: str = Field(description="生产分类的用户指令模板")
    temperature: float = Field(description="采样温度 0–2")
    max_tokens: int = Field(description="最大输出 token")
    #: 单次请求超时（秒）
    timeout_sec: float = Field(description="单次请求超时（秒）")
    #: 逐条调用的总预算（秒），保证不小于单次超时：生产任务按条累计
    budget_sec: float = Field(description="单条调用的总预算（秒）；保证不小于单次超时")
    extra_params: dict[str, Any] = Field(
        default_factory=dict, description="额外供应商参数（必须是 JSON 对象）"
    )
    customized: bool = Field(
        default=False, description="是否保存过覆盖配置；false 表示代码默认值"
    )


class MixcutClassifyModelOut(CamelModel):
    """当前生产分类模型 id（轻量只读）。

    素材库发起确认只需要摊开「会调用哪个付费模型」；提示词、采样参数和预算
    仍留在 ``GET /mixcut/classification/settings``（``llm_config:read``），
    不因为发起确认的 ``mixcut:asset:classify`` 权限一起下发。

    ``model`` 为空串表示还没保存过视频模型，此时后端拒绝发起任务。
    """

    #: 平台模型 id；空串 = 还没保存过视频模型
    model: str = Field(default="", description="当前生产分类模型 id；空串表示还没保存")


class MixcutClassificationSettingsIn(CamelModel):
    """保存素材分类生产配置；测试页只有显式保存才提交这一份。"""

    #: 平台模型 id（必须已标记「视频」能力）
    model: str = Field(
        min_length=1,
        max_length=MAX_MODEL_ID_LENGTH,
        description="平台模型 id；必须已在 LLM 配置里标记 video 能力",
    )
    #: 备用模型 id（可选）：主模型失败后再试一次，同样必须标记「视频」能力
    fallback_model: str = Field(
        default="",
        max_length=MAX_MODEL_ID_LENGTH,
        description="备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力",
    )
    system_prompt: str = Field(
        max_length=MAX_SYSTEM_PROMPT,
        description="生产分类的 system prompt；不能为空或只有空白",
    )
    user_prompt_template: str = Field(
        default="",
        max_length=MAX_SYSTEM_PROMPT,
        description=(
            "生产分类的用户指令模板；留空用内置默认；"
            "可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}}"
        ),
    )
    temperature: float = Field(
        default=DEFAULT_TEMPERATURE, ge=0, le=2, description="采样温度 0–2"
    )
    max_tokens: int = Field(
        default=DEFAULT_MAX_TOKENS,
        ge=1,
        le=MAX_TOKENS_LIMIT,
        description="最大输出 token",
    )
    timeout_sec: float = Field(
        default=DEFAULT_TIMEOUT_SEC,
        gt=0,
        le=TIMEOUT_LIMIT_SEC,
        description="单次请求超时（秒）",
    )
    budget_sec: float = Field(
        default=DEFAULT_BUDGET_SEC,
        gt=0,
        le=TIMEOUT_LIMIT_SEC,
        description="整次任务总预算（秒），不能小于单次超时",
    )
    extra_params: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "额外供应商参数（必须是 JSON 对象）；不能包含 "
            "model/messages/stream/temperature/max_tokens"
        ),
    )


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
    #: 可读原因（如组合重复 / 同一素材同一源区间重复 / 口播判重）；空串 = 只有段级缺口。
    reason: str = ""


class MixcutSegmentEstimateOut(CamelModel):
    """单段估算：候选数、补充/取消数、按本段单独能出几条、缺口。"""

    segment_key: str
    category_id: str
    #: 去重后的可用原片数（候选池大小，已去掉取消、加上补充）
    candidate_count: int
    #: 手动补充 / 取消的原片条数（选了多少，不是生效了多少）
    include_count: int = 0
    exclude_count: int = 0
    #: 只按这一段算，最多能凑出几条整单（同一素材最多用 0=不限时按请求条数；
    #: 否则 候选数 × 上限；实际可出条数还要受组合唯一/同区间/口播约束）
    max_cuts: int
    #: = max(0, 条数 - 可出条数)
    shortage: int = 0
    #: 这一段的时长下界（秒）：抽到候选里最短的那条时，这段有多长。
    #: 默认片段是完整原片（ADR-0001），时长不由用户定，只能给出上下界；
    #: 段里设了片段时长（clipDurationSec）时按它夹住；
    #: 超过单段时长上限（运维配置）的素材选不上，不参与区间。
    min_duration_sec: float | None = None
    #: 这一段的时长上界（秒）：抽到候选里最长的那条时，这段有多长
    max_duration_sec: float | None = None


class MixcutEstimateIn(CamelModel):
    #: 工单必选产品：段的硬边界从它开始，所以估算也要它
    product_id: str = Field(min_length=1, max_length=32)
    framework_id: str | None = None
    config: MixcutOrderConfig | None = None
    cut_count: int = Field(default=1, ge=1, le=50)
    preview_seed: str | None = Field(default=None, max_length=32)


class MixcutVoiceoverPrepareIn(CamelModel):
    """语音转写准备（口播去重/自动字幕共用）：与 estimate/create 同一产品/框架/config 解析路径。"""

    product_id: str = Field(min_length=1, max_length=32)
    framework_id: str | None = None
    config: MixcutOrderConfig | None = None
    retry_failed: bool = False


class MixcutVoiceoverStatusOut(CamelModel):
    """prepare 的计数与状态；`enabled` = 口播去重 ≠ off 或 自动字幕开。

    重复 POST 同一请求即可轮询。
    """

    enabled: bool
    model: str
    model_version: str
    language: str
    total: int = 0
    succeeded: int = 0
    pending: int = 0
    running: int = 0
    failed: int = 0
    no_audio: int = 0
    ready: bool = False
    enqueued: int = 0
    failed_asset_ids: list[str] = Field(default_factory=list)
    failed_truncated: bool = False


class MixcutVoiceoverTermOut(CamelModel):
    """口播词表一行：错误形式 → 正确形式；歧义项备注「待确认」。

    只读展示用，不参与判重、不写入 ASR prompt（ADR-0010 决策 5）。
    """

    wrong: str
    correct: str
    note: str = ""


class MixcutEstimateOut(CamelModel):
    max_cuts: int
    preview_seed: str
    segments: list[MixcutSegmentEstimateOut] = Field(default_factory=list)
    shortages: list[MixcutShortageOut] = Field(default_factory=list)
    #: 整条成片的时长下界（秒）：各段都抽到最短的那条时有多长。
    #: 同一素材的同一源区间不能在一单里出现两次，所以实际最短可能比这个数大。
    min_duration_sec: float | None = None
    #: 整条成片的时长上界（秒）：各段都抽到最长的那条时有多长，
    #: 并压到单条成片的时长上限 —— 凑不出的组合不会真的渲出来。
    max_duration_sec: float | None = None
    #: 这一单生效的成片时长上限（秒）= min(工单 override, 运维全局)。
    #: 工单里写了就用工单的，没写就继承运维全局。界面要显示它 ——
    #: 「继承全局」也得让用户看得见。
    cut_max_duration_sec: float | None = None
    #: 语音转写状态（C1b）：口播去重或自动字幕启用时返回；两者都关时为 None。
    voiceover: MixcutVoiceoverStatusOut | None = None
    #: 运维全局的成片时长上限（秒），**不随这一单的 override 变化**。
    #: 与上面的生效值分开：前端只有拿这个值才能当输入框上界，否则会形成
    #: 「先填 60 → 上界变 60 → 再也填不到 80」的单向棘轮。
    global_cut_max_duration_sec: float | None = None


class MixcutLimitsOut(CamelModel):
    """只读的运维范围限制：配方编辑器拿它当输入上界。

    只回传一个值：成片时长上限。前端按整数取整后当 `max` 用；缺失/旧后端
    404 时按「暂时拿不到全局上限」处理。
    """

    #: 运维全局的成片时长上限（秒）；float 对齐
    #: `MixcutEstimateOut.global_cut_max_duration_sec`
    cut_max_duration_sec: float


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
    #: 每侧（include / exclude 各自）手动补充/取消的原片上限，来自 OPS 运行时配置。
    #: 两边分别比较，不是合计；前端据此封顶，缺失时不封顶。
    max_manual: int | None = None


class MixcutOrderIn(CamelModel):
    title: str | None = Field(default=None, max_length=120)
    #: 工单必选产品；框架本身不存产品，可以跨产品复用
    product_id: str = Field(min_length=1, max_length=32)
    framework_id: str | None = None
    config: MixcutOrderConfig | None = None
    cut_count: int = Field(default=1, ge=1, le=50)
    preview_seed: str | None = Field(default=None, max_length=32)
    reviewer_id: str | None = None
    submit: bool = False
    #: 「同款再下单」的来源工单：归档产品只能靠它新建。只是请求字段，不落单
    reuse_order_id: str | None = Field(default=None, max_length=32)


class MixcutPickOut(CamelModel):
    segment_key: str
    category_id: str
    asset_id: str
    name: str
    #: 这一段在成片里占多长（秒）。默认是**整段原片**的时长；段里设了片段
    #: 时长后，这里是那一段的长度（不会超过原片总长）。
    #:
    #: 为什么不是「原片总长」：审片页与任务卡片都用它显示「这段有多长」，
    #: 报原片总长会让人以为成片里塞了整条素材。
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False
    #: 片段入点（秒）：从原片哪里开始取。None = 从头开始。
    start_sec: float | None = None
    #: 用户为这一段设的片段时长（秒）；None = 没设，取整段原片。
    clip_duration_sec: float | None = None
    #: 类别显示名（审片接口填充：审片人可能没有素材库页面权限，前端拿不到词表）
    category_name: str | None = None
    #: 整段倍速 / 音量 / 进入本段的转场（ADR-0005）。缺省值即一期行为：
    #: 1x、原声、无转场。pick 固化它们，重渲不受后来改配置影响。
    speed: float = 1.0
    volume: float = 1.0
    transition: Literal["none", "dissolve", "flash"] = "none"
    #: 素材缩略图（混剪域受保护接口）；无引用 / 无封面时为空。
    thumbnail_url: str | None = None


class MixcutRenderOut(CamelModel):
    id: str
    attempt: int
    #: 渲染阶段（ADR-0017）：review=审片成片；final=通过后烧录字幕的终片。
    kind: Literal["review", "final"] = "review"
    status: str
    progress: int
    video_url: str | None = None
    library_asset_id: str = ""
    duration_sec: float | None = None
    error: str = ""
    #: 结构化错误码（旧行可能为空串）；详情走 /renders/{id}/error。
    error_code: str = ""


class MixcutCutSubtitleCueOut(CamelModel):
    """一条识别文本 cue：时间点只读，只有文本可编辑。"""

    start_sec: float
    end_sec: float
    text: str


class MixcutCutSubtitleOut(CamelModel):
    """审片字幕文本：时间点 + 文本 + 版本/编辑人；`editable` 由后端判定。"""

    cut_id: str
    order_id: str
    mode: Literal["auto", "manual", "none"]
    editable: bool
    version: int
    edited_by: str = ""
    edited_at: UtcDateTime | None = None
    cues: list[MixcutCutSubtitleCueOut] = Field(default_factory=list)


class MixcutCutSubtitleUpdateIn(CamelModel):
    """保存审片字幕文本：只接受版本号与等长文本数组（时间点不可改）。"""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    texts: list[str] = Field(max_length=500)

    @field_validator("texts")
    @classmethod
    def _limit_each(cls, value: list[str]) -> list[str]:
        for item in value:
            if len(item) > 200:
                raise ValueError("单句字幕最多 200 字")
        return value


class MixcutRenderErrorOut(CamelModel):
    """一次渲染失败的可读错误详情（受权限约束）。"""

    render_id: str
    cut_id: str
    order_id: str
    attempt: int
    code: str = ""
    message: str = ""
    stage: str = "render"
    exit_code: int | None = None
    #: ffmpeg stderr 最后 4KB（已脱敏）；无日志/旧数据为 None。
    stderr_tail: str | None = None
    created_at: UtcDateTime | None = None


class MixcutCutOut(CamelModel):
    id: str
    index: int
    status: str
    picks: list[MixcutPickOut] = Field(default_factory=list)
    render: MixcutRenderOut | None = None
    #: 这条成片的缩略图（混剪域受保护接口）；没有成功成片时为空。
    thumbnail_url: str | None = None
    review_decision: str = ""
    review_reason: str = ""
    reviewed_at: UtcDateTime | None = None


class MixcutLibraryCutOut(CamelModel):
    """混剪成片库的一条已通过、已入库成片。"""

    cut_id: str
    order_id: str
    order_title: str
    cut_index: int
    #: 工单产品（也就是用的哪一类产品的素材）；旧工单产品不存在时为空串。
    product_id: str = ""
    product_name: str = ""
    #: 成片生成时间（归档 render 完成时间）；旧数据回落到工单完成 / cut 创建时间。
    generated_at: UtcDateTime | None = None
    duration_sec: float | None = None
    size_bytes: int = 0
    #: 成片封面（资产库入库时生成的缩略图签名地址）；旧成片可能没有。
    cover_url: str | None = None


class MixcutLibraryProductOut(CamelModel):
    """成片库可选的产品筛选项。"""

    id: str
    name: str


MixcutLibrarySort = Literal[
    "generatedAt_desc",
    "generatedAt_asc",
    "duration_desc",
    "duration_asc",
    "size_desc",
]


class MixcutLibraryPageOut(CamelModel):
    """成片库列表：分页 + 当前可见成片里出现过的产品（筛选项）。"""

    items: list[MixcutLibraryCutOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE
    products: list[MixcutLibraryProductOut] = Field(default_factory=list)


class MixcutSegmentCountOut(CamelModel):
    """工单详情里的段池规模：只给数量，不回传大池。"""

    segment_key: str
    library_asset_count: int


class MixcutOrderOut(CamelModel):
    id: str
    title: str
    owner_id: str
    #: 生成人显示名（审片接口填充；其它入口默认 None，前端兜底「其他用户」）
    owner_name: str | None = None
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


#: 任务中心的展示阶段：由 order + cuts + reviews 派生，不落库、不新增枚举。
MixcutOrderPhase = Literal[
    "draft",
    "queued",
    "rendering",
    "pending_review",
    "rejected",
    "cancelled",
    "completed",
    "failed",
]

#: summary 排序：只允许按创建时间正/倒序（默认倒序与旧列表一致）。
MixcutOrderSummarySort = Literal["createdAt_desc", "createdAt_asc"]


class MixcutOrderSummaryOut(CamelModel):
    """任务中心/审片队列的**轻量**工单摘要。

    刻意不复用 `MixcutOrderOut`：列表轮询只传状态与计数，不带
    `config/cuts/picks/renders/reviews`；「看成片」只给第一个已入库资产 id，
    详情再拉全量。
    """

    id: str
    title: str
    owner_id: str
    #: 缺失时由服务端回退「未知用户」
    owner_name: str | None = None
    reviewer_id: str
    #: 缺失时由服务端回退「未指派」
    reviewer_name: str | None = None
    status: str
    phase: MixcutOrderPhase
    cut_count: int
    approved_count: int = 0
    rejected_count: int = 0
    pending_count: int = 0
    queued_count: int = 0
    rendering_count: int = 0
    failed_count: int = 0
    first_approved_library_asset_id: str | None = None
    #: 卡片封面（最多 3 张）：来自成片 picks 的原片在混剪素材库里的缩略图接口地址；
    #: 没有 picks / 原片没有封面 / 引用已移出混剪时为空，由前端回落渐变占位。
    cover_urls: list[str] = Field(default_factory=list)
    error: str = ""
    latest_error_code: str | None = None
    created_at: UtcDateTime
    submitted_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None


class MixcutTaskCenterPageOut(CamelModel):
    """任务中心分页 + 各 phase 计数（计数忽略当前 phase 过滤）。"""

    items: list[MixcutOrderSummaryOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE
    phase_counts: dict[str, int] = Field(default_factory=dict)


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
