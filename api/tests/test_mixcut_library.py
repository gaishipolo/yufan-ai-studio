"""混剪成片库：只列能播放的已通过成片，可见性与成片视频通道一致。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user
from test_mixcut_review_fixes import (
    _drop_storage,
    _publish_cut_to_library,
    _ready_review_video,
)

API = "/api/v1"


def _add_approval(
    order_id: str,
    cut_id: str,
    reviewer_id: str,
    duration: float,
    generated_at: datetime | None = None,
) -> None:
    """补一条通过记录并把成片时长 / 生成时间写进 render（列表字段用）。"""
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutRender, MixcutReview

    async def run() -> None:
        async with get_session_factory()() as session:
            review = MixcutReview(
                order_id=order_id,
                cut_id=cut_id,
                reviewer_id=reviewer_id,
                decision="approve",
                reason="",
            )
            if generated_at is not None:
                review.created_at = generated_at
                review.updated_at = generated_at
            session.add(review)
            from sqlalchemy import select

            render = await session.scalar(
                select(MixcutRender)
                .where(
                    MixcutRender.cut_id == cut_id,
                    MixcutRender.status == "succeeded",
                )
                .order_by(MixcutRender.attempt.desc())
                .limit(1)
            )
            assert render is not None
            render.duration = duration
            if generated_at is not None:
                render.created_at = generated_at
                render.updated_at = generated_at
            await session.commit()

    asyncio.run(run())


def _retitle(order_id: str, title: str) -> None:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutOrder

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutOrder, order_id)
            assert row is not None
            row.title = title
            await session.commit()

    asyncio.run(run())


def test_mixcut_library_lists_approved_cuts_for_owner_and_assigned_reviewer(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    asset_id, library_key = _publish_cut_to_library(order, cut, key)
    _add_approval(str(order["id"]), str(cut["id"]), str(reviewer["id"]), 12.5)
    title = f"成片库-{uuid.uuid4().hex[:8]}"
    _retitle(str(order["id"]), title)
    try:
        for headers in (admin, reviewer_headers):
            listed = client.get(
                f"{API}/mixcut/library/cuts",
                params={"keyword": title},
                headers=headers,
            )
            assert listed.status_code == 200, listed.text
            data = listed.json()["data"]
            assert data["total"] == 1
            item = data["items"][0]
            assert item["cutId"] == cut["id"]
            assert item["orderId"] == order["id"]
            assert item["orderTitle"] == title
            assert item["cutIndex"] == 0
            assert item["generatedAt"] is not None
            assert item["durationSec"] == 12.5
            assert "sizeBytes" in item
            assert "coverUrl" in item
            # 列出来的每条一定能播
            video = client.get(
                f"{API}/mixcut/cuts/{cut['id']}/video", headers=headers
            )
            assert video.status_code == 200, video.text

        # 全局工单读权限能看全部
        _any, any_headers = make_user(client, admin, ["mixcut:order:read:any"])
        assert client.get(
            f"{API}/mixcut/library/cuts",
            params={"keyword": title},
            headers=any_headers,
        ).json()["data"]["total"] == 1

        # 只有 order:read 的无关用户看不到
        _other, other_headers = make_user(client, admin, ["mixcut:order:read"])
        assert client.get(
            f"{API}/mixcut/library/cuts",
            params={"keyword": title},
            headers=other_headers,
        ).json()["data"]["total"] == 0

        # 关键词按工单名过滤
        none = client.get(
            f"{API}/mixcut/library/cuts",
            params={"keyword": "不存在的工单名-" + uuid.uuid4().hex},
            headers=admin,
        )
        assert none.json()["data"]["total"] == 0
    finally:
        _drop_storage(library_key)


def test_mixcut_library_excludes_assigned_reviewer_without_review_permission(
    client: TestClient,
) -> None:
    """被指派但已没有 mixcut:review：列表不列、播放 403（与 _require_video_access 同口径）。"""
    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    asset_id, library_key = _publish_cut_to_library(order, cut, key)
    _assigned, assigned_headers = make_user(client, admin, ["mixcut:order:read"])
    title = f"成片库-{uuid.uuid4().hex[:8]}"
    _retitle(str(order["id"]), title)
    try:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutOrder

        async def assign() -> None:
            async with get_session_factory()() as session:
                row = await session.get(MixcutOrder, order["id"])
                assert row is not None
                row.reviewer_id = _assigned["id"]
                await session.commit()

        asyncio.run(assign())
        listed = client.get(
            f"{API}/mixcut/library/cuts",
            params={"keyword": title},
            headers=assigned_headers,
        )
        assert listed.status_code == 200, listed.text
        assert listed.json()["data"]["total"] == 0
        video = client.get(
            f"{API}/mixcut/cuts/{cut['id']}/video", headers=assigned_headers
        )
        assert video.status_code == 403, video.text
    finally:
        _drop_storage(library_key)


def test_mixcut_library_hides_cut_when_archive_asset_trashed(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    asset_id, library_key = _publish_cut_to_library(order, cut, key)
    title = f"成片库-{uuid.uuid4().hex[:8]}"
    _retitle(str(order["id"]), title)
    try:
        from db.session import get_session_factory
        from modules.library.models import LibraryAsset

        async def trash() -> None:
            async with get_session_factory()() as session:
                row = await session.get(LibraryAsset, asset_id)
                assert row is not None
                row.state = "trash"
                await session.commit()

        asyncio.run(trash())
        listed = client.get(
            f"{API}/mixcut/library/cuts",
            params={"keyword": title},
            headers=admin,
        )
        assert listed.status_code == 200, listed.text
        assert listed.json()["data"]["total"] == 0
        assert listed.json()["data"]["items"] == []
    finally:
        _drop_storage(library_key)


def test_mixcut_library_filters_by_product_and_date_and_sorts(
    client: TestClient,
) -> None:
    """产品 / 通过日期筛选与多字段排序；产品筛选项不受当前筛选影响。"""
    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    prefix = f"成片库筛选-{uuid.uuid4().hex[:8]}"

    order1, cut1, key1 = _ready_review_video(client, admin, reviewer["id"])
    _asset1, library1 = _publish_cut_to_library(order1, cut1, key1)
    _add_approval(
        str(order1["id"]),
        str(cut1["id"]),
        str(reviewer["id"]),
        10.0,
        datetime(2026, 12, 1, 4, 0, tzinfo=UTC),
    )
    _retitle(str(order1["id"]), f"{prefix}-A")

    order2, cut2, key2 = _ready_review_video(client, admin, reviewer["id"])
    _asset2, library2 = _publish_cut_to_library(order2, cut2, key2)
    _add_approval(
        str(order2["id"]),
        str(cut2["id"]),
        str(reviewer["id"]),
        20.0,
        datetime(2026, 12, 10, 4, 0, tzinfo=UTC),
    )
    _retitle(str(order2["id"]), f"{prefix}-B")

    try:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutOrder

        async def product_of(order_id: str) -> str:
            async with get_session_factory()() as session:
                row = await session.get(MixcutOrder, order_id)
                assert row is not None
                return row.product_id

        product1 = asyncio.run(product_of(str(order1["id"])))
        product2 = asyncio.run(product_of(str(order2["id"])))
        assert product1 != product2

        def fetch(**params: object) -> dict:
            response = client.get(
                f"{API}/mixcut/library/cuts",
                params={"keyword": prefix, **params},
                headers=admin,
            )
            assert response.status_code == 200, response.text
            return response.json()["data"]

        both = fetch()
        assert both["total"] == 2
        assert {item["cutId"] for item in both["items"]} == {
            cut1["id"],
            cut2["id"],
        }
        assert {item["productId"] for item in both["items"]} == {
            product1,
            product2,
        }
        assert all(item["productName"] for item in both["items"])

        # 按产品筛选：只剩该产品，但产品下拉仍给出两个产品
        only1 = fetch(productId=product1)
        assert only1["total"] == 1
        assert only1["items"][0]["cutId"] == cut1["id"]
        assert only1["items"][0]["productId"] == product1
        assert {item["id"] for item in only1["products"]} >= {product1, product2}

        # 通过日期：12-05 ~ 12-11 只命中第二条；结束日当天包含在内
        by_date = fetch(
            dateFrom="2026-12-05T00:00:00Z", dateTo="2026-12-11T00:00:00Z"
        )
        assert by_date["total"] == 1
        assert by_date["items"][0]["cutId"] == cut2["id"]
        on_end = fetch(
            dateFrom="2026-12-10T00:00:00Z", dateTo="2026-12-11T00:00:00Z"
        )
        assert on_end["total"] == 1
        assert on_end["items"][0]["cutId"] == cut2["id"]

        # 排序：最新通过 / 最早通过 / 时长升降序 / 大小降序
        assert [
            item["cutId"] for item in fetch(sort="generatedAt_desc")["items"]
        ] == [cut2["id"], cut1["id"]]
        assert [
            item["cutId"] for item in fetch(sort="generatedAt_asc")["items"]
        ] == [cut1["id"], cut2["id"]]
        assert [
            item["cutId"] for item in fetch(sort="duration_desc")["items"]
        ] == [cut2["id"], cut1["id"]]
        assert [
            item["cutId"] for item in fetch(sort="duration_asc")["items"]
        ] == [cut1["id"], cut2["id"]]
        assert fetch(sort="size_desc")["total"] == 2
    finally:
        _drop_storage(library1)
        _drop_storage(library2)

