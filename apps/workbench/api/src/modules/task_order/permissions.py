"""任务单模块权限点。"""

from __future__ import annotations

from typing import Final

from core.permissions import PermissionSpec

PERM_READ: Final = "task_order:read"
PERM_CREATE: Final = "task_order:create"
PERM_MANAGE: Final = "task_order:manage"

SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(PERM_READ, "查看任务单", group="任务单", description="查看任务单列表与详情"),
    PermissionSpec(PERM_CREATE, "创建任务单", group="任务单", description="新建任务单及其步骤"),
    PermissionSpec(
        PERM_MANAGE,
        "管理任务单",
        group="任务单",
        description="修改任务单、调整步骤指派与取消；提交/审核由对应执行人、审核人自助完成",
    ),
)
