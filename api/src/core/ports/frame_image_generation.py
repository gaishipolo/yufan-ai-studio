"""模板帧候选的内部生图端口：提交单张候选、查询结果、清理产物。

`modules/template_pack` 不能 import `modules/image`（业务模块禁止互相 import）。
帧候选批次需要「以帧图 + 用户参考图为参考，调用真实 image 模型生成候选图」，
所以把生图能力做成注入口：`modules/image` 在 import 期注册实现，批次 worker
只认这份契约。

未注册时 **fail-closed**：批次 worker 把批次标 failed「生图能力未装配」，
不会静默产出空候选；调用方拿到的 `get_frame_image_generation()` 抛 503。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from core.exceptions import Unavailable
from core.ports.host import Port

__all__ = [
    "FrameImageGeneration",
    "FrameImageJobStatus",
    "FrameImageReference",
    "FrameImageRequest",
    "get_frame_image_generation",
    "has_frame_image_generation",
    "register_frame_image_generation",
    "reset_frame_image_generation",
]


@dataclass(frozen=True, slots=True)
class FrameImageReference:
    """候选生图的一张参考图：帧源图或用户选中的目标参考图。"""

    id: str
    storage_key: str
    mime_type: str = "image/png"


@dataclass(frozen=True, slots=True)
class FrameImageRequest:
    owner_id: str
    model: str
    prompt: str
    references: tuple[FrameImageReference, ...] = ()
    params: Mapping[str, Any] = field(default_factory=dict)
    name: str = ""
    #: 同一候选同一次尝试的幂等键：非空时实现必须复用同一内部作业，不能重复计费。
    idempotency_key: str = ""


@dataclass(frozen=True, slots=True)
class FrameImageJobStatus:
    """内部生图作业的只读状态快照（与 `image_jobs.status` 同词）。"""

    status: str
    output_key: str | None = None
    mime_type: str = ""
    error: str = ""


@runtime_checkable
class FrameImageGeneration(Protocol):
    async def submit(self, request: FrameImageRequest) -> str:
        """建一条内部生图作业（purpose=frame_candidate）并入队，返回作业 id。

        request.idempotency_key 非空时，同键重复提交必须返回同一个作业 id，
        不得创建第二条作业或再次触发付费生成。
        """
        ...

    async def status(self, job_id: str) -> FrameImageJobStatus | None:
        """查询作业状态；不存在返回 None。"""
        ...

    async def purge_output(self, job_id: str) -> None:
        """删除该作业产出的对象（批次丢弃/回收时调用）；幂等。"""
        ...


_impl: Port[FrameImageGeneration] = Port("frame-image-generation", multi=False)


def register_frame_image_generation(impl: FrameImageGeneration) -> FrameImageGeneration:
    return _impl.provide(impl, owner="modules.image")


def reset_frame_image_generation() -> None:
    """仅测试使用。"""
    _impl.reset()


def has_frame_image_generation() -> bool:
    return _impl.has()


def get_frame_image_generation() -> FrameImageGeneration:
    impl = _impl.single()
    if impl is None:
        raise Unavailable("帧生图能力未装配：没有任何模块注册 FrameImageGeneration")
    return impl
