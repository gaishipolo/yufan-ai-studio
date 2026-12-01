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
