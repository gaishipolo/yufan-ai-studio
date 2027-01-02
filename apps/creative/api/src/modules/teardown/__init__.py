"""创意拆解工作台：上传创意视频、真实拆解流水线与报告。

本期最小闭环：
- 内置词表（结构段落名带阶段属性）+ 默认拆解模板；
- 创意视频只支持上传来源；
- 后台任务 `teardown.analyze`：ffmpeg 镜头切分 → 本地 ASR → 外文翻译（可选）→
  逐镜头视觉分析（声明 image 能力的模型）→ 整条综合（结构/6 块/整条标签）。
"""

from api.module import ModuleSpec
from core.config import settings
from core.creative_catalog import TEARDOWN_PAGES, TEARDOWN_PERMISSIONS
from core.ports.notifications import (
    has_notification_sender,
    register_notification_sender,
)
from core.ports.todos import has_todo_writer, register_todo_writer
from modules.teardown.cli import register as register_cli
from modules.teardown.remote_inbox import RemoteNotificationSender, RemoteTodoWriter
from modules.teardown.router import router
from modules.teardown.seed import bootstrap, seed_defaults
from modules.teardown.selfcheck import doctor_check as health_check
from modules.teardown.worker import recover_interrupted

# 副作用导入：注册 teardown.analyze handler 与周期 gc；漏了会启动期核对失败。
from modules.teardown import maintenance, worker, yyt_links  # noqa: E402,F401  isort: skip

# 创意服接云端消息主库：配置了 INBOX_REMOTE_BASE_URL 时注册远端通知/待办写入器；
# 云端（工作台产品）已由 inbox 模块注册本地实现，这里不覆盖。
if settings.inbox_remote_base_url.strip():
    if not has_notification_sender():
        register_notification_sender(RemoteNotificationSender())
    if not has_todo_writer():
        register_todo_writer(RemoteTodoWriter())

# 创意拆解的内置角色默认权限统一由公共模块 modules.creative_access 注册
# （定义见 core.creative_catalog）。

module = ModuleSpec(
    name="teardown",
    router=router,
    tags=["创意拆解"],
    description="创意拆解工作台：创意视频上传、真实拆解流水线、标签词表与报告",
    order=46,
    permissions=TEARDOWN_PERMISSIONS,
    # 页面码与前端 modules/teardown/module.ts 的入口权限一一对应（router.test.ts 守卫）。
    # 本期只有创意库/详情接了真实接口，其余页面的数据仍是前端 mock，但页面码先声明齐，
    # 后续逐页接后端时不用再改 ModuleSpec 契约。
    pages=TEARDOWN_PAGES,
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
