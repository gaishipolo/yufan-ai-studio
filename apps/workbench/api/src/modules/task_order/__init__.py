"""任务单模块（工作台产品模块）：通用任务单 + 自由步骤，状态流转自动生成待办/通知。"""

from api.module import ModuleSpec
from modules.task_order.permissions import SPECS
from modules.task_order.router import router

module = ModuleSpec(
    name="task_order",
    router=router,
    tags=["任务单"],
    description="通用任务单：任务单 + 自由步骤（执行人/审核人）与状态流转，自动生成待办与通知",
    permissions=SPECS,
)

__all__ = ["module"]
