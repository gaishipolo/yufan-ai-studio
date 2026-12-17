"""任务中心/审片 summary：phase 派生、筛选/计数、轻量字段与权限范围。

summary 只读、不装载 cuts/picks/renders/reviews；phase 由 order + cuts + reviews
派生，SQL 过滤与 phaseCounts 共用同一组条件（tab 数字必须等于点进去的条数）。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import make_user

from db.session import get_session_factory
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender, MixcutReview

API = "/api/v1"

SUMMARY_KEYS = {
    "id",
    "title",
    "ownerId",
    "ownerName",
    "reviewerId",
    "reviewerName",
    "status",
    "phase",
    "cutCount",
    "approvedCount",
    "rejectedCount",
    "pendingCount",
    "queuedCount",
    "renderingCount",
    "failedCount",
    "firstApprovedLibraryAssetId",
    "coverUrls",
    "error",
    "latestErrorCode",
    "createdAt",
    "submittedAt",
    "finishedAt",
}

PHASES = (
    "draft",
    "queued",
    "rendering",
    "pending_review",
    "rejected",
    "cancelled",
    "completed",
    "failed",
)


def _insert_order(
    *,
    owner_id: str,
    reviewer_id: str,
    status: str,
    cut_statuses: list[str] = (),
    cut_picks: list[list[dict]] | None = None,
    cut_count: int | None = None,
    title: str | None = None,
    created_at: datetime | None = None,
    error: str = "",
) -> tuple[str, list[str]]:
    """直接落一行工单 + 若干 cut（cut_picks 可选：封面用例需要 picks）。"""
    order_id = uuid.uuid4().hex
    cut_ids = [uuid.uuid4().hex for _ in cut_statuses]

    async def insert() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutOrder(
                    id=order_id,
                    title=title or f"摘要-{order_id[:6]}",
                    owner_id=owner_id,
                    reviewer_id=reviewer_id,
                    framework_id="",
                    product_id="",
                    config={"segments": [], "limits": {"assetMaxUsesPerOrder": 1}},
                    cut_count=cut_count if cut_count is not None else len(cut_statuses),
                    seed="summary-seed",
                    status=status,
                    error=error,
                    state_version=0,
                    **({"created_at": created_at} if created_at else {}),
                )
            )
            for index, cut_status in enumerate(cut_statuses):
                session.add(
                    MixcutCut(
                        id=cut_ids[index],
                        order_id=order_id,
                        index=index,
                        status=cut_status,
                        seed=f"summary-seed:{index}",
                        picks=cut_picks[index] if cut_picks else [],
                    )
                )
            await session.commit()

    asyncio.run(insert())
    return order_id, cut_ids


def _insert_cover_asset(library_asset_id: str, *, has_cover: bool) -> str:
    """插一条混剪素材引用 + 投影（只用于卡片封面测试）。"""
    from modules.mixcut.models import MixcutAsset, MixcutAssetProjection

    reference_id = uuid.uuid4().hex

    async def insert() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutAsset(
                    id=reference_id,
                    library_asset_id=library_asset_id,
                    product_id="prod_cover",
                    folder_id="",
                    category_id=None,
                    created_by="tester",
                )
            )
            session.add(
                MixcutAssetProjection(
                    library_asset_id=library_asset_id,
                    name="封面素材",
                    kind="video",
                    has_cover=has_cover,
                    valid=True,
                    library_state="active",
                )
            )
            await session.commit()

    asyncio.run(insert())
    return reference_id


def _insert_review(
    *, order_id: str, cut_id: str, decision: str = "reject"
) -> None:
    async def insert() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutReview(
                    order_id=order_id,
                    cut_id=cut_id,
                    render_id="",
                    reviewer_id="reviewer",
                    decision=decision,
                    reason="测试",
                )
            )
            await session.commit()

    asyncio.run(insert())


def _insert_render(
    *,
    order_id: str,
    cut_id: str,
    attempt: int = 1,
    status: str = "succeeded",
    library_asset_id: str = "",
    error_code: str = "",
) -> None:
    async def insert() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutRender(
                    order_id=order_id,
                    cut_id=cut_id,
                    attempt=attempt,
                    status=status,
                    progress=100,
                    temp_key="tmp/key.mp4",
                    duration=1.0,
                    error_code=error_code,
                    error="渲染失败" if error_code else "",
                    library_asset_id=library_asset_id,
                )
            )
            await session.commit()

    asyncio.run(insert())


def _get(client: TestClient, headers: dict[str, str], **params: object) -> dict:
    response = client.get(f"{API}/mixcut/orders/summary", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _owner(client: TestClient) -> tuple[dict, dict[str, str]]:
    return make_user(client, admin_headers(client), ["mixcut:order:read"])


def test_task_center_summary_phases_counts_and_fields(client: TestClient) -> None:
    """8 个 phase 各一条：派生正确、计数正确、字段轻量。"""
    owner, owner_h = _owner(client)
    reviewer, _ = _owner(client)

    draft_id, _ = _insert_order(
        owner_id=owner["id"], reviewer_id=reviewer["id"], status="draft", cut_count=2
    )
    queued_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="rendering",
        cut_statuses=["queued", "queued"],
    )
    rendering_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="rendering",
        cut_statuses=["queued", "rendering"],
    )
    pending_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="pending_review",
        cut_statuses=["pending_review"],
    )
    completed_id, completed_cuts = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="completed",
        cut_statuses=["approved"],
    )
    _insert_render(
        order_id=completed_id,
        cut_id=completed_cuts[0],
        status="succeeded",
        library_asset_id="lib_done",
    )
    rejected_id, rejected_cuts = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="discarded",
        cut_statuses=["discarded"],
    )
    _insert_review(order_id=rejected_id, cut_id=rejected_cuts[0])
    cancelled_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="discarded",
        cut_statuses=["discarded"],
    )
    failed_id, failed_cuts = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="failed",
        cut_statuses=["failed"],
    )
    _insert_render(
        order_id=failed_id,
        cut_id=failed_cuts[0],
        status="failed",
        error_code="FFMPEG_FAILED",
    )

    data = _get(client, owner_h, mine=True, pageSize=50)
    assert data["total"] == 8
    items = {item["id"]: item for item in data["items"]}
    expected = {
        draft_id: "draft",
        queued_id: "queued",
        rendering_id: "rendering",
        pending_id: "pending_review",
        completed_id: "completed",
        rejected_id: "rejected",
        cancelled_id: "cancelled",
        failed_id: "failed",
    }
    for order_id, phase in expected.items():
        assert items[order_id]["phase"] == phase, (order_id, items[order_id])

    assert data["phaseCounts"] == {phase: 1 for phase in PHASES}

    # 轻量字段：既不多也不少，绝不带 cuts/config/picks/renders/reviews
    sample = items[queued_id]
    assert set(sample) == SUMMARY_KEYS
    for forbidden in ("cuts", "config", "picks", "renders", "reviews"):
        assert forbidden not in sample

    assert sample["cutCount"] == 2
    assert sample["queuedCount"] == 2
    assert sample["renderingCount"] == 0
    assert sample["ownerName"] == owner["username"]
    assert sample["reviewerName"] == reviewer["username"]

    assert items[rendering_id]["queuedCount"] == 1
    assert items[rendering_id]["renderingCount"] == 1
    assert items[pending_id]["pendingCount"] == 1
    assert items[rejected_id]["rejectedCount"] == 1
    assert items[failed_id]["failedCount"] == 1
    assert items[failed_id]["latestErrorCode"] == "FFMPEG_FAILED"
    assert items[completed_id]["firstApprovedLibraryAssetId"] == "lib_done"
    assert items[completed_id]["approvedCount"] == 1


def test_summary_rejects_status_and_phase_together(client: TestClient) -> None:
    owner, owner_h = _owner(client)

    both = client.get(
        f"{API}/mixcut/orders/summary",
        params={"status": "rendering", "phase": "queued"},
        headers=owner_h,
    )
    assert both.status_code == 400, both.text

    invalid = client.get(
        f"{API}/mixcut/orders/summary", params={"phase": "nope"}, headers=owner_h
    )
    assert invalid.status_code == 422, invalid.text

    # 只传其一是合法的
    assert client.get(
        f"{API}/mixcut/orders/summary",
        params={"phase": "draft"},
        headers=owner_h,
    ).status_code == 200
    assert client.get(
        f"{API}/mixcut/orders/summary",
        params={"status": "draft"},
        headers=owner_h,
    ).status_code == 200


def test_summary_includes_up_to_three_pick_covers(client: TestClient) -> None:
    """summary.coverUrls：取当前页各单 picks 的原片缩略图（最多 3 张），无封面/失效/无引用跳过。"""
    owner, owner_h = _owner(client)
    reviewer, _ = _owner(client)
    suffix_now = suffix()
    lib_ids = [f"lib_cov_{suffix_now}_{i}" for i in range(5)]
    refs = [_insert_cover_asset(lib, has_cover=True) for lib in lib_ids[:4]]
    _insert_cover_asset(lib_ids[4], has_cover=False)

    covered_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="pending_review",
        cut_statuses=["pending_review", "pending_review"],
        cut_picks=[
            [{"assetId": lib_ids[0]}, {"assetId": lib_ids[1]}],
            [{"assetId": lib_ids[2]}, {"assetId": lib_ids[3]}, {"assetId": lib_ids[4]}],
        ],
    )

    data = _get(client, owner_h, mine=True, pageSize=50)
    item = next(i for i in data["items"] if i["id"] == covered_id)
    assert item["coverUrls"] == [
        f"/api/v1/mixcut/assets/{refs[0]}/thumbnail",
        f"/api/v1/mixcut/assets/{refs[1]}/thumbnail",
        f"/api/v1/mixcut/assets/{refs[2]}/thumbnail",
    ]

    no_cover_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="pending_review",
        cut_statuses=["pending_review"],
        cut_picks=[[{"assetId": lib_ids[4]}]],
    )
    data2 = _get(client, owner_h, mine=True, pageSize=50)
    other = next(i for i in data2["items"] if i["id"] == no_cover_id)
    assert other["coverUrls"] == []
    assert item["coverUrls"]
    assert all(u.startswith("/api/v1/mixcut/assets/") for u in item["coverUrls"])


def test_summary_phase_filter_pagination_and_sort(client: TestClient) -> None:
    """phase 过滤在 SQL/分页之前；计数忽略 phase；排序 allowlist 生效。"""
    owner, owner_h = _owner(client)
    stamp = suffix()

    def when(day: int) -> datetime:
        return datetime(2026, 1, day, tzinfo=UTC)

    first, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=owner["id"],
        status="rendering",
        cut_statuses=["queued"],
        title=f"q1-{stamp}",
        created_at=when(1),
    )
    second, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=owner["id"],
        status="rendering",
        cut_statuses=["queued"],
        title=f"q2-{stamp}",
        created_at=when(2),
    )
    third, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=owner["id"],
        status="rendering",
        cut_statuses=["queued"],
        title=f"q3-{stamp}",
        created_at=when(3),
    )
    fourth, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=owner["id"],
        status="rendering",
        cut_statuses=["rendering"],
        title=f"r1-{stamp}",
        created_at=when(4),
    )

    page = _get(client, owner_h, mine=True, phase="queued", pageSize=1)
    assert page["total"] == 3, page
    assert len(page["items"]) == 1
    assert page["items"][0]["id"] == third  # created_at desc
    # 计数忽略当前 phase 过滤（tab 上仍能看到别的阶段）
    assert page["phaseCounts"]["queued"] == 3
    assert page["phaseCounts"]["rendering"] == 1
    assert page["phaseCounts"]["draft"] == 0

    asc = _get(client, owner_h, mine=True, phase="queued", sort="createdAt_asc", pageSize=10)
    assert [item["id"] for item in asc["items"]] == [first, second, third]

    # 旧 status 过滤仍可用（rendering 包含 queued + rendering 两个 phase）
    legacy = _get(client, owner_h, mine=True, status="rendering", pageSize=10)
    assert legacy["total"] == 4
    assert {item["id"] for item in legacy["items"]} == {first, second, third, fourth}

    # 分页第二页
    page2 = _get(client, owner_h, mine=True, phase="queued", page=2, pageSize=2)
    assert page2["total"] == 3
    assert [item["id"] for item in page2["items"]] == [first]


def test_summary_scope_mine_and_reviewer(client: TestClient) -> None:
    admin = admin_headers(client)
    owner_a, headers_a = make_user(client, admin, ["mixcut:order:read"])
    owner_b, headers_b = make_user(client, admin, ["mixcut:order:read"])

    assigned_id, _ = _insert_order(
        owner_id=owner_a["id"],
        reviewer_id=owner_b["id"],
        status="pending_review",
        cut_statuses=["pending_review"],
    )
    own_id, _ = _insert_order(
        owner_id=owner_a["id"],
        reviewer_id=owner_a["id"],
        status="draft",
        cut_statuses=[],
    )

    # A（无 read:any）看自己全部 2 条
    a_all = _get(client, headers_a, pageSize=50)
    assert {item["id"] for item in a_all["items"]} == {assigned_id, own_id}
    assert a_all["phaseCounts"]["pending_review"] == 1
    assert a_all["phaseCounts"]["draft"] == 1

    # B 只看到被指派的那条；mine 后一条都没有
    b_all = _get(client, headers_b, pageSize=50)
    assert {item["id"] for item in b_all["items"]} == {assigned_id}
    b_mine = _get(client, headers_b, mine=True, pageSize=50)
    assert b_mine["total"] == 0

    # A mine=true 仍是自己的 2 条
    a_mine = _get(client, headers_a, mine=True, pageSize=50)
    assert {item["id"] for item in a_mine["items"]} == {assigned_id, own_id}

    # 管理员无 mine 看全部（至少包含这两条）
    admin_all = _get(client, admin, pageSize=100)
    assert {assigned_id, own_id}.issubset(
        {item["id"] for item in admin_all["items"]}
    )


def test_review_summary_scope_and_statuses(client: TestClient) -> None:
    """审片队列：受派 + queued/rendering/pending_review；旧接口语义不变。"""
    admin = admin_headers(client)
    reviewer, reviewer_h = make_user(
        client, admin, ["mixcut:order:read", "mixcut:review"]
    )
    other_reviewer, other_h = make_user(
        client, admin, ["mixcut:order:read", "mixcut:review"]
    )
    owner, _ = _owner(client)

    queued_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="rendering",
        cut_statuses=["queued"],
    )
    rendering_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="rendering",
        cut_statuses=["rendering"],
    )
    pending_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="pending_review",
        cut_statuses=["pending_review"],
    )
    others_pending, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=other_reviewer["id"],
        status="pending_review",
        cut_statuses=["pending_review"],
    )
    completed_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="completed",
        cut_statuses=["approved"],
    )
    failed_id, _ = _insert_order(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        status="failed",
        cut_statuses=["failed"],
    )

    response = client.get(f"{API}/mixcut/review/orders/summary", headers=reviewer_h)
    assert response.status_code == 200, response.text
    items = response.json()["data"]
    by_id = {item["id"]: item for item in items}

    assert set(by_id) == {queued_id, rendering_id, pending_id}
    assert by_id[queued_id]["phase"] == "queued"
    assert by_id[rendering_id]["phase"] == "rendering"
    assert by_id[pending_id]["phase"] == "pending_review"
    for item in items:
        assert set(item) == SUMMARY_KEYS
        assert "cuts" not in item
    assert completed_id not in by_id and failed_id not in by_id

    # 另一位审片人只看到自己的待审单
    other_response = client.get(
        f"{API}/mixcut/review/orders/summary", headers=other_h
    )
    other_items = {item["id"] for item in other_response.json()["data"]}
    assert other_items == {others_pending}

    # 管理员（read:any）能看到所有人的受派队列
    admin_items = {
        item["id"]
        for item in client.get(
            f"{API}/mixcut/review/orders/summary", headers=admin
        ).json()["data"]
    }
    assert {queued_id, rendering_id, pending_id, others_pending}.issubset(admin_items)

    # 旧 /review/orders 保持原语义：只有 pending_review
    legacy = client.get(f"{API}/mixcut/review/orders", headers=reviewer_h)
    legacy_ids = {item["id"] for item in legacy.json()["data"]}
    assert legacy_ids == {pending_id}


def test_summary_unknown_names_and_latest_error(client: TestClient) -> None:
    admin = admin_headers(client)
    failed_id, cuts = _insert_order(
        owner_id=f"ghost_owner_{suffix()}",
        reviewer_id=f"ghost_reviewer_{suffix()}",
        status="failed",
        cut_statuses=["failed"],
    )
    _insert_render(
        order_id=failed_id,
        cut_id=cuts[0],
        status="failed",
        error_code="FFMPEG_TIMEOUT",
    )

    data = _get(client, admin, phase="failed", pageSize=100)
    item = next(row for row in data["items"] if row["id"] == failed_id)
    assert item["ownerName"] == "未知用户"
    assert item["reviewerName"] == "未指派"
    assert item["latestErrorCode"] == "FFMPEG_TIMEOUT"
    assert item["failedCount"] == 1


def test_summary_and_review_summary_permissions(client: TestClient) -> None:
    admin = admin_headers(client)
    _, asset_h = make_user(client, admin, ["mixcut:asset:read"])
    _, order_h = make_user(client, admin, ["mixcut:order:read"])

    assert client.get(f"{API}/mixcut/orders/summary", headers=asset_h).status_code == 403
    assert (
        client.get(f"{API}/mixcut/review/orders/summary", headers=order_h).status_code
        == 403
    )


def test_partial_reject_keeps_main_phase_with_rejected_count(
    client: TestClient,
) -> None:
    """部分驳回不改主 phase：待审/已完成 + rejectedCount 同时成立。"""
    owner, owner_h = _owner(client)

    pending_id, pending_cuts = _insert_order(
        owner_id=owner["id"],
        reviewer_id=owner["id"],
        status="pending_review",
        cut_statuses=["pending_review", "discarded"],
    )
    _insert_review(order_id=pending_id, cut_id=pending_cuts[1])

    completed_id, completed_cuts = _insert_order(
        owner_id=owner["id"],
        reviewer_id=owner["id"],
        status="completed",
        cut_statuses=["approved", "discarded"],
    )
    _insert_review(order_id=completed_id, cut_id=completed_cuts[1])

    data = _get(client, owner_h, mine=True, pageSize=50)
    items = {item["id"]: item for item in data["items"]}

    assert items[pending_id]["phase"] == "pending_review"
    assert items[pending_id]["pendingCount"] == 1
    assert items[pending_id]["rejectedCount"] == 1

    assert items[completed_id]["phase"] == "completed"
    assert items[completed_id]["approvedCount"] == 1
    assert items[completed_id]["rejectedCount"] == 1

    # 主 phase 计数按工单算：两条各归 pending_review / completed
    assert data["phaseCounts"]["pending_review"] == 1
    assert data["phaseCounts"]["completed"] == 1
    assert data["phaseCounts"]["rejected"] == 0
