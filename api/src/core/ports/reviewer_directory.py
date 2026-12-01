"""审片人目录：按权限码列出可被指派的人。

业务模块不能 import 身份模块；这里只回答「谁持有 ref_code」，不暴露角色/小组表。
未注册时返回空列表（中性值），界面显示「暂时只能自己审」。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.host import Port


@dataclass(frozen=True, slots=True)
class ReviewerRef:
    id: str
    name: str


class ReviewerDirectory(Protocol):
    async def reviewers(self, session: AsyncSession, permission: str) -> Sequence[ReviewerRef]: ...


_directory: Port[ReviewerDirectory] = Port("reviewer-directory", multi=False)


def register_reviewer_directory(impl: ReviewerDirectory) -> ReviewerDirectory:
    return _directory.provide(impl, owner="modules.identity")


def has_reviewer_directory() -> bool:
    return _directory.has()


def get_reviewer_directory() -> ReviewerDirectory | None:
    return _directory.single()


def reset_reviewer_directory() -> None:
    _directory.reset()
