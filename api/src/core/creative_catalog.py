"""创意产品（混剪 / 创意拆解 / 数据复盘）的权限与页面目录（单一来源）。

权限的判定实现在创意服（`apps/creative/api/src/modules/{mixcut,teardown,yyt}`），
但云端工作台需要同一份目录来做两件事：

1. 云端「用户与权限」页展示并配置创意权限（角色 / 小组 / 团队 / 个人四层授予）；
2. 云端 `/identity/me` 在页面门控后把创意权限与页面码一起下发给创意服
   （创意服只信云端，不再从旧库叠加权限）。

两端业务模块不能互相 import，所以把声明放在 core 的共享目录里：
创意模块用它们组装自己的 ModuleSpec（继续持有 require 判定点），
公共模块 `modules/creative_access`（catalog_only）把它们并进云端目录。
"""

from __future__ import annotations

from core.pages import PageSpec
from core.permissions import PermissionSpec

MIXCUT_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "mixcut:asset:read",
        "查看镜头库",
        description="含 AI 分类任务历史与逐条结果（与 `mixcut:asset:classify` 任一即可读）。",
        group="混剪",
        pages=("page:mixcut-assets", "page:mixcut-create"),
    ),
    PermissionSpec(
        "mixcut:asset:manage",
        "管理镜头（加入 / 移出 / 改类别标签）",
        group="混剪",
        pages=("page:mixcut-assets",),
    ),
    PermissionSpec(
        "mixcut:asset:classify",
        "发起、取消 AI 分类任务并应用分类建议",
        description=(
            "AI 分类会逐条调用付费视频模型（单次最多 50 条，后台每批 10 条自动分批），因此与"
            "「管理镜头」分开：能改素材标签不等于能花钱调用模型。"
        ),
        group="混剪",
        pages=("page:mixcut-assets",),
    ),
    PermissionSpec(
        "mixcut:taxonomy:manage",
        "管理镜头库的类别与标签",
        group="混剪",
        pages=("page:mixcut-assets",),
    ),
    PermissionSpec(
        "mixcut:framework:read",
        "查看自己的混剪框架",
        group="混剪",
        pages=("page:mixcut-create",),
    ),
    PermissionSpec(
        "mixcut:framework:write",
        "新建、编辑、删除自己的混剪框架",
        group="混剪",
        pages=("page:mixcut-create",),
    ),
    PermissionSpec(
        "mixcut:framework:manage:any",
        "管理所有人的混剪框架",
        group="混剪",
        pages=("page:mixcut-create",),
    ),
    PermissionSpec(
        "mixcut:order:create",
        "创建混剪工单",
        group="混剪",
        pages=("page:mixcut-create",),
    ),
    PermissionSpec(
        "mixcut:order:read",
        "查看自己或被指派的混剪工单",
        group="混剪",
        pages=("page:mixcut-tasks", "page:mixcut-review"),
    ),
    PermissionSpec(
        "mixcut:order:read:any",
        "查看所有混剪工单",
        group="混剪",
        pages=("page:mixcut-tasks", "page:mixcut-review"),
    ),
    PermissionSpec(
        "mixcut:order:update",
        "提交、重试、取消自己的混剪工单",
        group="混剪",
        pages=("page:mixcut-tasks",),
    ),
    PermissionSpec(
        "mixcut:review",
        "审核混剪成片",
        group="混剪",
        pages=("page:mixcut-review",),
    ),
)

MIXCUT_PAGES: tuple[PageSpec, ...] = (
    PageSpec(
        code="page:mixcut-assets",
        name="镜头库",
        route="/mixcut/assets",
        description="混剪镜头素材的分类、标签与引用",
    ),
    PageSpec(
        code="page:mixcut-create",
        name="创建工单",
        route="/mixcut/create",
        description="用框架或自定义配置创建混剪工单",
    ),
    PageSpec(
        code="page:mixcut-tasks",
        name="混剪任务中心",
        route="/mixcut/tasks",
        description="查看混剪工单与生成进度",
    ),
    PageSpec(
        code="page:mixcut-review",
        name="混剪审片",
        route="/mixcut/review",
        description="审核混剪成片并通过入库",
    ),
)

TEARDOWN_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "teardown:read",
        "查看创意拆解库、词表、模板与拆解报告",
        group="创意拆解",
        # 创意拆解各页面（产品/竞品/对比/洞察/翻拍片单/模板）都要读创意库与报告，
        # 页面码先全部挂到读权限上；写/拆解权限只归创意库页与详情页。
        pages=(
            "page:teardown-library",
            "page:teardown-products",
            "page:teardown-competitors",
            "page:teardown-compare",
            "page:teardown-ai-insight",
            "page:teardown-scripts",
            "page:teardown-compliance",
            "page:teardown-reviews",
            "page:teardown-work-orders",
            "page:teardown-deliverables",
            "page:teardown-remake",
            "page:teardown-templates",
            "page:teardown-performance",
            "page:yyt-review",
        ),
    ),
    PermissionSpec(
        "teardown:manage",
        "上传/删除创意视频、编辑归类与报告标签",
        group="创意拆解",
        pages=("page:teardown-library",),
    ),
    PermissionSpec(
        "teardown:analyze",
        "发起 AI 拆解、拆片对比与同款脚本（会调用付费模型）",
        group="创意拆解",
        pages=("page:teardown-library", "page:teardown-compare"),
    ),
    PermissionSpec(
        "teardown:script_write",
        "新建/编辑创意脚本并保存版本",
        group="创意拆解",
        pages=("page:teardown-scripts", "page:teardown-compliance"),
    ),
    PermissionSpec(
        "teardown:compliance_manage",
        "维护卡审规则、录入送审结果",
        group="创意拆解",
        pages=("page:teardown-compliance",),
    ),
    PermissionSpec(
        "teardown:review",
        "认领审稿，勾选三关与检查单、批注、通过或退回",
        group="创意拆解",
        pages=("page:teardown-reviews",),
    ),
    PermissionSpec(
        "teardown:produce",
        "新建制作单、维护段位派发与成片回填",
        group="创意拆解",
        pages=("page:teardown-work-orders", "page:teardown-deliverables"),
    ),
)

TEARDOWN_PAGES: tuple[PageSpec, ...] = (
    PageSpec(
        code="page:teardown-library",
        name="创意库",
        route="/teardown/library",
        description="创意库列表与视频拆解详情",
    ),
    PageSpec(code="page:teardown-products", name="产品", route="/teardown/products"),
    PageSpec(code="page:teardown-competitors", name="竞品", route="/teardown/competitors"),
    PageSpec(code="page:teardown-compare", name="拆片对比", route="/teardown/compare"),
    PageSpec(code="page:teardown-ai-insight", name="AI 洞察", route="/teardown/ai-insight"),
    PageSpec(code="page:teardown-scripts", name="创意脚本", route="/teardown/scripts"),
    PageSpec(code="page:teardown-compliance", name="卡审台", route="/teardown/compliance"),
    PageSpec(code="page:teardown-reviews", name="审稿台", route="/teardown/reviews"),
    PageSpec(code="page:teardown-work-orders", name="制作单", route="/teardown/work-orders"),
    PageSpec(code="page:teardown-deliverables", name="成片", route="/teardown/deliverables"),
    PageSpec(code="page:teardown-remake", name="翻拍片单", route="/teardown/remake"),
    PageSpec(code="page:teardown-templates", name="拆解模板", route="/teardown/templates"),
)

YYT_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "yyt:read",
        "查看柚柚兔投放报表、任务进度与复盘分析",
        group="数据复盘",
        pages=("page:yyt-reports", "page:yyt-tasks", "page:yyt-analytics"),
    ),
)

YYT_PAGES: tuple[PageSpec, ...] = (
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
    PageSpec(
        code="page:yyt-analytics",
        name="复盘分析",
        route="/yyt/analytics",
        description="成片×日投放复盘分析（透视与下钻，读本地落库数据）",
    ),
    PageSpec(
        code="page:teardown-performance",
        name="表现分析",
        route="/teardown/performance",
        description="表现分析看板：达标口径、排行、元素透视、阈值复盘与素材明细",
    ),
    PageSpec(
        code="page:yyt-review",
        name="内容复盘",
        route="/yyt/review",
        description="内容复盘决策工作台：显著结论、维度提升度与置信区间、单片诊断",
    ),
)

CREATIVE_CATALOG_PERMISSIONS: tuple[PermissionSpec, ...] = (
    *MIXCUT_PERMISSIONS,
    *TEARDOWN_PERMISSIONS,
    *YYT_PERMISSIONS,
)

CREATIVE_CATALOG_PAGES: tuple[PageSpec, ...] = (
    *MIXCUT_PAGES,
    *TEARDOWN_PAGES,
    *YYT_PAGES,
)

#: 内置角色 `editor` 的创意权限默认值 —— 只包含创意模块代码里原本声明过的默认值
#: （teardown 的 read/manage/analyze + 页面码、yyt 的 read + 页面码）。
#: 混剪（mixcut）模块从未声明角色默认权限：旧库里 editor 的混剪权限属于该库的历史角色配置，
#: 上云时通过一次性数据迁移复制到云端角色，不写成代码默认值
#: （避免新环境/新角色默认拿到付费与审片权）。
CREATIVE_EDITOR_DEFAULTS: tuple[str, ...] = (
    "teardown:read",
    "teardown:manage",
    "teardown:analyze",
    "teardown:script_write",
    "teardown:compliance_manage",
    "teardown:review",
    "teardown:produce",
    "page:teardown-library",
    "page:teardown-products",
    "page:teardown-competitors",
    "page:teardown-compare",
    "page:teardown-ai-insight",
    "page:teardown-scripts",
    "page:teardown-compliance",
    "page:teardown-reviews",
    "page:teardown-work-orders",
    "page:teardown-deliverables",
    "page:teardown-remake",
    "page:teardown-templates",
    "page:teardown-performance",
    "page:yyt-review",
    "yyt:read",
    "page:yyt-reports",
    "page:yyt-tasks",
    "page:yyt-analytics",
)

#: 内置角色 `viewer` 的创意权限默认值（只读：创意拆解 + 数据复盘，不含混剪）。
CREATIVE_VIEWER_DEFAULTS: tuple[str, ...] = (
    "teardown:read",
    "page:teardown-library",
    "page:teardown-products",
    "page:teardown-competitors",
    "page:teardown-compare",
    "page:teardown-ai-insight",
    "page:teardown-scripts",
    "page:teardown-compliance",
    "page:teardown-reviews",
    "page:teardown-work-orders",
    "page:teardown-deliverables",
    "page:teardown-remake",
    "page:teardown-templates",
    "page:teardown-performance",
    "page:yyt-review",
    "yyt:read",
    "page:yyt-reports",
    "page:yyt-tasks",
    "page:yyt-analytics",
)
