"""混剪：从剪辑素材库选材，按框架拼接成片。

第一阶段包含剪辑素材库、框架、工单、ffmpeg 渲染与审片入库。
"""

from api.module import ModuleSpec
from core.pages import PageSpec
from core.permissions import PermissionSpec
from core.ports.library_asset_observer import register_library_asset_observer
from core.ports.library_references import (
    LibraryReferenceSource,
    bind_library_reference_sources,
)
from modules.mixcut.cli import register as register_cli
from modules.mixcut.health import check as health_check
from modules.mixcut.observer import MixcutAssetObserver
from modules.mixcut.references import CutAssetReferences
from modules.mixcut.router import router
from modules.mixcut.service import bootstrap, seed_defaults

# 副作用导入：注册 mixcut.render / mixcut.classify handler；漏了会启动期核对失败。
from modules.mixcut import (  # noqa: E402,F401  isort: skip
    classification_worker,
    maintenance,
    transcription_worker,
    worker,
)


async def _recover_interrupted() -> None:
    """启动恢复：渲染与 AI 分类各自把自己停在 `running` 的记录判失败。

    两条链的取舍一致：进程断在「请求已发出、结论未落库」的窗口里时，宁可留一条
    可排查的失败记录，也不自动重发（重新发一次 = 再付一次费）。
    """
    await worker.recover_interrupted_renders()
    await classification_worker.recover_interrupted_classifications()
    await transcription_worker.recover_interrupted_transcripts()


LIBRARY_REFERENCE_SOURCES = (
    LibraryReferenceSource(
        name="mixcut_cut_assets",
        checker=CutAssetReferences(),
        location="modules/mixcut/models.py:MixcutCutAsset",
        description="未终态混剪工单正在使用的素材",
    ),
)
bind_library_reference_sources("mixcut", LIBRARY_REFERENCE_SOURCES)
register_library_asset_observer(MixcutAssetObserver())

module = ModuleSpec(
    name="mixcut",
    router=router,
    tags=["混剪"],
    description="混剪：剪辑素材库、框架、工单、审片",
    order=45,
    permissions=(
        PermissionSpec(
            "mixcut:asset:read",
            "查看剪辑素材库",
            description="含 AI 分类任务历史与逐条结果（与 `mixcut:asset:classify` 任一即可读）。",
            group="混剪",
            pages=("page:mixcut-assets", "page:mixcut-create"),
        ),
        PermissionSpec(
            "mixcut:asset:manage",
            "管理剪辑素材（加入 / 移出 / 改类别标签）",
            group="混剪",
            pages=("page:mixcut-assets",),
        ),
        PermissionSpec(
            "mixcut:asset:classify",
            "发起、取消 AI 分类任务并应用分类建议",
            description=(
                "AI 分类会逐条调用付费视频模型（单次最多 50 条，后台每批 10 条自动分批），因此与"
                "「管理剪辑素材」分开：能改素材标签不等于能花钱调用模型。"
            ),
            group="混剪",
            pages=("page:mixcut-assets",),
        ),
        PermissionSpec(
            "mixcut:taxonomy:manage",
            "管理剪辑素材的类别与标签",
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
    ),
    bootstrap=bootstrap,
    doctor=health_check,
    seed=seed_defaults,
    startup=_recover_interrupted,
    # 运维命令（mixcut-scene-backfill）由模块自己挂到 `app` 上：
    # 写在 src/cli.py 里等于框架反向 import 业务模块（见 identity/library 的先例）。
    cli=register_cli,
    jobs=("mixcut.render", "mixcut.classify", "mixcut.scene", "mixcut.transcribe"),
    periodic=(
        "mixcut.tmp.gc",
        "mixcut.projection.refresh",
        "mixcut.classify.sweep",
    ),
    library_reference_sources=LIBRARY_REFERENCE_SOURCES,
    pages=(
        PageSpec(
            code="page:mixcut-assets",
            name="剪辑素材库",
            route="/mixcut/assets",
            description="剪辑专用素材的分类、标签与引用",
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
    ),
)
