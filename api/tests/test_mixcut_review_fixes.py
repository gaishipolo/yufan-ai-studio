"""审查修复回归：批次上限、审片人校验、删除守卫、审核历史与恢复。"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user
from library_support import upload_mixcut_video as upload_image
from sqlalchemy import select

API = "/api/v1"


def _add_images(
    client: TestClient, headers: dict[str, str], count: int
) -> tuple[str, list[str]]:
    """建一个产品并把新素材挂进去（v2 起工单必选产品）。返回 (产品 id, 原片 id)。"""
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"混剪产品-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]
    assets = [
        upload_image(
            client,
            API,
            headers,
            name=f"mixcut-fix-{suffix}-{index}.png",
            color=f"#{uuid.uuid4().hex[:6]}",
        )
        for index in range(count)
    ]
    ids = [asset["id"] for asset in assets]
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": ids,
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    return product_id, ids


def _reference_id(client: TestClient, headers: dict[str, str], library_asset_id: str) -> str:
    """剪辑素材的主键是引用 id；原片 id 只在深链里用。"""
    response = client.get(
        f"{API}/mixcut/assets", params={"libraryAssetId": library_asset_id}, headers=headers
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert len(items) == 1, items
    return str(items[0]["id"])


def _auto_config() -> dict[str, object]:
    return {
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
    }


def _mark_pending_review(client: TestClient, order_id: str, cut_ids: list[str]) -> None:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder

    async def run() -> None:
        async with get_session_factory()() as session:
            for cut_id in cut_ids:
                cut = await session.get(MixcutCut, cut_id)
                assert cut is not None
                cut.status = "pending_review"
            order = await session.get(MixcutOrder, order_id)
            assert order is not None
            order.status = "pending_review"
            await session.commit()

    asyncio.run(run())


def test_mixcut_reviewer_must_hold_review_permission(client: TestClient) -> None:
    from library_support import set_visibility

    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    # 候选池按操作者可读性过滤（ADR-0015）：让非 owner 账号也能选到这条素材。
    set_visibility(ids[0], "team")
    _reviewer, reviewer_headers = make_user(client, admin, ["mixcut:order:create"])

    rejected = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "reviewerId": "not-a-reviewer",
        },
        headers=reviewer_headers,
    )
    assert rejected.status_code == 400, rejected.text

    created = client.post(
        f"{API}/mixcut/orders",
        json={"config": _auto_config(), "cutCount": 1, "productId": product},
        headers=reviewer_headers,
    )
    assert created.status_code == 201, created.text


def test_mixcut_framework_blocks_taxonomy_delete(client: TestClient) -> None:
    admin = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    category = client.post(
        f"{API}/mixcut/categories",
        json={"name": f"待删类别-{suffix}", "sortOrder": 90},
        headers=admin,
    ).json()["data"]
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"占用框架-{suffix}",
            "config": {
                "segments": [
                    {"key": "s1", "categoryId": category["id"], "tagIds": []}
                ]
            },
        },
        headers=admin,
    )
    assert framework.status_code == 201, framework.text

    blocked = client.delete(f"{API}/mixcut/categories/{category['id']}", headers=admin)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["details"]["frameworkCount"] == 1

    client.delete(f"{API}/mixcut/frameworks/{framework.json()['data']['id']}", headers=admin)
    removed = client.delete(f"{API}/mixcut/categories/{category['id']}", headers=admin)
    assert removed.status_code == 200, removed.text
    missing = client.delete(f"{API}/mixcut/categories/{category['id']}", headers=admin)
    assert missing.status_code == 404


def test_mixcut_remake_respects_batch_usage_cap(client: TestClient) -> None:
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 3)
    order = client.post(
        f"{API}/mixcut/orders",
        json={"config": _auto_config(), "cutCount": 2, "productId": product},
        headers=admin,
    ).json()["data"]
    cut_ids = [cut["id"] for cut in order["cuts"]]
    _mark_pending_review(client, order["id"], cut_ids)

    remade = client.post(
        f"{API}/mixcut/cuts/{cut_ids[0]}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=admin,
    )
    assert remade.status_code == 200, remade.text
    data = remade.json()["data"]
    used = [pick["assetId"] for cut in data["cuts"] for pick in cut["picks"]]
    assert len(used) == len(set(used)), "重做后整批仍要遵守每素材最多用几次"


def test_mixcut_remake_reads_the_frozen_snapshot(client: TestClient) -> None:
    """重做读下单时冻结的段池：删掉那条引用、素材仍在池里，重做照常能出一片。

    这是「历史工单的候选池是快照」的最小证据：现在连「选到别的素材」都不能断言了
    —— 池子不会因为删引用而变小（这正是 04 要的行为）。
    """
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 2)
    order = client.post(
        f"{API}/mixcut/orders",
        json={"config": _auto_config(), "cutCount": 1, "productId": product},
        headers=admin,
    ).json()["data"]
    cut_id = order["cuts"][0]["id"]
    picked = order["cuts"][0]["picks"][0]["assetId"]
    assert order["segmentCounts"] == [
        {"segmentKey": "s1", "libraryAssetCount": 2}
    ]
    _mark_pending_review(client, order["id"], [cut_id])

    client.delete(f"{API}/mixcut/assets/{_reference_id(client, admin, picked)}", headers=admin)

    async def snapshot_ids() -> set[str]:
        from sqlalchemy import select

        from db.session import get_session_factory
        from modules.mixcut.models import MixcutSegmentPool

        async with get_session_factory()() as session:
            return set(
                await session.scalars(
                    select(MixcutSegmentPool.library_asset_id).where(
                        MixcutSegmentPool.order_id == order["id"]
                    )
                )
            )

    assert picked in asyncio.run(snapshot_ids()), "删引用不能回头改已经冻结的段池"

    remade = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=admin,
    )
    assert remade.status_code == 200, remade.text
    assert remade.json()["data"]["cuts"][0]["picks"][0]["assetId"] in ids


def test_mixcut_review_history_and_counts(client: TestClient) -> None:
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={"config": _auto_config(), "cutCount": 1, "productId": product},
        headers=admin,
    ).json()["data"]
    cut_id = order["cuts"][0]["id"]
    _mark_pending_review(client, order["id"], [cut_id])

    rejected = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "reject", "reason": "不要了", "onReject": "discard"},
        headers=admin,
    )
    assert rejected.status_code == 200, rejected.text

    detail = client.get(f"{API}/mixcut/orders/{order['id']}/review", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["rejectedCount"] == 1
    assert data["pendingCount"] == 0
    assert len(data["reviews"]) == 1
    assert data["reviews"][0]["decision"] == "reject"
    assert data["reviews"][0]["reason"] == "不要了"
    order_detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin)
    cut_out = order_detail.json()["data"]["cuts"][0]
    assert cut_out["reviewDecision"] == "reject"
    assert cut_out["reviewReason"] == "不要了"


def test_mixcut_create_can_submit_and_list_filters(client: TestClient) -> None:
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "title": "直接提交的工单",
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    assert order["status"] == "rendering"
    assert order["cuts"][0]["render"]["attempt"] == 1

    listed = client.get(
        f"{API}/mixcut/orders",
        params={"status": "rendering", "mine": True, "page": 1, "pageSize": 1},
        headers=admin,
    ).json()["data"]
    assert listed["pageSize"] == 1
    assert listed["total"] >= 1
    assert any(item["id"] == order["id"] for item in listed["items"])


def test_mixcut_startup_recovery_fails_interrupted_renders(client: TestClient) -> None:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender
    from modules.mixcut.worker import recover_interrupted_renders

    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    ).json()["data"]
    cut_id = order["cuts"][0]["id"]
    render_id = order["cuts"][0]["render"]["id"]

    async def mark_stale() -> None:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "rendering"
            cut = await session.get(MixcutCut, cut_id)
            assert cut is not None
            cut.status = "rendering"
            current = await session.get(MixcutOrder, order["id"])
            assert current is not None
            current.status = "rendering"
            await session.commit()

    asyncio.run(mark_stale())
    asyncio.run(recover_interrupted_renders())

    recovered = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert recovered["status"] == "failed"
    assert recovered["cuts"][0]["status"] == "failed"
    assert recovered["cuts"][0]["render"]["error"] == "服务重启导致渲染中断，请重试"


def test_mixcut_worker_keeps_order_failed_when_a_sibling_failed(client: TestClient) -> None:
    from infra.queue.base import Job
    from modules.mixcut.worker import render_cut

    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 2)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 2,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    ).json()["data"]
    first, second = order["cuts"]
    asyncio.run(
        render_cut(Job(name="mixcut.render", payload={"renderId": first["render"]["id"]}))
    )

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    async def mark_first_failed() -> None:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, first["render"]["id"])
            assert render is not None
            render.status = "failed"
            render.error = "失败"
            cut = await session.get(MixcutCut, first["id"])
            assert cut is not None
            cut.status = "failed"
            current = await session.get(MixcutOrder, order["id"])
            assert current is not None
            current.status = "failed"
            await session.commit()

    asyncio.run(mark_first_failed())
    asyncio.run(
        render_cut(Job(name="mixcut.render", payload={"renderId": second["render"]["id"]}))
    )

    refreshed = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert refreshed["cuts"][0]["status"] == "failed"
    assert refreshed["cuts"][1]["status"] == "pending_review"
    assert refreshed["status"] == "failed"
    assert refreshed["cuts"][1]["render"]["durationSec"] > 0


def test_mixcut_list_search_uses_projection(client: TestClient) -> None:
    import asyncio

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAssetProjection

    admin = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    alpha = upload_image(
        client,
        API,
        admin,
        name=f"alpha-{suffix}.png",
        color=f"#{uuid.uuid4().hex[:6]}",
    )
    beta = upload_image(
        client,
        API,
        admin,
        name=f"beta-{suffix}.png",
        color=f"#{uuid.uuid4().hex[:6]}",
    )
    nested = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [alpha["id"], beta["id"]], "categoryId": "cat_front"},
        headers=admin,
    )
    assert nested.status_code == 201, nested.text

    matched = client.get(
        f"{API}/mixcut/assets", params={"q": f"alpha-{suffix}"}, headers=admin
    ).json()["data"]
    assert matched["total"] == 1
    assert matched["items"][0]["libraryAssetId"] == alpha["id"]

    empty = client.get(
        f"{API}/mixcut/assets", params={"q": f"no-such-{suffix}"}, headers=admin
    ).json()["data"]
    assert empty["total"] == 0

    async def projection_ids() -> set[str]:
        async with get_session_factory()() as session:
            return set(
                await session.scalars(
                    select(MixcutAssetProjection.library_asset_id).where(
                        MixcutAssetProjection.library_asset_id.in_(
                            [alpha["id"], beta["id"]]
                        )
                    )
                )
            )

    assert asyncio.run(projection_ids()) == {alpha["id"], beta["id"]}


def test_mixcut_reuse_prefill_keeps_product_and_falls_back_reviewer(
    client: TestClient,
) -> None:
    """复用预填交回原产品与配方；「换产品清文件夹」是 05 的复用流程。

    这一条钉住的是「产品在工单上、配方可以跨产品复用」：预填必须带上原产品 id，
    否则前端只能让用户瞎猜。审片人掉权限时回落到操作者本人（既有行为）。
    """
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutOrder

    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 2)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "title": "复用测试",
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
        },
        headers=admin,
    ).json()["data"]
    original_reviewer = order["reviewerId"]

    early = client.get(f"{API}/mixcut/orders/{order['id']}/reuse", headers=admin)
    assert early.status_code == 409, early.text

    non_reviewer, non_reviewer_headers = make_user(
        client, admin, ["mixcut:order:create"]
    )
    forbidden = client.get(
        f"{API}/mixcut/orders/{order['id']}/reuse", headers=non_reviewer_headers
    )
    assert forbidden.status_code == 403, forbidden.text

    async def finish_with_non_reviewer() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutOrder, order["id"])
            assert row is not None
            row.status = "completed"
            row.reviewer_id = non_reviewer["id"]
            await session.commit()

    asyncio.run(finish_with_non_reviewer())
    reused = client.get(f"{API}/mixcut/orders/{order['id']}/reuse", headers=admin)
    assert reused.status_code == 200, reused.text
    data = reused.json()["data"]
    assert data["title"] == "复用测试-再来一单"
    assert data["reviewerId"] == original_reviewer
    assert data["reviewerId"] != non_reviewer["id"]
    assert data["productId"] == product
    assert data["config"]["schemaVersion"] == 2
    assert [segment["key"] for segment in data["config"]["segments"]] == ["s1"]
    assert data["cutCount"] == 1


def test_mixcut_framework_blocks_tag_delete(client: TestClient) -> None:
    admin = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"占用标签-{suffix}", "sortOrder": 90, "categoryId": "cat_front"},
        headers=admin,
    ).json()["data"]
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"标签框架-{suffix}",
            "config": {
                "segments": [
                    {
                        "key": "s1",
                        "categoryId": "cat_front",
                        "tagIds": [tag["id"]],
                    }
                ]
            },
        },
        headers=admin,
    )
    assert framework.status_code == 201, framework.text
    blocked = client.delete(f"{API}/mixcut/tags/{tag['id']}", headers=admin)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["details"]["frameworkCount"] == 1
    client.delete(f"{API}/mixcut/frameworks/{framework.json()['data']['id']}", headers=admin)
    assert client.delete(f"{API}/mixcut/tags/{tag['id']}", headers=admin).status_code == 200


def test_mixcut_framework_recent_usage_and_admin_scope(client: TestClient) -> None:
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    suffix = uuid.uuid4().hex[:8]
    admin_framework = client.post(
        f"{API}/mixcut/frameworks",
        json={"name": f"管理员框架-{suffix}", "config": _auto_config()},
        headers=admin,
    ).json()["data"]
    _owner, user_headers = make_user(
        client,
        admin,
        ["mixcut:framework:read", "mixcut:framework:write"],
    )
    user_framework = client.post(
        f"{API}/mixcut/frameworks",
        json={"name": f"用户框架-{suffix}", "config": _auto_config()},
        headers=user_headers,
    ).json()["data"]

    all_rows = client.get(f"{API}/mixcut/frameworks", headers=admin).json()["data"]
    assert {row["id"] for row in all_rows} >= {
        admin_framework["id"],
        user_framework["id"],
    }
    mine_rows = client.get(
        f"{API}/mixcut/frameworks", params={"mine": True}, headers=admin
    ).json()["data"]
    mine_ids = {row["id"] for row in mine_rows}
    assert admin_framework["id"] in mine_ids
    assert user_framework["id"] not in mine_ids

    client.post(
        f"{API}/mixcut/orders",
        json={
            "frameworkId": admin_framework["id"],
            "cutCount": 1,
            "productId": product,
        },
        headers=admin,
    )
    refreshed = client.get(f"{API}/mixcut/frameworks", headers=admin).json()["data"]
    used = {row["id"]: row["lastUsedAt"] for row in refreshed}
    assert used[admin_framework["id"]]
    assert used[user_framework["id"]] is None


def test_mixcut_render_capacity_per_user(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from library_support import set_visibility

    from core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "mixcut_max_rendering_orders_per_user", 1)
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    # 候选池按操作者可读性过滤（ADR-0015）：让非 owner 账号也能选到这条素材。
    set_visibility(ids[0], "team")
    config = _auto_config()
    _owner, headers = make_user(
        client,
        admin,
        [
            "mixcut:asset:read",
            "mixcut:order:create",
            "mixcut:order:read",
            "mixcut:order:update",
        ],
    )

    first = client.post(
        f"{API}/mixcut/orders",
        json={"config": config, "cutCount": 1, "productId": product, "submit": True},
        headers=headers,
    )
    assert first.status_code == 201, first.text
    second = client.post(
        f"{API}/mixcut/orders",
        json={"config": config, "cutCount": 1, "productId": product},
        headers=headers,
    ).json()["data"]
    busy = client.post(f"{API}/mixcut/orders/{second['id']}/submit", headers=headers)
    assert busy.status_code == 409, busy.text

    client.post(f"{API}/mixcut/orders/{first.json()['data']['id']}/cancel", headers=headers)
    submitted = client.post(f"{API}/mixcut/orders/{second['id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text


def test_mixcut_temp_storage_quota_fails_render(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.config import get_settings
    from infra.queue.base import Job
    from modules.mixcut.worker import render_cut

    settings = get_settings()
    monkeypatch.setattr(settings, "mixcut_temp_storage_limit_mb", 1)
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 2)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 2,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    ).json()["data"]
    first, second = order["cuts"]

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutRender

    async def occupy_quota() -> None:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, first["render"]["id"])
            assert render is not None
            render.status = "succeeded"
            render.temp_key = f"mixcut/tmp/quota/{render.id}.mp4"
            render.temp_size_bytes = 2 * 1024 * 1024
            await session.commit()

    asyncio.run(occupy_quota())
    asyncio.run(render_cut(Job(name="mixcut.render", payload={"renderId": second["render"]["id"]})))

    refreshed = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert refreshed["cuts"][1]["status"] == "failed"
    assert "临时成片占用超限" in refreshed["cuts"][1]["render"]["error"]


def _make_small_video(path) -> None:
    import subprocess

    import imageio_ffmpeg

    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x64:rate=10:duration=0.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_mixcut_approve_failure_keeps_pending_and_retries(client: TestClient) -> None:
    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    ).json()["data"]
    cut = order["cuts"][0]
    key = f"mixcut/tmp/approve-fail/{cut['id']}.mp4"

    async def mark_ready() -> None:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, cut["render"]["id"])
            assert render is not None
            render.status = "succeeded"
            render.temp_key = key
            current_cut = await session.get(MixcutCut, cut["id"])
            assert current_cut is not None
            current_cut.status = "pending_review"
            current_order = await session.get(MixcutOrder, order["id"])
            assert current_order is not None
            current_order.status = "pending_review"
            await session.commit()

    asyncio.run(mark_ready())
    failed = client.post(
        f"{API}/mixcut/cuts/{cut['id']}/review",
        json={"decision": "approve"},
        headers=admin,
    )
    assert failed.status_code == 502, failed.text
    still = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert still["cuts"][0]["status"] == "pending_review"

    async def upload() -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="mixcut-approve-") as folder:
            path = Path(folder) / "out.mp4"
            _make_small_video(path)
            await get_storage().put_file(key, path, "video/mp4")

    asyncio.run(upload())
    approved = client.post(
        f"{API}/mixcut/cuts/{cut['id']}/review",
        json={"decision": "approve"},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "completed"


def test_mixcut_approve_all_reports_ingest_failure(client: TestClient) -> None:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    ).json()["data"]
    cut = order["cuts"][0]

    async def mark_ready() -> None:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, cut["render"]["id"])
            assert render is not None
            render.status = "succeeded"
            render.temp_key = f"mixcut/tmp/approve-all-missing/{cut['id']}.mp4"
            current_cut = await session.get(MixcutCut, cut["id"])
            assert current_cut is not None
            current_cut.status = "pending_review"
            current_order = await session.get(MixcutOrder, order["id"])
            assert current_order is not None
            current_order.status = "pending_review"
            await session.commit()

    asyncio.run(mark_ready())
    result = client.post(
        f"{API}/mixcut/orders/{order['id']}/review/approve-all",
        headers=admin,
    )
    assert result.status_code == 200, result.text
    assert result.json()["data"]["results"][0]["ok"] is False
    still = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert still["cuts"][0]["status"] == "pending_review"


def test_mixcut_asset_detail_endpoint(client: TestClient) -> None:
    admin = admin_headers(client)
    product, ids = _add_images(client, admin, 1)
    reference_id = _reference_id(client, admin, ids[0])
    detail = client.get(f"{API}/mixcut/assets/{reference_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["libraryAssetId"] == ids[0]
    assert detail.json()["data"]["id"] == reference_id
    assert client.get(f"{API}/mixcut/assets/missing", headers=admin).status_code == 404


# --------------------------------------------------------------------------- #
# 失败重试端点：所有者 200、无 update 权限 403、非所有者 403、非 failed 409
# --------------------------------------------------------------------------- #


def _failed_order(client: TestClient, headers: dict[str, str], *, fail: bool = True):
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    product, _ = _add_images(client, headers, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={"config": _auto_config(), "cutCount": 1, "productId": product, "submit": True},
        headers=headers,
    ).json()["data"]
    cut = order["cuts"][0]
    if fail:

        async def mark_failed() -> None:
            async with get_session_factory()() as session:
                render = await session.get(MixcutRender, cut["render"]["id"])
                assert render is not None
                render.status = "failed"
                render.error = "模拟失败"
                current_cut = await session.get(MixcutCut, cut["id"])
                assert current_cut is not None
                current_cut.status = "failed"
                current_order = await session.get(MixcutOrder, order["id"])
                assert current_order is not None
                current_order.status = "failed"
                await session.commit()

        asyncio.run(mark_failed())
    return order["id"], cut["id"]


def test_mixcut_retry_cut_requeues_for_owner(client: TestClient) -> None:
    admin = admin_headers(client)
    order_id, cut_id = _failed_order(client, admin)

    retried = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin)

    assert retried.status_code == 200, retried.text
    data = retried.json()["data"]
    assert data["id"] == order_id
    assert data["status"] == "rendering"
    assert data["cuts"][0]["status"] == "queued"
    assert data["cuts"][0]["render"]["attempt"] == 2, "重试应产生新的 attempt"


def test_mixcut_retry_cut_requires_update_permission(client: TestClient) -> None:
    admin = admin_headers(client)
    _, cut_id = _failed_order(client, admin)
    _owner, limited = make_user(
        client,
        admin,
        ["mixcut:asset:read", "mixcut:order:create", "mixcut:order:read"],
    )

    denied = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=limited)

    assert denied.status_code == 403, denied.text
    assert "mixcut:order:update" in denied.text


def test_mixcut_retry_cut_rejects_non_owner(client: TestClient) -> None:
    admin = admin_headers(client)
    _, cut_id = _failed_order(client, admin)
    _other, headers = make_user(
        client,
        admin,
        [
            "mixcut:asset:read",
            "mixcut:order:create",
            "mixcut:order:read",
            "mixcut:order:update",
        ],
    )

    denied = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=headers)

    assert denied.status_code == 403, denied.text
    assert "没有权限操作这张工单" in denied.text


def test_mixcut_retry_cut_rejects_non_failed(client: TestClient) -> None:
    admin = admin_headers(client)
    _, cut_id = _failed_order(client, admin, fail=False)

    rejected = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin)

    assert rejected.status_code == 409, rejected.text
    assert "只有渲染失败的片子可以重试" in rejected.text


# --------------------------------------------------------------------------- #
# 审片人上下文：只有审片权限也能拿到类别名与生成人显示名（不依赖 asset:read）
# --------------------------------------------------------------------------- #


def _reviewer_with_only_review(client: TestClient, admin: dict[str, str]):
    _user, headers = make_user(
        client, admin, ["mixcut:review", "mixcut:order:read"]
    )
    return _user, headers


def test_review_detail_provides_category_and_owner_names_without_asset_read(
    client: TestClient,
) -> None:
    import asyncio

    from db.session import get_session_factory
    from modules.identity.models import User
    from modules.mixcut.models import MixcutCategory

    admin = admin_headers(client)
    reviewer, reviewer_headers = _reviewer_with_only_review(client, admin)
    product, _ = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "reviewerId": reviewer["id"],
        },
        headers=admin,
    ).json()["data"]

    detail = client.get(f"{API}/mixcut/orders/{order['id']}/review", headers=reviewer_headers)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]

    async def expected_names() -> tuple[str, str]:
        async with get_session_factory()() as session:
            owner = await session.get(User, "u_001")
            category = await session.get(MixcutCategory, "cat_front")
            assert owner is not None and category is not None
            return str(owner.display_name or owner.username), str(category.name)

    owner_name, category_name = asyncio.run(expected_names())
    assert data["order"]["ownerName"] == owner_name
    assert data["order"]["cuts"][0]["picks"][0]["categoryName"] == category_name


def test_review_detail_still_forbidden_without_review_permission(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    product, _ = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={"config": _auto_config(), "cutCount": 1, "productId": product},
        headers=admin,
    ).json()["data"]
    _stranger, headers = make_user(client, admin, ["mixcut:asset:read"])

    denied = client.get(f"{API}/mixcut/orders/{order['id']}/review", headers=headers)

    assert denied.status_code == 403, denied.text


# --------------------------------------------------------------------------- #
# reviewer 播放成片：路由 any-of + 服务层归属/状态/一致性
# --------------------------------------------------------------------------- #


def _ready_review_video(
    client: TestClient, admin: dict[str, str], reviewer_id: str
) -> tuple[dict[str, object], dict[str, object], str]:
    """建一张指派给 reviewer 的 pending_review 工单，并把成片写进临时存储。

    不跑 ffmpeg：这里只验证授权与流式读取；字节内容无需是合法 mp4。
    """
    import tempfile
    from pathlib import Path

    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    product, _ = _add_images(client, admin, 1)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "reviewerId": reviewer_id,
            "submit": True,
        },
        headers=admin,
    )
    assert order.status_code == 201, order.text
    order_data = order.json()["data"]
    cut = order_data["cuts"][0]
    render_id = cut["render"]["id"]
    key = f"mixcut/tmp/test/{render_id}.mp4"

    async def write_and_mark() -> None:
        with tempfile.TemporaryDirectory(prefix="mixcut-review-video-") as folder:
            source = Path(folder) / "out.mp4"
            source.write_bytes(b"\x00\x00\x00\x18ftypmp42reviewer-video")
            await get_storage().put_file(key, source, "video/mp4")
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "succeeded"
            render.progress = 100
            render.temp_key = key
            current_cut = await session.get(MixcutCut, cut["id"])
            assert current_cut is not None
            current_cut.status = "pending_review"
            current_order = await session.get(MixcutOrder, order_data["id"])
            assert current_order is not None
            current_order.status = "pending_review"
            await session.commit()

    asyncio.run(write_and_mark())
    return order_data, cut, key


def _drop_storage(key: str) -> None:
    from infra import get_storage

    asyncio.run(get_storage().delete(key))


def test_review_only_assigned_can_stream_pending_render(client: TestClient) -> None:
    from library_support import make_user

    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    try:
        render = client.get(
            f"{API}/mixcut/renders/{cut['render']['id']}/video",
            headers=reviewer_headers,
        )
        assert render.status_code == 200, render.text
        assert render.headers["content-type"].startswith("video/mp4")
        assert render.content

        cut_video = client.get(
            f"{API}/mixcut/cuts/{cut['id']}/video", headers=reviewer_headers
        )
        assert cut_video.status_code == 200, cut_video.text
        assert cut_video.headers["content-type"].startswith("video/mp4")
    finally:
        _drop_storage(key)


def test_review_only_unassigned_and_read_only_are_denied(client: TestClient) -> None:
    from library_support import make_user

    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    try:
        _other, other_headers = make_user(client, admin, ["mixcut:review"])
        assert (
            client.get(
                f"{API}/mixcut/renders/{cut['render']['id']}/video",
                headers=other_headers,
            ).status_code
            == 403
        )

        _reader, reader_headers = make_user(client, admin, ["mixcut:order:read"])
        assert (
            client.get(
                f"{API}/mixcut/renders/{cut['render']['id']}/video",
                headers=reader_headers,
            ).status_code
            == 403
        )
    finally:
        _drop_storage(key)


def test_owner_admin_and_read_any_can_stream(client: TestClient) -> None:
    from library_support import make_user

    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    _order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    try:
        owner = client.get(
            f"{API}/mixcut/renders/{cut['render']['id']}/video", headers=admin
        )
        assert owner.status_code == 200, owner.text

        _any, any_headers = make_user(client, admin, ["mixcut:order:read:any"])
        any_read = client.get(
            f"{API}/mixcut/renders/{cut['render']['id']}/video", headers=any_headers
        )
        assert any_read.status_code == 200, any_read.text
    finally:
        _drop_storage(key)


def test_render_cut_order_mismatch_returns_404(client: TestClient) -> None:
    import asyncio

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutRender

    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    try:
        product, _ = _add_images(client, admin, 1)
        other = client.post(
            f"{API}/mixcut/orders",
            json={"config": _auto_config(), "cutCount": 1, "productId": product},
            headers=admin,
        ).json()["data"]

        async def break_relation() -> None:
            async with get_session_factory()() as session:
                render = await session.get(MixcutRender, cut["render"]["id"])
                assert render is not None
                render.order_id = other["id"]
                await session.commit()

        asyncio.run(break_relation())
        missing = client.get(
            f"{API}/mixcut/renders/{cut['render']['id']}/video", headers=admin
        )
        assert missing.status_code == 404, missing.text
    finally:
        _drop_storage(key)


def _publish_cut_to_library(
    order: dict[str, object], cut: dict[str, object], temp_key: str
) -> tuple[str, str]:
    """把待审成片模拟成「已通过并入库」：归档文件进存储、资产行 active、临时 key 清空。"""
    import tempfile
    from pathlib import Path

    from library_support import insert_asset

    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    payload = b"\x00\x00\x00\x18ftypmp42approved-video"
    library_key = f"library/blobs/ab/{uuid.uuid4().hex}.mp4"
    with tempfile.TemporaryDirectory(prefix="mixcut-approved-video-") as folder:
        source = Path(folder) / "out.mp4"
        source.write_bytes(payload)
        asyncio.run(get_storage().put_file(library_key, source, "video/mp4"))
    asset_id = insert_asset(
        name="成片.mp4",
        kind="video",
        origin="mixcut",
        mime_type="video/mp4",
        owner_id="u_001",
        state="active",
        storage_key=library_key,
        size_bytes=len(payload),
        duration=1.0,
    )
    render_info = cut["render"]
    assert isinstance(render_info, dict)
    render_id = str(render_info["id"])

    async def finish() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutOrder, order["id"])
            assert row is not None
            row.status = "completed"
            cut_row = await session.get(MixcutCut, cut["id"])
            assert cut_row is not None
            cut_row.status = "approved"
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.library_asset_id = asset_id
            render.temp_key = ""
            await session.commit()

    asyncio.run(finish())
    _drop_storage(temp_key)
    return asset_id, library_key


def test_review_only_assigned_can_replay_approved_cut(client: TestClient) -> None:
    """审核通过后临时文件已清：被指派审片人与管理员仍能在混剪域回看成片。

    成片从资产库存档读，但权限只看混剪任务可见性——不要求资产库读权限。
    """
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    asset_id, library_key = _publish_cut_to_library(order, cut, key)
    try:
        replay = client.get(
            f"{API}/mixcut/cuts/{cut['id']}/video", headers=reviewer_headers
        )
        assert replay.status_code == 200, replay.text
        assert replay.headers["content-type"].startswith("video/mp4")
        assert replay.content.endswith(b"approved-video")

        _any, any_headers = make_user(client, admin, ["mixcut:order:read:any"])
        assert (
            client.get(
                f"{API}/mixcut/cuts/{cut['id']}/video", headers=any_headers
            ).status_code
            == 200
        )
        # 同一个人走资产库入口仍然无权限：混剪域通道没有顺手放开资产库 ACL。
        assert (
            client.get(
                f"{API}/library/assets/{asset_id}/stream", headers=any_headers
            ).status_code
            == 403
        )

        _other, other_headers = make_user(client, admin, ["mixcut:review"])
        assert (
            client.get(
                f"{API}/mixcut/cuts/{cut['id']}/video", headers=other_headers
            ).status_code
            == 403
        )
    finally:
        _drop_storage(library_key)


def test_approved_cut_video_gone_from_library_returns_clear_404(
    client: TestClient,
) -> None:
    """入库成片被删/进回收站：给明确的 404 文案，而非空白或报错。"""
    import asyncio

    from db.session import get_session_factory
    from modules.library.models import LibraryAsset

    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order, cut, key = _ready_review_video(client, admin, reviewer["id"])
    asset_id, library_key = _publish_cut_to_library(order, cut, key)
    try:
        async def trash() -> None:
            async with get_session_factory()() as session:
                row = await session.get(LibraryAsset, asset_id)
                assert row is not None
                row.state = "trash"
                await session.commit()

        asyncio.run(trash())
        gone = client.get(f"{API}/mixcut/cuts/{cut['id']}/video", headers=admin)
        assert gone.status_code == 404, gone.text
        assert "资产库" in gone.json()["message"]
    finally:
        _drop_storage(library_key)
