"""任务单依赖：服务装配与权限依赖。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from api.deps import SessionDep, require
from core.context import CurrentUser
from modules.task_order.service import TaskOrderService


def get_task_order_service(session: SessionDep) -> TaskOrderService:
    return TaskOrderService(session)


TaskOrderServiceDep = Annotated[TaskOrderService, Depends(get_task_order_service)]
TaskOrderReadDep = Annotated[CurrentUser, Depends(require("task_order:read"))]
TaskOrderCreateDep = Annotated[CurrentUser, Depends(require("task_order:create"))]
TaskOrderManageDep = Annotated[CurrentUser, Depends(require("task_order:manage"))]

__all__ = [
    "TaskOrderCreateDep",
    "TaskOrderManageDep",
    "TaskOrderReadDep",
    "TaskOrderServiceDep",
    "get_task_order_service",
]
