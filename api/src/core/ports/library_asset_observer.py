"""素材状态变化观察者：让投影方在素材删除/恢复后立刻更新，而不是等巡检。

未注册时静默跳过：投影是派生数据，不能因为没人订阅就阻塞素材删除。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.host import Port


class LibraryAssetObserver(Protocol):
    async def assets_changed(
        self, session: AsyncSession, asset_ids: Sequence[str]
    ) -> None: ...


_observer: Port[LibraryAssetObserver] = Port("library-asset-observer", multi=False)


def register_library_asset_observer(
    impl: LibraryAssetObserver,
) -> LibraryAssetObserver:
    return _observer.provide(impl, owner="modules.mixcut")


def has_library_asset_observer() -> bool:
    return _observer.has()


def reset_library_asset_observer() -> None:
    """仅测试使用。"""
    _observer.reset()


async def notify_assets_changed(
    session: AsyncSession, asset_ids: Sequence[str]
) -> None:
    impl = _observer.single()
    if impl is None or not asset_ids:
        return
    await impl.assets_changed(session, asset_ids)