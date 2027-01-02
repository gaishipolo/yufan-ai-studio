"""跨模块注入口（port）目录。

## 为什么需要这个文件

架构测试只规定了「业务模块不许互相 import」，但没规定**那该怎么做**。
结果是每遇到一次跨模块查询就现场开一个文件：上一次是 `api/authn.py`（拿当前用户），
这一次是「查账号是否停用」（先写成 `api/accounts.py`，后因 `generation` 也要用而下移到
`core/ports/accounts.py`）。文件开出来了，但没人知道：

- 一共有几个注入口？
- 谁该实现它？实现没接上是什么行为？
- 新写一个注入口要满足什么形状？

本文件把这三件事变成**可被机器检查的清单**：`tests/test_architecture.py` 会扫描
`src/api/*.py`、`src/core/*.py` 与 `src/core/ports/*.py`，与 `PORT_CATALOG` 对比，
漏登记就直接红。清单之外的注入口 = 不允许存在。

## 注入口的形状（新增时照抄）

内部实现一律走 `core.ports.host.Port`，不要再手写模块级字典：

```python
_sink: Port[AuditSink] = Port("audit-sink", multi=False)   # 内部：宿主负责重名/复位

def set_audit_sink(sink: AuditSink) -> AuditSink:         # 1. 注册：模块对外仍暴露
    return _sink.provide(sink, replace=True)              #    （PORT_CATALOG 要用）

def reset_audit_sink() -> None:                           # 2. 复位：仅测试用
    _sink.reset()

def has_audit_sink() -> bool:                             # 3. 是否已接上：CLI / 启动日志
    return _sink.has()

async def record(...) -> None:                            # 4. 消费函数：**未注册时必须
    ...                                                   #    返回中性值**，不许抛
```

`Port(multi=False)` 是「权威来源只能有一个」，重复注册直接报错；
`Port(multi=True)` 是「多模块各贡献一份」，此时 `provide()` 必须带 `key`
（`export-sources` 就是这么装的）。两种形态的差别只在基数，库逻辑只有一份。

第 4 条是硬要求：注入口的意义是「可选依赖」。未注册就抛异常，等于把可选依赖
变成必选依赖 —— 删掉 identity 模块整个系统就起不来，那还不如直接 import。

**`set_*` vs `register_*` 是两种语义，别混用**：`set_*`（配 `replace=True`）是
「后写覆盖」，本来就有权威来源会变（`core.audit`）；`register_*`
是「不许两个实现抢同一个位置」（`api.authn`、`core.ports.accounts`）。改造前这
两种语义在五个文件里各写各的，谁也没发现它们不一致。

**唯一例外：判定结果会放行不可逆操作的注入口**（`core.ports.library_references` 的
引用检查）。那里「中性值 = 没人引用 = 可以删」，一次漏注册就是永久丢数据，所以必须
fail-closed：来源不齐抛 `Unavailable`(503)，宁可暂时删不掉。新增这类注入口时
要在 `PORT_CATALOG` 的 `when_unregistered` 里写明这是刻意的，别照抄「返回中性值」。

## 什么该做成注入口

- 消费方属于低层（`generation/`、`workers/`、CLI），而答案在业务模块手里；
- 同一份能力将来可能有第二个来源（本地账号 / SSO / 企业微信）；
- 没有请求上下文的场景（后台任务、子进程）也要能问。

**不该**做成注入口的：纯数据查询（那就把数据下移到 `db/` 模型或 DAO），
以及只有一个调用点、且永远只可能有一个实现的东西 —— 直接传参更诚实。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from api.authn import has_principal_resolver
from core.audit import has_audit_sink
from core.ports.accounts import has_account_status_checker
from core.ports.billing import has_billing
from core.ports.export_sources import export_sources
from core.ports.frame_candidates import has_frame_reference_resolver
from core.ports.frame_image_generation import has_frame_image_generation
from core.ports.generation_feed import has_generation_feed
from core.ports.group_cleanup import has_group_cleanup
from core.ports.library_asset_observer import has_library_asset_observer
from core.ports.library_ingest import has_library_ingest
from core.ports.library_lookup import has_library_lookup
from core.ports.library_references import library_references_ready
from core.ports.model_generation import has_model_generation
from core.ports.notifications import has_notification_sender
from core.ports.org_directory import has_org_directory
from core.ports.permission_directory import has_permission_directory
from core.ports.reviewer_directory import has_reviewer_directory
from core.ports.submission_ledger import has_submission_ledger
from core.ports.task_external_ids import has_task_external_id_lookup
from core.ports.teardown_reports import has_teardown_reports_source
from core.ports.template_catalog import has_template_catalog
from core.ports.template_directory import has_template_directory
from core.ports.template_usage import has_template_usage
from core.ports.todos import has_todo_writer
from core.ports.usage_metrics import has_usage_metrics
from core.ports.user_directory import has_user_directory
from core.ports.user_feishu import has_user_feishu_directory
from core.ports.user_workbench import has_user_workbench
from core.ports.yyt_materials import has_yyt_materials_source
from core.ports.yyt_metrics import has_yyt_metrics_source

__all__ = ["PORT_CATALOG", "PortSpec", "port_status"]


@dataclass(frozen=True, slots=True)
class PortSpec:
    """一个注入口的元信息。"""

    name: str
    """短横线命名，出现在 `app modules` 与启动日志里。"""

    module: str
    """定义它的模块，例如 `api.authn`。"""

    protocol: str
    """协议类名，必须在该模块里存在；留空表示用 `Callable` 类型别名（无具名协议类）。"""

    implementer: str
    """**谁应该**实现它（约定，不是强制）。出现第二个实现时要先改这里再改代码。"""

    when_unregistered: str
    """没接上实现时的行为。必须是无害的中性行为，不能是报错。"""

    is_registered: Callable[[], bool]


PORT_CATALOG: tuple[PortSpec, ...] = (
    PortSpec(
        name="principal-resolver",
        module="api.authn",
        protocol="PrincipalResolver",
        implementer="任意身份来源：modules/identity 的本地账号、SSO、API Key",
        when_unregistered="原样返回令牌里的主体，与未接入真实账号时行为一致",
        is_registered=has_principal_resolver,
    ),
    PortSpec(
        name="account-status",
        module="core.ports.accounts",
        protocol="AccountStatusChecker",
        implementer="拥有账号体系的模块（当前是 modules/identity）",
        when_unregistered="返回 None，调用方按「放行」处理（只关掉离职后继续花钱，"
        "不给历史档案补会误伤的闸门）",
        is_registered=has_account_status_checker,
    ),
    PortSpec(
        name="audit-sink",
        module="core.audit",
        protocol="",  # AuditSink 是 Callable 别名，不是 Protocol 子类
        implementer="db/audit_sink.py（app.load_extension_points 在 import 期注册）",
        when_unregistered="record() 静默跳过：留痕是可选依赖，不能拖垮业务；"
        "但生产环境启动自检会直接报错",
        is_registered=has_audit_sink,
    ),
    PortSpec(
        name="library-asset-observer",
        module="core.ports.library_asset_observer",
        protocol="LibraryAssetObserver",
        implementer="modules/mixcut（维护 mixcut_asset_projections）",
        when_unregistered="素材状态变化不通知投影方，投影由周期巡检补；"
        "派生数据不应阻塞素材删除",
        is_registered=has_library_asset_observer,
    ),
    PortSpec(
        name="generation-feed",
        module="core.ports.generation_feed",
        protocol="",  # 类型是 Callable 别名，没有具名协议类
        implementer="modules/image 的 `feed_provider.read_generation_feed`（读 "
        "`image_jobs` 表，筛选/统计/现签 URL 都在来源方完成）",
        when_unregistered="任务中心不显示生图记录：统计与列表里都不计入这一路，"
        "视频与替换档案照常显示。只跑任务模块的单测就是这个状态",
        is_registered=has_generation_feed,
    ),
    PortSpec(
        name="export-sources",
        module="core.ports.export_sources",
        protocol="ExportSource",
        implementer="任何拥有可导出表的业务模块（当前 modules/task 注册 `tasks`）。"
        "框架表（audit_events）由 modules/export 自己实现，不走这里",
        when_unregistered="导出功能仍可用，只是可选数据源为空："
        "`GET /exports/sources` 只剩内置的 audit_events，创建别的源返回 400",
        is_registered=lambda: bool(export_sources()),
    ),
    # ---- 资产库 v2：三个注入口刻意与旧 asset 的注入口分开 ----
    # 并存期两套库同时对在线，共用注入口会让「问的是哪一边」变成隐式行为。
    PortSpec(
        name="org-directory",
        module="core.ports.org_directory",
        protocol="OrgDirectory",
        implementer="拥有组织模型的模块（当前是 modules/identity 的 user_groups / group_members）",
        when_unregistered="返回空集：小组素材库为空、组名显示为空串。"
        "这是中性方向——少看见不会多看见；抛异常会让「删掉身份模块」变成"
        "「资产库起不来」",
        is_registered=has_org_directory,
    ),
    PortSpec(
        name="permission-directory",
        module="core.ports.permission_directory",
        protocol="PermissionDirectory",
        implementer="modules/identity（按 user id 解析当前权限，含停用判断）",
        when_unregistered="跳过复核：受理时已判过权限。导出 worker 在无身份模块的"
        "独立部署里仍能工作；注册后排队期间被撤权的导出会失败",
        is_registered=has_permission_directory,
    ),
    PortSpec(
        name="library-lookup",
        module="core.ports.library_lookup",
        protocol="LibraryLookup",
        implementer="modules/library（v2 资产库，import 期注册 `SqlLibraryLookup`）",
        when_unregistered="fail-closed（见本文件开头的例外说明）：抛 503，不返回空映射。"
        "退化成「查不到 = 不存在」会把装配故障报成用户数据问题",
        is_registered=has_library_lookup,
    ),
    PortSpec(
        name="group-cleanup",
        module="core.ports.group_cleanup",
        protocol="GroupCleanup",
        implementer="modules/library（删组时清理 library_asset_groups 与 library_group_leaders，"
        "重算只靠该组可见素材的 visibility）",
        when_unregistered="返回 0（中性值）：删组照常，素材库未部署时没有共享数据要清",
        is_registered=has_group_cleanup,
    ),
    PortSpec(
        name="library-ingest",
        module="core.ports.library_ingest",
        protocol="LibraryIngest",
        implementer="modules/library（`ingest_generated()`，生成侧只能经它落草稿箱）",
        when_unregistered="fail-closed：抛 503。生成成功但没入库是最难发现的一类问题，"
        "宁可让生成侧显式失败一次",
        is_registered=has_library_ingest,
    ),
    PortSpec(
        name="library-references",
        module="core.ports.library_references",
        protocol="LibraryReferenceChecker",
        implementer="modules/library（v2 封装成员、下载任务）、modules/image"
        "（参考图快照，purge 后重试读不到字节）、modules/task"
        "（`video_tasks.reference_library_ids`）",
        when_unregistered="fail-closed：抛 503，v2 资产一律不可彻底删除。"
        "「查不到 = 没人引用」在这里等于静默放行不可逆删除",
        # 判「声明 ⊆ 实现」而不是「有没有人注册」：注册了却漏声明时，某个来源会
        # 被静默忽略，删除照样放行——这正是已下线的 v1 `asset-references` 的教训。
        is_registered=library_references_ready,
    ),
    PortSpec(
        name="model-generation",
        module="core.ports.model_generation",
        protocol="ModelGeneration",
        implementer="modules/model_driver（统一生成门面，import 期注册）",
        when_unregistered="fail-closed：抛 503。退化成「空模型列表」会把装配故障"
        "报成用户没配模型，是最难排查的一类问题",
        is_registered=has_model_generation,
    ),
    PortSpec(
        name="submission-ledger",
        module="core.ports.submission_ledger",
        protocol="SubmissionLedger",
        implementer="modules/model_driver（提交台账，import 期注册）",
        when_unregistered="返回 None：查不到台账 → 恢复器保持现状（判「提交结果未知」，"
        "等人工核对）。台账回填不是放行不可逆操作的判定，回填不了只是不能自动续接，"
        "不该把整条恢复流程变成 503",
        is_registered=has_submission_ledger,
    ),
    PortSpec(
        name="task-external-ids",
        module="core.ports.task_external_ids",
        protocol="TaskExternalIdLookup",
        implementer="modules/task（`video_tasks.external_id` 的只读归属查询）",
        when_unregistered="返回空集（fail-closed）：供应商进度查不到任何任务号，"
        "不会把别人的任务暴露出去",
        is_registered=has_task_external_id_lookup,
    ),
    PortSpec(
        name="usage-metrics",
        module="core.ports.usage_metrics",
        protocol="UsageMetricsProvider",
        implementer="每个拥有生成记录的模块各注册一份（当前 modules/task 注册 `video`、"
        "modules/image 注册 `image`）。多实现注入口：各来源各算各的，看板合并",
        when_unregistered="返回中性值（空看板 + `sources` 为空）：不报错、也不假装"
        "「用量为零」—— 看板会在页面上如实说明「暂无数据来源」",
        is_registered=has_usage_metrics,
    ),
    PortSpec(
        name="billing",
        module="core.ports.billing",
        protocol="Billing",
        implementer="infra.billing.BillingService（框架层唯一实现，模块只经端口读写）",
        when_unregistered="读接口返回中性值（空字典 / 空聚合）、写接口空操作："
        "任务中心与看板显示「暂无花费数据」，不报错",
        is_registered=has_billing,
    ),
    PortSpec(
        name="template-usage",
        module="core.ports.template_usage",
        protocol="TemplateUsageProvider",
        implementer="拥有生成记录的模块各注册一份（当前 modules/task、modules/image）。"
        "模板卡片按 template_key 累计尝试次数",
        when_unregistered="返回空字典：模板卡片显示 0 次，不影响模板列表与生成",
        is_registered=has_template_usage,
    ),
    PortSpec(
        name="reviewer-directory",
        module="core.ports.reviewer_directory",
        protocol="ReviewerDirectory",
        implementer="modules/identity（遍历启用账号，用 effective_permissions 判定审片权限）",
        when_unregistered="返回空列表：审片人下拉只剩「自己」，不影响已指派工单的审核",
        is_registered=has_reviewer_directory,
    ),
    PortSpec(
        name="user-workbench",
        module="core.ports.user_workbench",
        protocol="UserWorkbenchDirectory",
        implementer="modules/identity（读取用户个人资料里的 AI 工作台账号，解密密码）",
        when_unregistered="返回 None：拆解封装接口按「还没有配置 AI 工作台」提示",
        is_registered=has_user_workbench,
    ),
    PortSpec(
        name="template-catalog",
        module="core.ports.template_catalog",
        protocol="TemplateCatalog",
        implementer="modules/template_pack（按 key/版本解析模板名与合法版本）",
        when_unregistered="任务受理时不落 template_key/version/name：宁可少统计，"
        "也不让客户端自报的 key 把使用次数刷高；任务本身照常创建",
        is_registered=has_template_catalog,
    ),
    PortSpec(
        name="template-directory",
        module="core.ports.template_directory",
        protocol="TemplateDirectory",
        implementer="modules/template_pack（按首次公开发布时间查模板规格，含作者名）",
        when_unregistered="返回空列表：用量看板「封装」页签显示为空，不报错、"
        "也不假装「没有作者」",
        is_registered=has_template_directory,
    ),
    PortSpec(
        name="frame-image-generation",
        module="core.ports.frame_image_generation",
        protocol="FrameImageGeneration",
        implementer="modules/image（`internal_image.InternalImageGeneration`，import 期注册）",
        when_unregistered="fail-closed：帧候选批次 worker 把批次标 failed「生图能力未装配」；"
        "直接调用 get_* 抛 503。不会静默产出空候选",
        is_registered=has_frame_image_generation,
    ),
    PortSpec(
        name="frame-candidates",
        module="core.ports.frame_candidates",
        protocol="FrameReferenceResolver",
        implementer="modules/template_pack（`frame_service.SpecFrameReferenceResolver`，"
        "import 期注册）",
        when_unregistered="fail-closed：带 frameSelections / frameReferenceIds 的编译与任务"
        "返回 503，不静默丢弃参考帧",
        is_registered=has_frame_reference_resolver,
    ),
    PortSpec(
        name="yyt-materials",
        module="core.ports.yyt_materials",
        protocol="YytMaterialsSource",
        implementer="modules/yyt（`modules.yyt.service.get_materials` 的只读适配，import 期注册）",
        when_unregistered="fail-closed：抛 503。拆解侧拉取柚柚兔素材表现没有「空结果」这个"
        "安全的中性值——返回 0 条会让用户以为柚柚兔真的没有数据",
        is_registered=has_yyt_materials_source,
    ),
    PortSpec(
        name="yyt-metrics",
        module="core.ports.yyt_metrics",
        protocol="YytMetricsSource",
        implementer="modules/yyt（`metrics_port.YytMetricsSourceImpl`，import 期注册）",
        when_unregistered="fail-closed：抛 503。内容复盘没有投放数据就是「算不出结论」，"
        "返回空映射会让用户以为这批片子真的没投放",
        is_registered=has_yyt_metrics_source,
    ),
    PortSpec(
        name="teardown-reports",
        module="core.ports.teardown_reports",
        protocol="TeardownReportsSource",
        implementer="modules/teardown（`yyt_links`，import 期注册）",
        when_unregistered="返回空映射（无关联拆解报告）——复盘分析不因未装配拆解模块而报错",
        is_registered=has_teardown_reports_source,
    ),
    PortSpec(
        name="notification-sender",
        module="core.ports.notifications",
        protocol="NotificationSender",
        implementer="apps/workbench/api/src/modules/inbox（import 期注册 LocalNotificationSender，"
        "直接落云端 RDS）；创意服 apps/creative/api/src/modules/teardown（配置 "
        "INBOX_REMOTE_BASE_URL 时注册远端发送器，调云端 /inbox/notifications）",
        when_unregistered="notify_users() 返回 0（中性值）：业务动作照常，只是没发通知",
        is_registered=has_notification_sender,
    ),
    PortSpec(
        name="user-feishu",
        module="core.ports.user_feishu",
        protocol="UserFeishuDirectory",
        implementer="modules/identity（读 users.feishu_open_id）",
        when_unregistered="返回空映射：飞书加急通道把收件人按「未绑定飞书」跳过，站内信照常投递",
        is_registered=has_user_feishu_directory,
    ),
    PortSpec(
        name="todo-writer",
        module="core.ports.todos",
        protocol="TodoWriter",
        implementer="apps/workbench/api/src/modules/inbox（import 期注册 LocalTodoWriter，"
        "写 inbox_todos 表）；创意服 apps/creative/api/src/modules/teardown（配置 "
        "INBOX_REMOTE_BASE_URL 时注册远端实现，调云端 /inbox/service/todos）",
        when_unregistered="返回中性值：open_todo 返回 None、关闭返回 0；业务流程照常，"
        "只是不落待办",
        is_registered=has_todo_writer,
    ),
    PortSpec(
        name="user-directory",
        module="core.ports.user_directory",
        protocol="UserDirectory",
        implementer="modules/identity（只读查询启用用户、角色清单与收件人有效性）",
        when_unregistered="返回中性值：搜索返回空页、角色清单为空、active_user_ids 返回 None",
        is_registered=has_user_directory,
    ),
)


def port_status() -> list[tuple[PortSpec, bool]]:
    """当前进程内每个注入口是否已接上实现。"""
    return [(spec, spec.is_registered()) for spec in PORT_CATALOG]
