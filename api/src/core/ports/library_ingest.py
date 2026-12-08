"""生成产物入库注入口。

image / template / task 三个模块在生成完成后要把结果写进资产库 v2，但它们
不能 import `modules.library`（业务模块之间不许互相 import）。所以由资产库
模块实现这个协议，生成侧只认 `ingest_generated()`。

## 语义边界（写在协议上，不是注释）

- **落点固定**：`state=draft`、`visibility=personal`。生成结果先进草稿箱，
  由本人（或持 `library:draft:review` 的人）确认后才进个人库。协议不给调用方
  传 `state` / `visibility` 的机会——想直接入库的调用方应该走用户操作，不是这里。
- **`source_key` 是幂等键**：生成侧的轮询可能重复回调，同一个 `source_key`
  第二次调用必须返回同一个 `asset_id` 且 `created=False`，不能产生第二行。
- **字节必须物化**：三选一，不接受「只存一个外部 URL」——外部链接会过期，
  详情页与下载都会裂。
  - `storage_key`：已经在主对象存储里（生图落盘走这条）；
  - `source_url`：可下载的地址，服务端取回再存；
  - `archive_key`：**归档存储**里的对象 key（模板库替换成片走这条）。归档盘与主
    对象存储是两个驱动，字节必须由实现方物化后再写进资产库自己的 blob，不能只
    登记一个跨存储的指针——归档盘有独立的清理周期，指针会悬空。

## 未注册时的行为

fail-closed：抛 `Unavailable`(503)。生成结果悄悄不落库是最难发现的一类问题
（用户看到「生成成功」，去资产库找不到），宁可让生成侧显式失败一次。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import Unavailable
from core.ports.host import Port
from core.ports.library_lookup import LibraryAssetKind

__all__ = [
    "IngestRequest",
    "IngestResult",
    "LibraryIngest",
    "get_library_ingest",
    "has_library_ingest",
    "register_library_ingest",
    "reset_library_ingest",
]


@dataclass(frozen=True, slots=True)
class IngestRequest:
    """一次生成结果入库请求。

    `generation` 是**冻结快照**，不是联表查询：生成参数散落在
    `image_jobs` / `video_tasks` / `model_driver` 的作业表里，且历史数据
    没有完整记录。入库时能拿到什么就存什么，详情页对缺失字段显示「未记录」。
    """

    source_module: str
    """`image` / `template` / `task`，用于追溯与幂等键前缀。"""

    source_task_id: str
    """业务侧任务 / 作业 / 运行 id。"""

    source_key: str
    """幂等键 = `sourceModule:sourceTaskId[:index]`，全局唯一。"""

    kind: LibraryAssetKind
    """生成结果的类型，只允许 `video` / `image`（由实现方校验）。"""

    #: 归属人。生成任务的 owner 在业务表里（`image_jobs.owner_id` 等），
    #: 而 worker 里没有请求上下文，所以调用方**应该显式传**；留空时退回
    #: `get_current_user()`（请求内调用），两者都没有就拒绝入库——
    #: 归属是这个模块的权限基础，不能猜一个默认账号。
    owner_id: str = ""

    name: str = ""
    storage_key: str = ""
    source_url: str = ""
    archive_key: str = ""
    """归档存储里的对象 key；仅由受信任的服务端调用方填写（见模块 docstring）。

    模板库替换成片的字节在 `ArchiveStorage`，不在主对象存储里。留出这个字段后，
    将来 `ReplacementPipeline.archive_request()` 只要把 `run.output_key` 放进来，
    就能一行复用 `library-ingest`，不必在业务模块里复制字节或 import 资产库。
    """
    mime_type: str = ""
    size_bytes: int = 0
    replaces_asset_id: str = ""
    """把这条资产**原地替换**成新内容（同一个 asset id，引用不断）。

    去字幕版走的就是这条路：资产库只保留去字幕后的那一版，而模板/镜头里已经
    引用过原片资产的地方不该断。留空 = 正常新建。实现方必须校验归属与未删除，
    替换是破坏性操作，不能接受跨用户覆盖。
    """
    generation: Mapping[str, object] = field(default_factory=dict)
    #: 生成侧显式配置的标签。入库时还会**并上参考素材身上的可打标标签**
    #: （从上面这份冻结快照读参考素材 id），所以产物最终标签可能多于这里。
    tag_ids: Sequence[str] = field(default_factory=tuple)

    origin: str = "generated"
    """资产来源。**只由服务端内部调用方**（`library-ingest` 端口）填写。

    HTTP `POST /assets/from-generation` 不暴露这个入参，只能写 `generated`。
    取值见资产库的 `LibraryAssetOrigin`；实现方对未知值必须拒绝——来源是
    列表筛选与卡片展示的依据，静默落一个拼错的值比报错更难查。
    空串按 `generated` 处理，其它生成链路不传时行为不变。
    """


@dataclass(frozen=True, slots=True)
class IngestResult:
    """入库结果。`created=False` 表示命中了 `source_key` 幂等，没有新建行。"""

    asset_id: str
    created: bool


@runtime_checkable
class LibraryIngest(Protocol):
    """把一次生成结果写进资产库 v2 的草稿箱。"""

    async def ingest_generated(
        self, session: AsyncSession, request: IngestRequest
    ) -> IngestResult:
        """幂等写入；实现方只 flush，由调用方在业务边界统一 commit。"""
        ...

    async def confirm_generated(self, session: AsyncSession, asset_id: str) -> bool:
        """把刚入库的草稿确认为可用（只给受信任的服务端调用方）。

        生成结果默认进草稿箱；审片通过的成片需要立即可见，所以这里提供一个
        窄口：只改 `state=draft → active`，不改可见性、不改归属。

        只 flush，不 commit：调用方把「确认」与自己的业务状态放进同一次提交。
        """
        ...


_ingest: Port[LibraryIngest] = Port("library-ingest", multi=False)


def register_library_ingest(port: LibraryIngest) -> LibraryIngest:
    return _ingest.provide(port, owner="modules.library")


def has_library_ingest() -> bool:
    return _ingest.has()


def get_library_ingest() -> LibraryIngest:
    impl = _ingest.single()
    if impl is None:
        raise Unavailable(
            "资产库入库不可用：没有任何模块注册 LibraryIngest。"
            "生成结果会丢失，先确认 `discover_modules()` 已执行。"
        )
    return impl


def reset_library_ingest() -> None:
    """仅测试用。"""
    _ingest.reset()
