"""身份模块的权限点与内置角色模板。

权限码前缀必须是 `identity:`（`tests/test_architecture.py` 会强制），
其中 `identity:role:manage` 单独拆出来：**能改昵称不等于能给自己提权**，
角色与权限的改动必须是一个独立开关。

内置角色模板里出现的 `task:*` / `library:*` 是**字符串常量**，不是 import——
权限点的权威仍然在各自模块的 `ModuleSpec` 里，这里只是默认角色的初始值。
用通配而不是逐个列举，是为了让别的模块新增权限点后，内置角色自动覆盖到它。

2026-11-13：v1 素材库（`assets` 表 + `modules/asset`）下线，内置角色里的
`asset:read/create/update/delete/share` 一一换成 `library:*` 的同名动作。
`asset:reference:manage`（维护**他人**的参考素材）没有对应项——v2 里最接近的
`library:delete:any` 是跨人删除，授给「素材专员」属于越权，所以直接不补。
已经建好的角色行不会被这段模板改写（那需要显式迁移），本仓也没有那样的迁移：
开发阶段按需重建角色即可。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from core.pages import PAGE_PREFIX
from core.permissions import PermissionSpec, builtin_role_extras
from core.product_modules import module_available

#: 站内信读权限与「消息与待办」页面码属于工作台产品模块 inbox。创意服产品组合下
#: 权限目录里没有这两个码，不能写进内置角色：否则创意服启动同步会往旧库
#: role_permissions 多写一行（随后又被 prune_stale_permissions 当成未知码删掉），
#: 且保存角色时会被判成「无法识别的权限点」。所以按模块可用性决定是否进模板。
#: 页面码一并写进内置角色：接口码 inbox:read 受页面门控，缺 page:inbox 时
#: editor / viewer 的收件箱接口会全部 403。
_INBOX_PERMISSIONS: Final[tuple[str, ...]] = (
    ("inbox:read", "page:inbox") if module_available("inbox") else ()
)

# ---------- 权限码 ----------
PERM_READ: Final = "identity:read"
PERM_CREATE: Final = "identity:create"
PERM_UPDATE: Final = "identity:update"
PERM_DELETE: Final = "identity:delete"
PERM_ROLE_MANAGE: Final = "identity:role:manage"
# 三层授权：团队 / 小组 / 个人。这些点**刻意不进 BUILTIN_ROLES**——
# 内置角色模板会被 `sync_new_permissions` 在启动时自动补齐，写进去等于
# 给 editor / viewer 也发一张「管理组织」的票。
PERM_TEAM_MANAGE: Final = "identity:team:manage"
PERM_GROUP_READ: Final = "identity:group:read"
PERM_GROUP_CREATE: Final = "identity:group:create"
PERM_GROUP_UPDATE: Final = "identity:group:update"
PERM_GROUP_DELETE: Final = "identity:group:delete"
PERM_GROUP_MEMBER_MANAGE: Final = "identity:group:member:manage"
PERM_GROUP_PERMISSION_MANAGE: Final = "identity:group:permission:manage"
PERM_USER_PERMISSION_MANAGE: Final = "identity:user:permission:manage"

SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(PERM_READ, "查看用户与角色", group="组织管理", pages=("page:user-access",)),
    PermissionSpec(PERM_CREATE, "创建用户", group="组织管理", pages=("page:user-access",)),
    PermissionSpec(
        PERM_UPDATE,
        "编辑用户（含停用、重置密码）",
        group="组织管理",
        description=(
            "不含分配角色。改他人昵称/头像：目标不能是超管；"
            "重置密码、改他人邮箱、启停账号：目标权限不得高于自己（超管仍需超管）"
        ),
            pages=("page:user-access",),
    ),
    PermissionSpec(PERM_DELETE, "停用用户", group="组织管理", pages=("page:user-access",)),
    PermissionSpec(
        PERM_ROLE_MANAGE,
        "管理角色与权限点",
        group="组织管理",
        description="新建/删除角色、调整角色权限、给用户分配角色",
        pages=("page:user-access",),
    ),
    PermissionSpec(
        PERM_TEAM_MANAGE,
        "设置团队基础权限",
        group="组织管理",
        description="团队 = 所有启用账号；禁止把 identity:* 或 * 放进这一层",
        pages=("page:user-access",),
    ),
    PermissionSpec(
        PERM_GROUP_READ,
        "查看小组与成员",
        group="组织管理",
        pages=("page:user-access",),
    ),
    PermissionSpec(PERM_GROUP_CREATE, "新建小组", group="组织管理", pages=("page:user-access",)),
    PermissionSpec(
        PERM_GROUP_UPDATE,
        "编辑小组资料",
        group="组织管理",
        pages=("page:user-access",),
    ),
    PermissionSpec(PERM_GROUP_DELETE, "删除小组", group="组织管理", pages=("page:user-access",)),
    PermissionSpec(
        PERM_GROUP_MEMBER_MANAGE,
        "分配小组成员",
        group="组织管理",
        description="整组替换成员；一人可属多组",
        pages=("page:user-access",),
    ),
    PermissionSpec(
        PERM_GROUP_PERMISSION_MANAGE,
        "设置小组整体权限",
        group="组织管理",
        description="该组所有成员自动获得；个人权限只增不减",
        pages=("page:user-access",),
    ),
    PermissionSpec(
        PERM_USER_PERMISSION_MANAGE,
        "设置个人权限",
        group="组织管理",
        description="单独授予，与团队/小组/角色取并集；不能授出自己没有的权限",
        pages=("page:user-access",),
    ),
)

# ---------- 内置角色 ----------
# 首次启动时写入；之后**不会**覆盖已有角色的权限配置
# （管理员手工调过的权限不该被重启抹掉；新增权限点请在角色界面显式勾选）。
SUPERUSER_ROLE: Final = "admin"


@dataclass(frozen=True, slots=True)
class BuiltinRole:
    code: str
    name: str
    description: str
    is_superuser: bool = False
    sort_order: int = 0
    permissions: tuple[str, ...] = field(default_factory=tuple)


BUILTIN_ROLES: tuple[BuiltinRole, ...] = (
    BuiltinRole(
        code=SUPERUSER_ROLE,
        name="超级管理员",
        description="拥有全部权限（含未上线模块），不可删除",
        is_superuser=True,
        sort_order=0,
    ),
    BuiltinRole(
        code="editor",
        name="内容编辑",
        description="内容生产全量 + 查看他人任务；不能管理用户与角色",
        sort_order=10,
        permissions=(
            "catalog:read",
            "task:*",
            # 资产库 v2 的码（v1 的 `asset:*` 随 `assets` 表于 2026-11-13 下线）。
            # 一一对应：能看、能传、能改、能删、能发起共享。
            "library:read",
            "library:create",
            "library:update",
            "library:delete",
            "library:share",
            "image:*",
            # 模板库填表要读已发布模板并调 `compile`（两者都要 `template_pack:read`）。
            # 少了这一条，非超管进模板库会拿到 403——而超管自测发现不了。
            # 「封装」（create / publish）不在编辑角色里：那是素材专员的活。
            "template_pack:read",
            # 模板案例（一份可复用的模板配置快照）：编辑能**看**案例库。
            # 只给读不给写 —— 发布案例是把配置对外共享，那是素材专员的活；
            # 而「复用案例」会新建模板草稿，受 `template_pack:create` 管，编辑同样没有。
            "template_pack:case:read",
            # 「案例」是模板封装的展示素材：编辑要能挑一条放进案例池（写）。
            "library:case:read",
            "library:case:write",
            "storyboard:read",
            # 用量看板：只给自己看（`usage:read:all` 不给 —— 编辑看别人的
            # 用量是管理视角，应该由管理员显式授予，不该默认带上）。
            "usage:read",
            # 站内信：看自己的收件箱（个人数据，按本人过滤；不涉及查别人）。
            *_INBOX_PERMISSIONS,
            # 页面权限（`core.pages`）：能进哪几页。
            # 为什么内置角色必须带它们：接口权限只有在「至少一个声明它的页面
            # 被授予」时才有效，所以漏了页面码 = 这个角色的人虽然持有
            # `task:read`，任务中心的接口照样 403 —— 症状是「权限都对，就是不
            # 好使」，只能靠这里补齐。
            "page:studio",
            "page:image",
            "page:library",
            "page:storyboards",
            "page:task-center",
            "page:templates",
            "page:template-specs",
            "page:usage",
        ),
    ),
    BuiltinRole(
        code="viewer",
        name="只读成员",
        description="只读账号：能看自己的任务与全部目录，不能创建与修改",
        sort_order=20,
        permissions=(
            "catalog:read",
            "task:read",
            "library:read",
            "image:read",
            "template_pack:read",
            "storyboard:read",
            # 用量看板：看自己的用量。谁都能看自己的用量，所以这条码
            # 跟着团队基础权限走（`TEAM_BASE_PERMISSIONS` 从 viewer 派生）。
            "usage:read",
            # 站内信：看自己的收件箱。
            *_INBOX_PERMISSIONS,
            # 与 editor 同一组页面：只读人员进得去，只是页面里的写按钮不可用
            "page:studio",
            "page:image",
            "page:library",
            "page:storyboards",
            "page:task-center",
            "page:templates",
            "page:template-specs",
            "page:usage",
        ),
    ),
    BuiltinRole(
        code="asset_specialist",
        name="素材专员",
        description="维护本人参考素材、封装和发布公共对象；执行任务需另授内容编辑角色",
        sort_order=15,
        permissions=(
            "library:read",
            "library:create",
            "library:update",
            "library:delete",
            "library:share",
            "template_pack:read",
            "template_pack:create",
            "template_pack:publish",
            # 模板案例：素材专员是「封装」的主动方，发布案例与管理案例
            # （编辑 / 下架 / 删除）都归他。少了写码，封装页的「发布为案例」
            # 会报 403 —— 与上面 `template_pack:create` 同理。
            "template_pack:case:read",
            "template_pack:case:write",
            # 素材专员是「封装」的主动方：展示案例要能写、能看案例池。
            # 不加这两个码的话，封装页的「设为案例」对他只会报 403。
            "library:case:read",
            "library:case:write",
            # 页面：资产库 + 模板库 + 封装页。勾了接口码却不给页面，
            # 那些接口会被门控关掉（见 editor 那段注释）。
            "page:library",
            "page:templates",
            "page:template-specs",
        ),
    ),
)

# ---------- 三层权限授予（团队 / 小组 / 个人） ----------
# `permission_grants.scope` 的取值。团队是「所有启用账号」，没有成员表，
# 所以它的 scope_id 是一个固定常量，而不是某个实体 id。
SCOPE_TEAM: Final = "team"
SCOPE_GROUP: Final = "group"
SCOPE_USER: Final = "user"
TEAM_SCOPE_ID: Final = "__all__"
SCOPES: Final = (SCOPE_TEAM, SCOPE_GROUP, SCOPE_USER)

# ---------- 授予的两种效果（`permission_grants.effect`） ----------
# `deny` 是**例外**：只对这个人关掉这一项。它只允许出现在 `SCOPE_USER` ——
# 这是刻意的：只有最具体的一层能否决，加新层（部门 / 外协）时才不用重新
# 回答「谁压谁」。规则一句话，不随层数增长。
EFFECT_ALLOW: Final = "allow"
EFFECT_DENY: Final = "deny"
EFFECTS: Final = (EFFECT_ALLOW, EFFECT_DENY)

# 团队基础权限的初始模板。**直接取 viewer 的默认权限**，不另抄一份：
# 两边各写一遍，迟早会出现「只读成员能看的东西，团队基础权限却没给」。
# 只在首次启动时播种（见 `IdentityService.ensure_team_permissions`），
# 之后管理员在界面上改过的配置不会被重启覆盖。
#
# **页面码除外**：团队层 = 所有启用账号，而且这一层没有 deny ——
# 把 `page:*` 放进去，等于「这一页对所有人在任何情况下都关不掉」，
# 直接废掉页面权限这个功能。页面由角色 / 小组 / 个人授予（见 TEAM_FORBIDDEN_PREFIXES）。
TEAM_BASE_PERMISSIONS: Final[tuple[str, ...]] = tuple(
    code
    for code in next(role for role in BUILTIN_ROLES if role.code == "viewer").permissions
    if not code.startswith(PAGE_PREFIX)
)


def team_base_permissions() -> tuple[str, ...]:
    """团队层初始权限：静态模板 + 已加载产品模块给 viewer 追加的默认权限（页面码除外）。

    必须运行时取：产品模块在自己的 `__init__` 里注册扩展，而本文件可能在它们之前被 import。
    """
    extras = builtin_role_extras().get("viewer", ())
    return tuple(
        dict.fromkeys(
            (*TEAM_BASE_PERMISSIONS, *(c for c in extras if not c.startswith(PAGE_PREFIX)))
        )
    )

# 团队层是「所有人」：放进管理类权限等于给全站发管理权，放进 `*` 等于
# 把所有人都变成超管。写接口要挡，常量单独列出来是为了让守卫与文档同源。
TEAM_FORBIDDEN_CODES: Final = ("*", "identity:*")
# `page:` 与 `identity:` 同一类：团队层没有 deny，放进去就再也拿不掉。
# 页面必须挂在「可以按人调整」的层上（角色 / 小组 / 个人），否则
# 「关掉某个人的某一页」这个诉求永远实现不了。
TEAM_FORBIDDEN_PREFIXES: Final = ("identity:", PAGE_PREFIX)

# 团队层的**地板**：这是「登录之后还看得见东西」的最低要求。
#
# 为什么需要它：`_guard_layer_not_above` 在团队层上是结构性的空转 ——
# 每个人的有效权限本来就把团队层并进去了（`resolve_identity`），所以
# 「当前授权 ⊆ 操作者」恒真。于是一个只有 `identity:team:manage` 的委派管理员
# 就能把基础权限整组清空，全站非超管立刻连 `task:read` 都没有；而且这个动作
# 既没有二次确认，也不进审计（在补审计之前）。
#
# 结论：**动地板是超管动作**。上层的增删仍然可以委派。
TEAM_FLOOR_CODES: Final = ("catalog:read", "task:read", "library:read")

# 口令策略（长度 / 纯数字 / 重复字符）不在本文件：它不属于「权限点声明」，
# 而且 CLI 与 API 要共用同一份规则，统一放在 `policy.py`。

__all__ = [
    "BUILTIN_ROLES",
    "BuiltinRole",
    "PERM_CREATE",
    "PERM_DELETE",
    "PERM_GROUP_CREATE",
    "PERM_GROUP_DELETE",
    "PERM_GROUP_MEMBER_MANAGE",
    "PERM_GROUP_PERMISSION_MANAGE",
    "PERM_GROUP_READ",
    "PERM_GROUP_UPDATE",
    "PERM_READ",
    "PERM_ROLE_MANAGE",
    "PERM_TEAM_MANAGE",
    "PERM_UPDATE",
    "PERM_USER_PERMISSION_MANAGE",
    "EFFECTS",
    "EFFECT_ALLOW",
    "EFFECT_DENY",
    "SCOPES",
    "SCOPE_GROUP",
    "SCOPE_TEAM",
    "SCOPE_USER",
    "SPECS",
    "SUPERUSER_ROLE",
    "TEAM_BASE_PERMISSIONS",
    "TEAM_FLOOR_CODES",
    "TEAM_FORBIDDEN_CODES",
    "TEAM_FORBIDDEN_PREFIXES",
    "TEAM_SCOPE_ID",
]
