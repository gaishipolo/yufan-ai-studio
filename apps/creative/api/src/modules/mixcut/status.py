"""混剪状态机取值：数据库里是字符串，代码里只引用这一份常量。"""

from enum import StrEnum


class MixcutStatus(StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"
    RENDERING = "rendering"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    DISCARDED = "discarded"
    FAILED = "failed"
    SUCCEEDED = "succeeded"
    COMPLETED = "completed"


class MixcutRenderKind(StrEnum):
    """渲染阶段（ADR-0017）：review=审片成片；final=通过后烧录字幕的终片。"""

    REVIEW = "review"
    FINAL = "final"


ACTIVE_ORDER_STATUSES = (
    MixcutStatus.DRAFT,
    MixcutStatus.RENDERING,
    MixcutStatus.FAILED,
    MixcutStatus.PENDING_REVIEW,
)

ACTIVE_CUT_STATUSES = (
    MixcutStatus.QUEUED,
    MixcutStatus.RENDERING,
    MixcutStatus.PENDING_REVIEW,
)

TERMINAL_CUT_STATUSES = (
    MixcutStatus.APPROVED,
    MixcutStatus.DISCARDED,
)

AWAITING_REVIEW_STATUSES = (
    MixcutStatus.PENDING_REVIEW,
    MixcutStatus.APPROVED,
    MixcutStatus.DISCARDED,
)


class ClassifyTaskStatus(StrEnum):
    """一次 AI 分类任务的整体状态。

    与工单/片子的状态机无关：分类任务不产片子，只是「一批付费调用」的容器。
    取消后仍然保留记录（历史可重新打开），因此 `CANCELLED` 是终态而不是删除。
    """

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


#: 任务还在推进（可以取消；worker 逐条处理前要检查它）
CLASSIFY_TASK_ACTIVE_STATUSES = (ClassifyTaskStatus.QUEUED, ClassifyTaskStatus.RUNNING)


class ClassifySuggestionStatus(StrEnum):
    """单条建议的状态：一条素材一行，独立成败。

    `PENDING` / `RUNNING` 之外的四个都是终态；`SKIPPED` 有两种来源（取消后用
    「未开始」跳过、应用时用「已被人工处理」跳过），原因写在 `error` 里。
    """

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    APPLIED = "applied"
    SKIPPED = "skipped"


#: 已被某个任务占用、尚未有结论的建议：同一素材同一时间只能有一条。
CLASSIFY_SUGGESTION_ACTIVE_STATUSES = (
    ClassifySuggestionStatus.PENDING,
    ClassifySuggestionStatus.RUNNING,
)


class ClassifyApplyOutcome(StrEnum):
    """一次应用里单条建议的结果：要么真的写进素材，要么带原因跳过。"""

    APPLIED = "applied"
    SKIPPED = "skipped"
