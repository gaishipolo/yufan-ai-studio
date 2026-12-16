"""任务/编译消费「模板帧候选引用」的只读端口。

`modules/task` / 模板编译要校验「用户选中的候选帧是否属于本人、是否属于当前
模板版本、是否成功、批次是否过期/丢弃」，而候选表在 `modules/template_pack`。
业务模块不能互相 import，所以由 `template_pack` 注册一个解析器，消费方只认
`FrameReferenceInfo` 与 `FrameReferenceResolver.resolve`。

未注册时 **fail-closed**：带 `frameReferenceIds` 的编译/任务直接返回 503，
不静默忽略参考帧（那会让用户以为换帧生效了，实际拿到原图）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import Unavailable
from core.ports.host import Port

__all__ = [
    "FrameReferenceInfo",
    "FrameReferenceResolver",
    "get_frame_reference_resolver",
    "has_frame_reference_resolver",
    "register_frame_reference_resolver",
    "reset_frame_reference_resolver",
]


@dataclass(frozen=True, slots=True)
class FrameReferenceInfo:
    """一张候选帧的归属/状态/存储快照。"""

    id: str
    owner_id: str
    template_key: str
    template_version: int
    frame_slot_key: str
    storage_key: str
    mime_type: str
    size_bytes: int
    status: str
    batch_status: str
    expires_at: datetime | None = None


@runtime_checkable
class FrameReferenceResolver(Protocol):
    async def resolve(
        self, session: AsyncSession, actor_id: str, ids: Sequence[str]
    ) -> Mapping[str, FrameReferenceInfo]:
        """按 id 批量返回候选帧信息；不存在/已删除的 id 不出现在结果里。"""
        ...


_resolver: Port[FrameReferenceResolver] = Port("frame-candidates", multi=False)


def register_frame_reference_resolver(
    impl: FrameReferenceResolver,
) -> FrameReferenceResolver:
    return _resolver.provide(impl, owner="modules.template_pack")


def reset_frame_reference_resolver() -> None:
    """仅测试使用。"""
    _resolver.reset()


def has_frame_reference_resolver() -> bool:
    return _resolver.has()


def get_frame_reference_resolver() -> FrameReferenceResolver:
    impl = _resolver.single()
    if impl is None:
        raise Unavailable(
            "帧候选引用查询未装配：没有任何模块注册 FrameReferenceResolver"
        )
    return impl
