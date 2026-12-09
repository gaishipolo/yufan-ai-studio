"""取消 vs 在飞渲染：终态栅栏（ADR-0007）。

回退修复（worker 无条件写终态 / cancel 不锁 order）时这些用例应失败：
- 取消后成功终态被丢弃，且本次 temp 被立即删除；
- 取消后失败终态也被丢弃（不写 failed）；
- 渲染先完成时取消返回 409，不改状态、不删成片；
- 正常路径仍写 pending_review / failed。
"""

from __future__ import annotations

import asyncio
import uuid

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import upload_mixcut_video

from infra.queue.base import Job
from modules.mixcut import worker
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

API = "/api/v1"


def _make_submitted_order(
    client: TestClient, headers: dict[str, str]
) -> dict:
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"竞态产品-{suffix}", "sortOrder": 0},
        headers=headers,
    ).json()["data"]
    video = upload_mixcut_video(client, API, headers, name=f"race-{suffix}.mp4")
    client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [video["id"]],
            "categoryId": "cat_front",
            "productId": product["id"],
        },
        headers=headers,
    )
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product["id"],
            "cutCount": 1,
            "submit": True,
            "config": {
                "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
                "limits": {"assetMaxUsesPerOrder": 1},
            },
        },
        headers=headers,
    ).json()["data"]
    return order


async def _snapshot(order_id: str) -> tuple[str, str, str, str]:
    from sqlalchemy import select

    from db.session import get_session_factory

    async with get_session_factory()() as session:
        order = await session.get(MixcutOrder, order_id)
        assert order is not None
        cut = await session.scalar(
            select(MixcutCut).where(MixcutCut.order_id == order_id)
        )
        render = await session.scalar(
            select(MixcutRender).where(MixcutRender.order_id == order_id)
        )
        assert cut is not None and render is not None
        return (
            str(order.status),
            str(cut.status),
            str(render.status),
            str(render.temp_key),
        )


class _FakeStorage:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def delete(self, key: str) -> None:
        self.deleted.append(key)


def test_success_after_cancel_is_discarded_and_temp_deleted(
    client: TestClient, monkeypatch
) -> None:
    headers = admin_headers(client)
    order = _make_submitted_order(client, headers)
    fake_storage = _FakeStorage()
    temp_key = "mixcut/tmp/race/success.mp4"

    async def fake_render(session, render, cut, current_order):
        # 模拟 cancel 在渲染期间先提交：三方都置 discarded。
        from db.session import get_session_factory

        async with get_session_factory()() as other:
            other_render = await other.get(MixcutRender, render.id)
            other_cut = await other.get(MixcutCut, cut.id)
            other_order = await other.get(MixcutOrder, current_order.id)
            assert other_render and other_cut and other_order
            other_render.status = "discarded"
            other_cut.status = "discarded"
            other_order.status = "discarded"
            await other.commit()
        return temp_key, 1.0, 1024

    monkeypatch.setattr(worker, "_render", fake_render)
    monkeypatch.setattr(worker, "get_storage", lambda: fake_storage)

    asyncio.run(
        worker.render_cut(
            Job(name="mixcut.render", payload={"renderId": order["cuts"][0]["render"]["id"]})
        )
    )

    status, cut_status, render_status, stored_key = asyncio.run(_snapshot(order["id"]))
    assert (status, cut_status, render_status) == ("discarded", "discarded", "discarded")
    assert stored_key == ""
    assert fake_storage.deleted == [temp_key], "取消后必须删除本次已上传的临时文件"


def test_failure_after_cancel_is_discarded(client: TestClient, monkeypatch) -> None:
    headers = admin_headers(client)
    order = _make_submitted_order(client, headers)
    fake_storage = _FakeStorage()

    async def fake_render(session, render, cut, current_order):
        from db.session import get_session_factory

        async with get_session_factory()() as other:
            other_render = await other.get(MixcutRender, render.id)
            other_cut = await other.get(MixcutCut, cut.id)
            other_order = await other.get(MixcutOrder, current_order.id)
            assert other_render and other_cut and other_order
            other_render.status = "discarded"
            other_cut.status = "discarded"
            other_order.status = "discarded"
            await other.commit()
        raise RuntimeError("模拟渲染失败")

    monkeypatch.setattr(worker, "_render", fake_render)
    monkeypatch.setattr(worker, "get_storage", lambda: fake_storage)

    asyncio.run(
        worker.render_cut(
            Job(name="mixcut.render", payload={"renderId": order["cuts"][0]["render"]["id"]})
        )
    )

    status, cut_status, render_status, _ = asyncio.run(_snapshot(order["id"]))
    assert (status, cut_status, render_status) == ("discarded", "discarded", "discarded")


def test_cancel_after_render_finished_returns_409(client: TestClient) -> None:
    headers = admin_headers(client)
    order = _make_submitted_order(client, headers)
    order_id = order["id"]
    cut_id = order["cuts"][0]["id"]
    render_id = order["cuts"][0]["render"]["id"]

    async def finish() -> None:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            current_order = await session.get(MixcutOrder, order_id)
            cut = await session.get(MixcutCut, cut_id)
            render = await session.get(MixcutRender, render_id)
            assert current_order and cut and render
            current_order.status = "pending_review"
            cut.status = "pending_review"
            render.status = "succeeded"
            render.temp_key = "mixcut/tmp/race/finished.mp4"
            await session.commit()

    asyncio.run(finish())

    response = client.post(f"{API}/mixcut/orders/{order_id}/cancel", headers=headers)

    assert response.status_code == 409, response.text
    status, cut_status, render_status, temp_key = asyncio.run(_snapshot(order_id))
    assert status == "pending_review"
    assert cut_status == "pending_review"
    assert render_status == "succeeded"
    assert temp_key == "mixcut/tmp/race/finished.mp4"


def test_normal_success_still_reaches_pending_review(
    client: TestClient, monkeypatch
) -> None:
    headers = admin_headers(client)
    order = _make_submitted_order(client, headers)
    fake_storage = _FakeStorage()

    async def fake_render(session, render, cut, current_order):
        return "mixcut/tmp/race/normal.mp4", 1.0, 2048

    monkeypatch.setattr(worker, "_render", fake_render)
    monkeypatch.setattr(worker, "get_storage", lambda: fake_storage)

    asyncio.run(
        worker.render_cut(
            Job(name="mixcut.render", payload={"renderId": order["cuts"][0]["render"]["id"]})
        )
    )

    status, cut_status, render_status, temp_key = asyncio.run(_snapshot(order["id"]))
    assert status == "pending_review"
    assert cut_status == "pending_review"
    assert render_status == "succeeded"
    assert temp_key == "mixcut/tmp/race/normal.mp4"
    assert fake_storage.deleted == []