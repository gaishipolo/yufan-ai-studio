"""创意拆解工作台：上传创意视频、真实拆解流水线与报告。

本期最小闭环：
- 内置词表（结构段落名带阶段属性）+ 默认拆解模板；
- 创意视频只支持上传来源；
- 后台任务 `teardown.analyze`：ffmpeg 镜头切分 → 本地 ASR → 外文翻译（可选）→
  逐镜头视觉分析（声明 image 能力的模型）→ 整条综合（结构/6 块/整条标签）。
"""

from api.module import ModuleSpec
from core.pages import PageSpec
from core.permissions import PermissionSpec, register_role_permissions
from modules.teardown.cli import register as register_cli
from modules.teardown.router import router
from modules.teardown.seed import bootstrap, seed_defaults
from modules.teardown.selfcheck import doctor_check as health_check
from modules.teardown.worker import recover_interrupted

# 副作用导入：注册 teardown.analyze handler 与周期 gc；漏了会启动期核对失败。
from modules.teardown import maintenance, worker, yyt_links  # noqa: E402,F401  isort: skip

# 创意拆解专属权限进内置角色（编辑可上传/拆解/归类/维护词表与模板；只读成员只读）。
# 公共 identity 不认识本产品：只有本模块被加载时这些默认权限才存在。
register_role_permissions(
    "editor",
    "teardown:read",
    "teardown:manage",
    "teardown:analyze",
    "page:teardown-library",
    "page:teardown-products",
    "page:teardown-competitors",
    "page:teardown-compare",
    "page:teardown-ai-insight",
    "page:teardown-scripts",
    "page:teardown-remake",
    "page:teardown-templates",
    "page:teardown-performance",
    "page:yyt-review",
)
register_role_permissions(
    "viewer",
    "teardown:read",
    "page:teardown-library",
    "page:teardown-products",
    "page:teardown-competitors",
    "page:teardown-compare",
    "page:teardown-ai-insight",
    "page:teardown-scripts",
    "page:teardown-remake",
    "page:teardown-templates",
    "page:teardown-performance",
    "page:yyt-review",
)

module = ModuleSpec(
    name="teardown",
    router=router,
    tags=["创意拆解"],
    description="创意拆解工作台：创意视频上传、真实拆解流水线、标签词表与报告",
    order=46,
    permissions=(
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
            pages=("page:teardown-library", "page:teardown-scripts"),
        ),
        PermissionSpec(
            "teardown:analyze",
            "发起 AI 拆解、拆片对比与同款脚本（会调用付费模型）",
            group="创意拆解",
            pages=("page:teardown-library", "page:teardown-compare", "page:teardown-scripts"),
        ),
    ),
    # 页面码与前端 modules/teardown/module.ts 的入口权限一一对应（router.test.ts 守卫）。
    # 本期只有创意库/详情接了真实接口，其余页面的数据仍是前端 mock，但页面码先声明齐，
    # 后续逐页接后端时不用再改 ModuleSpec 契约。
    pages=(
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
        PageSpec(code="page:teardown-scripts", name="脚本库", route="/teardown/scripts"),
        PageSpec(code="page:teardown-remake", name="翻拍片单", route="/teardown/remake"),
        PageSpec(code="page:teardown-templates", name="拆解模板", route="/teardown/templates"),
    ),
    bootstrap=bootstrap,
    startup=recover_interrupted,
    doctor=health_check,
    seed=seed_defaults,
    jobs=(
        "teardown.analyze",
        "teardown.compare",
        "teardown.script",
        "teardown.transcode",
        "teardown.link.download",
        "teardown.insight_agent",
        "teardown.similarity",
        "teardown.youyou.download",
        "teardown.yyt.download",
    ),
    periodic=("teardown.gc", "teardown.upload_cleanup", "teardown.recover"),
    cli=register_cli,
)
