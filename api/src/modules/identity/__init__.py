"""身份模块：用户、角色、权限绑定，以及登录。

本文件是模块对外的唯一契约：路由 + 权限点 + 启动钩子 + **主体解析器注册**。

`register_principal_resolver` 这一行是模块 import 期的副作用，和 `task` 模块注册
生成流水线是同一个套路：模块自己把能力接进框架，核心不认识这个模块。
删掉它不会报错，但权限会退回「信任令牌里的快照」——停用账号的令牌会继续有效。
`tests/test_identity_api.py::test_deactivation_takes_effect_immediately` 专门守这条。
"""

from api.authn import register_principal_resolver
from api.module import ModuleSpec
from core.config import settings
from core.pages import PageSpec
from core.ports.accounts import register_account_status_checker
from core.ports.org_directory import register_org_directory
from core.ports.permission_directory import register_permission_directory
from core.ports.reviewer_directory import register_reviewer_directory
from core.ports.user_directory import register_user_directory
from core.ports.user_feishu import register_user_feishu_directory
from core.ports.user_workbench import register_user_workbench
from modules.identity.account_status import IdentityAccountStatus
from modules.identity.cli import register as register_cli
from modules.identity.feishu_directory import IdentityUserFeishuDirectory
from modules.identity.health import check as health_check
from modules.identity.org_directory import IdentityOrgDirectory
from modules.identity.permission_directory import IdentityPermissionDirectory
from modules.identity.permissions import SPECS
from modules.identity.principal import IdentityPrincipalResolver
from modules.identity.remote_principal import RemoteIdentityPrincipalResolver
from modules.identity.reviewer_directory import SqlReviewerDirectory
from modules.identity.router import router
from modules.identity.seed import seed as seed_demo
from modules.identity.user_directory import IdentityUserDirectory
from modules.identity.workbench_config import USER_WORKBENCH

# 必须在模块被 import 时注册（发现流程 import 本包即生效）。
# 配了 IDENTITY_REMOTE_BASE_URL（创意服接云端账号）→ 远程解析器：不本地验签，
# 每请求用原始令牌调云端 /identity/me；否则用本地库解析（现状）。
register_principal_resolver(
    RemoteIdentityPrincipalResolver()
    if settings.identity_remote_base_url.strip()
    else IdentityPrincipalResolver()
)
# 无请求上下文的调用方（后台任务 / CLI）靠这条判断账号是否还能干活
register_account_status_checker(IdentityAccountStatus())
# 资产库的「小组素材库」要按组成员关系过滤，但它不能 import 本模块
register_org_directory(IdentityOrgDirectory())
# 后台任务（导出 worker）在构建前复核权限：撤销授权后不再产出文件
register_permission_directory(IdentityPermissionDirectory())
# 跨模块按权限列用户（混剪下单选审片人），核心不认识本模块
register_reviewer_directory(SqlReviewerDirectory())
# 拆解模块封装模板时要读当前用户在个人资料里配的 AI 工作台账号/密码
register_user_workbench(USER_WORKBENCH)
# 站内信飞书加急：inbox 只认端口，按 user_id 查绑定的飞书 open_id 由本模块回答
register_user_feishu_directory(IdentityUserFeishuDirectory())
# 站内信发布选人：按姓名/账号搜索启用用户、角色筛选与收件人有效性校验
register_user_directory(IdentityUserDirectory())


async def _bootstrap() -> None:
    """启动时确保内置角色存在，并把新增权限点并进去（幂等）。

    走 `bootstrap` 而不是 `startup`：这是装配动作，不改写任何「正在进行的业务
    状态」，因此**每个实例都该跑**。塞进 `startup` 的话，`WORKER_ENABLED=false`
    的 API 实例永远不会初始化角色、也永远补不到新权限点——那种坏是静默的。
    """
    from modules.identity.service import bootstrap

    await bootstrap()


module = ModuleSpec(
    name="identity",
    router=router,
    tags=["身份"],
    description="用户与角色：登录、账号管理、权限点目录",
    permissions=SPECS,
    # 「用户与权限」是一整页的管理能力：关掉这一页 = 这组接口全部失效。
    # 注意 `/identity/me`、`/me/sessions` 不挂权限点，不受这一页影响 ——
    # 「谁能进后台」和「我能不能看自己」是两件事。
    pages=(
        PageSpec(
            code="page:user-access",
            name="用户与权限",
            route="/system/user-access",
        ),
    ),
    bootstrap=_bootstrap,
    doctor=health_check,
    seed=seed_demo,
    # 运维命令（create-admin / prune-logins / prune-sessions / sync-roles）
    # 由模块自己挂到 `app` 上：它们全都依赖 IdentityService 与口令策略，写在
    # `src/cli.py` 里等于框架反向 import 业务模块。
    cli=register_cli,
    # 必须最先种：其它模块的演示行都指向 `SeedContext.demo_user_id` 这个账号。
    # 这条注释就是 `seed_order` 与 `order` 分家的原因——`order` 管路由注册顺序，
    # 动它会改契约；演示数据的先后是另一件事，不该被调接口顺序的人顺手弄坏。
    seed_order=10,
)
