"""柚柚兔数据：只读接入柚柚兔投放报表与任务进度（经本机 yyt-cli）。"""

from api.module import ModuleSpec
from core.pages import PageSpec
from core.permissions import PermissionSpec, register_role_permissions
from modules.yyt.router import router

# 全部登录用户可看：内置编辑/只读角色默认获得只读权限与两个页面码（超管 * 自动可见）。
register_role_permissions(
    "editor",
    "yyt:read",
    "page:yyt-reports",
    "page:yyt-tasks",
)
register_role_permissions(
    "viewer",
    "yyt:read",
    "page:yyt-reports",
    "page:yyt-tasks",
)

module = ModuleSpec(
    name="yyt",
    router=router,
    tags=["柚柚兔数据"],
    description="柚柚兔只读数据：投放报表与任务进度（经 yyt-cli）",
    order=47,
    permissions=(
        PermissionSpec(
            "yyt:read",
            "查看柚柚兔投放报表与任务进度",
            group="柚柚兔数据",
            pages=("page:yyt-reports", "page:yyt-tasks"),
        ),
    ),
    pages=(
        PageSpec(
            code="page:yyt-reports",
            name="投放报表",
            route="/yyt/reports",
            description="柚柚兔投放报表只读视图（平台/账户筛选 + 大盘与趋势）",
        ),
        PageSpec(
            code="page:yyt-tasks",
            name="任务与审核",
            route="/yyt/tasks",
            description="柚柚兔任务与审核进度只读视图",
        ),
    ),
)
