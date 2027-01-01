"""混剪：从镜头库选材，按框架拼接成片。

第一阶段包含镜头库、框架、工单、ffmpeg 渲染与审片入库。
"""

from api.module import ModuleSpec
from core.creative_catalog import MIXCUT_PAGES, MIXCUT_PERMISSIONS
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
    description="混剪：镜头库、框架、工单、审片",
    order=45,
    permissions=MIXCUT_PERMISSIONS,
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
    pages=MIXCUT_PAGES,
)
