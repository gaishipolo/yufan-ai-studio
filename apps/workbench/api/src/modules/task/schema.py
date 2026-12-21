"""任务模块的出入参定义。

与前端 `src/entities/task/model/types.ts` 一一对应（camelCase 由基类自动转换）。

字段的 `description` 不是装饰：`app export-openapi` 会把它写进 `docs/API.md`
的字段表，前端就是靠它理解 `downloadable` / `onlyAuthorized` 这类名字。
**新增字段时请一并写 description**，否则文档里那一列是空的。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from core.idempotency import IDEMPOTENCY_KEY_MAX, IDEMPOTENCY_KEY_PATTERN
from core.response import Page
from core.schema import CamelModel, UtcDateTime
from core.template_spec.models import PROMPT_LIMITS_BY_CAPABILITY
from modules.task.enums import (
    AspectRatio,
    TaskScope,
    TaskSort,
    TaskStatus,
    TaskStatusFilter,
)


class TaskVariantOut(CamelModel):
    """一条派生任务（目前只有「去字幕版」）。"""

    id: str = Field(description="派生任务 ID")
    status: TaskStatus = Field(description="状态：queued / running / completed / failed")
    progress: int = Field(default=0, description="生成进度 0-100")
    output_url: str | None = Field(default=None, description="去字幕成片地址；未完成时为 null")
    error_message: str | None = Field(default=None, description="失败原因，成功时为 null")


class TaskCostOut(CamelModel):
    """一次生成的花费。

    `amountFen` 是**整数分**，为空表示「不知道花了多少」——不是 0。
    供应商明确上报 0 元时照抄 `settled + 0`，前端显示 `¥0.00`；无论免费供应商
    还是付费供应商，0 元都只有这一种展示，不改写成 `free`。`free` 只留给
    「免费队列且没有净额（无记录或金额为空）」：免费队列真留下 0 或正数净额时
    同样照抄端口（0 元 / 异常扣费都要看得见）。付费队列扣过又全额退回时净额为 0，
    但 `refundedFen` 保留退款记录，也不显示成免费。
    """

    amount_fen: int | None = Field(
        default=None, description="净花费（整数分）；null = 未知，不是 0"
    )
    state: Literal["settled", "estimate", "unknown", "free"] = Field(
        default="unknown",
        description=(
            "settled 已结算 / estimate 仅预估 / unknown 无数据 / free 免费队列（未花钱）"
        ),
    )
    kind: Literal["money", "credits"] | None = Field(
        default=None, description="计费单位：money 现金 / credits 积分；未知为 null"
    )
    converted: bool = Field(
        default=False, description="金额是否由积分按比例换算得出（换算过就有误差）"
    )
    refunded_fen: int = Field(default=0, description="已退回的积分/金额（整数分），无退款为 0")
    occurred_at: UtcDateTime | None = Field(
        default=None, description="花费发生的时刻（UTC）；未知为 null"
    )


class TaskOut(CamelModel):
    """任务出参：字段名与前端 `VideoTask` 完全一致。"""

    id: str = Field(description="任务 ID")
    title: str = Field(description="标题")
    status: TaskStatus = Field(
        description=(
            "状态：queued 排队 / running 生成中 / completed 完成 / failed 失败 / cancelled 已取消"
        )
    )
    model: str = Field(description="模型展示名，如 `Seedance 2.5`")
    # 目录 id：与 `GET /models` 的 `id` 可直接对齐（聚合、筛选、回到创建页都用它）
    model_id: str | None = Field(
        default=None, description="模型目录 id，与 `GET /api/v1/models` 的 `id` 对齐"
    )
    duration_sec: int = Field(description="视频时长（秒）")
    aspect_ratio: AspectRatio = Field(description="画幅比例")
    progress: int = Field(default=0, description="生成进度 0-100")
    cover_url: str = Field(default="", description="封面图 URL，未生成完时为空串")
    prompt: str = Field(default="", description="画面描述")
    style_preset: str | None = Field(default=None, description="风格预设标识，未设置时为 null")
    reference_library_ids: list[str] = Field(
        default_factory=list,
        description=(
            "参考图资产 id（资产库 v2），**按顺序生效**；图生视频用。"
            "只接受 `image` 类型、当前账号可读、未在回收站或草稿里的资产"
        ),
    )
    text_library_ids: list[str] = Field(
        default_factory=list, description="绑定的文本资产 id（顺序即 `{{Text N}}` 编号）"
    )
    text_bindings: list[dict[str, Any]] = Field(
        default_factory=list, description="绑定的文案与版本快照（不含正文）"
    )
    material_tags: list[str] = Field(
        default_factory=list,
        description=(
            "本次生成所用素材（参考图 / 原片）上的标签名（短名），去重后按出现顺序。"
            "只包含**当前账号还能读到、且素材仍在库里（active）**的那些素材上的标签；"
            "没有标签时为空数组"
        ),
    )
    author_id: str = Field(description="作者用户 ID")
    author_name: str = Field(default="", description="作者昵称快照（改名不回填历史）")
    favorited: bool = Field(default=False, description="当前账号是否已收藏")
    can_cancel: bool = Field(
        default=False,
        description=(
            "任务当前是否可取消（不含权限判断）：未提交的排队任务可直接取消；"
            "已提交的只有供应商仍在排队且驱动声明支持取消时才为 true"
        ),
    )
    downloadable: bool = Field(default=False, description="是否允许下载：已成功且有产物")
    error_message: str | None = Field(default=None, description="失败原因，成功时为 null")
    created_at: UtcDateTime = Field(description="创建时间（UTC）")
    updated_at: UtcDateTime = Field(description="更新时间（UTC）")
    started_at: UtcDateTime | None = Field(default=None, description="开始生成时间，未开始为 null")
    subtitle_erase: TaskVariantOut | None = Field(
        default=None,
        description="去字幕版；没有派生过时为 null。前端据此显示进度与「原片/去字幕」切换",
    )
    external_id: str | None = Field(
        default=None,
        description=(
            "上游任务标识，形如 `<归档工作区>:<上游 task_id>`。**给排队查询用**："
            "LibTV 的队列位次只能按上游 task_id 查，前端拿它拆出 task_id 去"
            "`POST /model-driver/libtv/progress`，不必由后端再存一份排队快照"
        ),
    )
    cost: TaskCostOut = Field(
        default_factory=TaskCostOut,
        description="本次生成的花费；没有计费数据时 `state` 为 unknown，不要当 0 显示",
    )


class TaskStats(CamelModel):
    """各状态任务数：不受状态筛选影响，但受搜索/范围影响；传标签时只统计匹配任务。"""

    all: int = Field(default=0, description="总数")
    queued: int = Field(default=0, description="排队中")
    running: int = Field(default=0, description="生成中")
    completed: int = Field(default=0, description="已完成")
    failed: int = Field(default=0, description="失败")
    cancelled: int = Field(default=0, description="已取消")


class TaskListOut(Page[TaskOut]):
    stats: TaskStats = Field(default_factory=TaskStats, description="侧边栏角标用的分组计数")
    # 当前账号是否有 `task:read:all`：前端据此收起「全部/团队」范围选项。
    # 没有它时后端会把 all/team 静默降级为「只看自己」，
    # 不透出这个标志，用户会以为「全部任务」里就是全站数据。
    can_read_all: bool = Field(
        default=False, description="当前账号能否查看他人任务；false 时前端应收起「全部」选项"
    )


class TaskListQuery(CamelModel):
    """列表筛选条件（service 入参，router 负责从 query string 组装）。"""

    status: TaskStatusFilter = Field(default=TaskStatusFilter.ALL, description="状态筛选")
    keyword: str = Field(default="", description="标题 / 模型 / ID / 归属人 模糊搜索")
    sort: TaskSort = Field(default=TaskSort.CREATED_DESC, description="排序方式")
    scope: TaskScope = Field(
        default=TaskScope.MINE, description="数据范围：mine 我 / team 团队 / all 全站"
    )
    only_authorized: bool = Field(default=False, description="仅显示可下载（已成功）的任务")
    tag_id: str | None = Field(
        default=None,
        max_length=32,
        description=(
            "只筛引用素材带该标签的视频任务；生图不参与，source=image 时返回空。"
            "不传 = 不过滤"
        ),
    )


class CreateTaskIn(CamelModel):
    """创建任务入参。

    `model` / `durationSec` 不设默认值：合法取值来自模型目录（`GET /models`），
    由 service 按供应商声明的 `paramSchema` 校验，写死默认值会在换模型时变成错值。
    两者都可以不传：不传模型取该能力的默认模型，不传时长取模型 schema 的默认档位。
    """

    # 与 `core/template_spec/models.py::PROMPT_LIMITS_BY_CAPABILITY["video"]`
    # 必须一致（漂移由 `test_execution_prompt_limit_matches_task_schema` 遍历
    # 所有执行端点钉住）。7000：模板封装的提示词常带多段描述 + 槽位引用，
    # 2000 太紧；百炼驱动本身放到 20000，这里留足余量又不至于让无人值守的
    # 批量任务无限吃 token。
    prompt: str = Field(
        min_length=1,
        max_length=PROMPT_LIMITS_BY_CAPABILITY["video"],
        description="画面描述",
    )
    @field_validator("prompt")
    @classmethod
    def _prompt_not_blank(cls, value: str) -> str:
        # `min_length=1` 数的是原始长度：`"   "` 能过校验，落库时 strip 成空串，
        # 供应商收到空提示词——运气好 400，运气差按空提示词计费一单。
        value = value.strip()
        if not value:
            raise ValueError("画面描述不能全是空白")
        return value

    title: str | None = Field(default=None, max_length=200, description="不传则截取 prompt")
    idempotency_key: str | None = Field(
        default=None,
        min_length=8,
        max_length=IDEMPOTENCY_KEY_MAX,
        pattern=IDEMPOTENCY_KEY_PATTERN,
        description=(
            "客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。"
            "同键同内容重试返回原任务、不重复提交供应商；同键不同内容 409。"
            "不同键可以并发提交，不受“等上一条完成”限制"
        ),
    )
    model: str | None = Field(
        default=None, max_length=64, description="模型 id 或名称，缺省取默认模型"
    )
    duration_sec: int | None = Field(
        default=None, ge=1, le=600, description="视频时长（秒），缺省取模型的默认档位"
    )
    aspect_ratio: AspectRatio = Field(
        default=AspectRatio.PORTRAIT, description="画幅比例，缺省 9:16 竖屏"
    )
    reference_library_ids: list[str] = Field(
        default_factory=list,
        max_length=20,
        description=(
            "参考素材的资产库 v2 资产 id，最多 20 个，**顺序即提交顺序**。"
            "受理时校验：必须存在、当前账号能读、不在回收站 / 草稿里，且是"
            " `image` / `video` / `audio` 之一（能否收图、收几张由模型的"
            " `maxReferences` 决定）。传 id 而不是 URL：取件链接是私签的，供应商取不到"
        ),
    )
    frame_reference_ids: list[str] = Field(
        default_factory=list,
        max_length=3,
        description=(
            "模板帧替换选中的候选帧 id（`template_frame_candidates.id`），按帧槽顺序"
            "最多 3 个。受理时校验：候选属于当前账号与请求的模板版本、生成成功、"
            "批次未过期未丢弃；候选字节会复制到任务自有快照，批次过期/清理不影响"
            "已受理任务。不传时行为与旧请求完全一致"
        ),
    )
    text_library_ids: list[str] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "要拼进提示词的文本资产 id，按顺序对应 `{{Text 1}}` / `{{Text 2}}`…；"
            "提交时按当时版本冻结正文，之后编辑资产不影响本次生成与重试。"
            "只接受当前账号可读、在库的 text 类型资产，最多 8 份"
        ),
    )
    style_preset: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "风格预设标识，留空为不套风格。**只在模型声明了 `stylePreset` 参数时可用**，"
            "取值须在它的 options 内；未声明的模型传非空值直接 400"
        ),
    )
    billing_mode: str | None = Field(
        default=None,
        max_length=16,
        description=(
            "计费模式：`free` 免费队列 / `credits` 积分加速。"
            "**只在模型声明了 `billingMode` 参数时可用**（当前只有 LibTV 两条队列），"
            "取值须在它的 options 内；未声明的模型传非空值直接 400"
        ),
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "模型声明的**其余**参数，键与 `GET /models` 返回的 `paramSchema` 一致"
            "（如 `quality` / `seed`）。未声明的键会被 400 拒绝 —— 打错字被静默忽略的话，"
            "用户改的那个值从来没生效过，页面看起来却一切正常。"
            "顶层那几个键（`durationSec` / `aspectRatio` / `stylePreset` / `billingMode`）"
            "走各自的字段，不进这里"
        ),
    )
    template_key: str | None = Field(
        default=None,
        max_length=80,
        description=(
            "模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。"
            "直接建任务不传。只做计数，不改变生成内容。"
        ),
    )
    template_version: int | None = Field(
        default=None, ge=1, description="本次使用的模板发布版本号（仅统计）"
    )
    template_name: str | None = Field(
        default=None, max_length=160, description="提交时的模板名快照（仅展示）"
    )


class UpdateTaskIn(CamelModel):
    """局部更新（目前只开放展示属性，生成参数不可改，需重试）。"""

    title: str | None = Field(default=None, max_length=200, description="新标题")
    favorited: bool | None = Field(default=None, description="收藏状态")


class DeleteTasksIn(CamelModel):
    ids: list[str] = Field(min_length=1, max_length=200, description="要删除的任务 ID 列表")


class DeleteTasksOut(CamelModel):
    deleted: int = Field(description="实际删除的条数")
    skipped: list[str] = Field(
        default_factory=list,
        description="被跳过的任务 ID：不存在，或属于他人且没有 `task:read:all`",
    )


class TaskRetryOut(CamelModel):
    """重试的结果：只描述「这一次动作」。

    刻意**不**返回整份 `TaskOut`（R6-05）：`task:retry:any` 与 `task:read:all`
    是两个独立开关，客服只需要「帮别人重跑一次」，不该顺带获得
    「按 id 读任意失败任务的 prompt 与作者」这条读通道。
    重试是一个动作，不是一次查询——前端拿到结果后刷新列表即可。
    """

    id: str = Field(description="任务 ID")
    status: TaskStatus = Field(description="重试后的状态，正常为 queued")
    updated_at: UtcDateTime = Field(description="状态变更时间（UTC），即重新排队的时间")
