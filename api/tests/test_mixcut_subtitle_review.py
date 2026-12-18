"""审片通过后烧录字幕（final 渲染）与审片视频可见边界（ADR-0017 T3）。"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import imageio_ffmpeg
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import blob_exists, make_user, upload_mixcut_video
from sqlalchemy import func, select

from db.session import get_session_factory
from infra import get_queue, get_storage
from modules.mixcut.errors import MixcutOrderState

API = "/api/v1"
STATE_CODE = MixcutOrderState.code

_SMALL_MP4: bytes | None = None


def _small_mp4() -> bytes:
    global _SMALL_MP4
    if _SMALL_MP4 is None:
        with tempfile.TemporaryDirectory(prefix="mixcut-finalize-") as folder:
            path = Path(folder) / "out.mp4"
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
            _SMALL_MP4 = path.read_bytes()
    return _SMALL_MP4


def _put_video(key: str) -> None:
    asyncio.run(get_storage().put(key, _small_mp4(), "video/mp4"))


def _config(subtitle: dict | None) -> dict:
    config: dict = {
        "schemaVersion": 2,
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
    }
    if subtitle is not None:
        config["subtitle"] = subtitle
    return config


AUTO = {"mode": "auto"}
MANUAL = {"mode": "manual", "format": "text", "content": "第一行"}


def _create_order(
    client: TestClient,
    headers: dict[str, str],
    *,
    subtitle: dict | None = AUTO,
    cut_count: int = 1,
    reviewer_id: str = "",
) -> dict:
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"字幕烧录-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]
    asset_ids = [
        upload_mixcut_video(
            client, API, headers, name=f"finalize-{suffix}-{index}.mp4"
        )["id"]
        for index in range(cut_count)
    ]
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": asset_ids,
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    payload: dict = {
        "productId": product_id,
        "config": _config(subtitle),
        "cutCount": cut_count,
    }
    if reviewer_id:
        payload["reviewerId"] = reviewer_id
    created = client.post(f"{API}/mixcut/orders", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()["data"]


async def _mark_pending(
    order_id: str,
    cut_id: str,
    *,
    cues: list[dict] | None,
    temp_key: str,
    version: int = 0,
    edited_by: str = "",
    edited_at: datetime | None = None,
) -> str:
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    render_id = uuid.uuid4().hex
    async with get_session_factory()() as session:
        order = await session.get(MixcutOrder, order_id)
        cut = await session.get(MixcutCut, cut_id)
        assert order is not None and cut is not None
        order.status = "pending_review"
        cut.status = "pending_review"
        cut.subtitle_cues = cues
        cut.subtitle_version = version
        cut.subtitle_edited_by = edited_by
        cut.subtitle_edited_at = edited_at
        session.add(
            MixcutRender(
                id=render_id,
                cut_id=cut_id,
                order_id=order_id,
                attempt=1,
                status="succeeded",
                progress=100,
                temp_key=temp_key,
                duration=1.0,
                error_code="",
                error="",
                library_asset_id="",
                kind="review",
            )
        )
        await session.commit()
    return render_id


async def _add_render(
    order_id: str,
    cut_id: str,
    *,
    attempt: int,
    status: str,
    kind: str = "review",
    temp_key: str = "",
    error: str = "",
    error_code: str = "",
) -> str:
    from modules.mixcut.models import MixcutRender

    render_id = uuid.uuid4().hex
    async with get_session_factory()() as session:
        session.add(
            MixcutRender(
                id=render_id,
                cut_id=cut_id,
                order_id=order_id,
                attempt=attempt,
                status=status,
                progress=100 if status == "succeeded" else 0,
                temp_key=temp_key,
                duration=1.0 if temp_key else None,
                error_code=error_code,
                error=error,
                library_asset_id="",
                kind=kind,
            )
        )
        await session.commit()
    return render_id


async def _set_statuses(
    order_id: str,
    *,
    order_status: str,
    cut_id: str | None = None,
    cut_status: str | None = None,
) -> None:
    from modules.mixcut.models import MixcutCut, MixcutOrder

    async with get_session_factory()() as session:
        order = await session.get(MixcutOrder, order_id)
        assert order is not None
        order.status = order_status
        if cut_id is not None and cut_status is not None:
            cut = await session.get(MixcutCut, cut_id)
            assert cut is not None
            cut.status = cut_status
        await session.commit()


async def _snapshot_cut(cut_id: str) -> dict:
    from modules.mixcut.models import MixcutCut

    async with get_session_factory()() as session:
        cut = await session.get(MixcutCut, cut_id)
        assert cut is not None
        return {
            "status": cut.status,
            "cues": cut.subtitle_cues,
            "version": cut.subtitle_version,
            "edited_by": cut.subtitle_edited_by,
            "edited_at": cut.subtitle_edited_at,
        }


async def _snapshot_order(order_id: str) -> dict:
    from modules.mixcut.models import MixcutOrder

    async with get_session_factory()() as session:
        order = await session.get(MixcutOrder, order_id)
        assert order is not None
        return {"status": order.status, "error": order.error}


async def _render_rows(order_id: str) -> list[dict]:
    from modules.mixcut.models import MixcutRender

    async with get_session_factory()() as session:
        rows = (
            await session.scalars(
                select(MixcutRender)
                .where(MixcutRender.order_id == order_id)
                .order_by(MixcutRender.attempt)
            )
        ).all()
        return [
            {
                "id": row.id,
                "cut_id": row.cut_id,
                "attempt": row.attempt,
                "status": row.status,
                "kind": row.kind,
                "temp_key": row.temp_key,
                "library_asset_id": row.library_asset_id,
                "error_code": row.error_code,
                "error": row.error,
            }
            for row in rows
        ]


async def _render_snapshot(render_id: str) -> dict:
    from modules.mixcut.models import MixcutRender

    async with get_session_factory()() as session:
        row = await session.get(MixcutRender, render_id)
        assert row is not None
        return {
            "status": row.status,
            "kind": row.kind,
            "temp_key": row.temp_key,
            "library_asset_id": row.library_asset_id,
            "error_code": row.error_code,
            "error": row.error,
        }


async def _review_count(cut_id: str) -> int:
    from modules.mixcut.models import MixcutReview

    async with get_session_factory()() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(MixcutReview)
                .where(MixcutReview.cut_id == cut_id)
            )
            or 0
        )


def _library_asset_count() -> int:
    from modules.library.models import LibraryAsset

    async def run() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(select(func.count()).select_from(LibraryAsset))
                or 0
            )

    return asyncio.run(run())


def _library_asset_origin(asset_id: str) -> str | None:
    from modules.library.models import LibraryAsset

    async def run() -> str | None:
        async with get_session_factory()() as session:
            row = await session.get(LibraryAsset, asset_id)
            return None if row is None else str(row.origin)

    return asyncio.run(run())


def _approve(client: TestClient, cut_id: str, headers: dict[str, str]):
    return client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "approve"},
        headers=headers,
    )


def test_approve_auto_with_cues_queues_final_render_instead_of_ingest(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    review_render_id = asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=[{"start": 0.0, "end": 1.0, "text": "第一句"}],
            temp_key=key,
        )
    )
    before_assets = _library_asset_count()

    response = _approve(client, cut_id, reviewer_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "rendering"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "queued"
    render = cut["render"]
    assert render["kind"] == "final"
    assert render["attempt"] == 2
    assert render["status"] == "queued"
    assert render["libraryAssetId"] == ""
    assert _library_asset_count() == before_assets
    assert asyncio.run(_review_count(cut_id)) == 1
    review_render = asyncio.run(_render_snapshot(review_render_id))
    assert review_render["temp_key"] == key
    assert blob_exists(key) is True
    assert f"mixcut.render:{render['id']}" in get_queue()._by_key  # type: ignore[attr-defined]


def test_approve_auto_without_cues_ingests_synchronously(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    review_render_id = asyncio.run(
        _mark_pending(order["id"], cut_id, cues=[], temp_key=key)
    )

    response = _approve(client, cut_id, reviewer_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "completed"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "approved"
    assert cut["render"]["libraryAssetId"]
    rows = asyncio.run(_render_rows(order["id"]))
    assert len(rows) == 1
    assert rows[0]["id"] == review_render_id
    assert rows[0]["temp_key"] == ""
    assert rows[0]["library_asset_id"]
    assert blob_exists(key) is False
    assert _library_asset_origin(str(cut["render"]["libraryAssetId"])) == "mixcut"


def test_approve_auto_with_all_blank_texts_ingests_synchronously(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=[
                {"start": 0.0, "end": 1.0, "text": "   "},
                {"start": 1.0, "end": 2.0, "text": ""},
            ],
            temp_key=key,
        )
    )

    response = _approve(client, cut_id, reviewer_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "completed"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "approved"
    assert cut["render"]["kind"] == "review"
    assert cut["render"]["libraryAssetId"]
    rows = asyncio.run(_render_rows(order["id"]))
    assert len(rows) == 1


def test_approve_legacy_auto_without_cues_ingests_synchronously(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    asyncio.run(_mark_pending(order["id"], cut_id, cues=None, temp_key=key))

    response = _approve(client, cut_id, reviewer_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "completed"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "approved"
    assert cut["render"]["kind"] == "review"
    assert cut["render"]["libraryAssetId"]


def test_approve_manual_subtitle_ingests_synchronously(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, subtitle=MANUAL, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    asyncio.run(_mark_pending(order["id"], cut_id, cues=None, temp_key=key))

    response = _approve(client, cut_id, reviewer_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "completed"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "approved"
    assert cut["render"]["libraryAssetId"]


def test_discard_sibling_keeps_order_rendering_while_other_cut_finalizing(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, cut_count=2, reviewer_id=reviewer["id"])
    cut_a, cut_b = (cut["id"] for cut in order["cuts"])
    key_a = f"mixcut/tmp/sub-review/{cut_a}.mp4"
    key_b = f"mixcut/tmp/sub-review/{cut_b}.mp4"
    _put_video(key_a)
    _put_video(key_b)
    asyncio.run(
        _mark_pending(
            order["id"], cut_a, cues=[{"start": 0.0, "end": 1.0, "text": "A"}], temp_key=key_a
        )
    )
    asyncio.run(
        _mark_pending(
            order["id"], cut_b, cues=[{"start": 0.0, "end": 1.0, "text": "B"}], temp_key=key_b
        )
    )

    approved = _approve(client, cut_a, reviewer_headers)
    assert approved.status_code == 200, approved.text

    rejected = client.post(
        f"{API}/mixcut/cuts/{cut_b}/review",
        json={"decision": "reject", "reason": "不要这条", "onReject": "discard"},
        headers=reviewer_headers,
    )
    assert rejected.status_code == 200, rejected.text
    data = rejected.json()["data"]
    assert data["status"] == "rendering"
    cuts = {item["id"]: item for item in data["cuts"]}
    assert cuts[cut_a]["status"] == "queued"
    assert cuts[cut_b]["status"] == "discarded"
    rows = asyncio.run(_render_rows(order["id"]))
    final_row = next(row for row in rows if row["cut_id"] == cut_a and row["kind"] == "final")
    assert final_row["status"] == "queued"
    assert blob_exists(key_b) is False


def test_approve_all_queues_final_renders_for_auto_cuts(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, cut_count=2, reviewer_id=reviewer["id"])
    cut_ids = [cut["id"] for cut in order["cuts"]]
    for index, cut_id in enumerate(cut_ids):
        key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
        _put_video(key)
        asyncio.run(
            _mark_pending(
                order["id"],
                cut_id,
                cues=[{"start": 0.0, "end": 1.0, "text": f"句{index}"}],
                temp_key=key,
            )
        )

    response = client.post(
        f"{API}/mixcut/orders/{order['id']}/review/approve-all",
        headers=reviewer_headers,
    )

    assert response.status_code == 200, response.text
    results = response.json()["data"]["results"]
    assert len(results) == 2
    assert all(item["ok"] for item in results)
    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert detail["status"] == "rendering"
    for cut_id in cut_ids:
        cut = next(item for item in detail["cuts"] if item["id"] == cut_id)
        assert cut["status"] == "queued"
        render = cut["render"]
        assert render["kind"] == "final"
        assert render["attempt"] == 2
        assert render["status"] == "queued"
        assert render["libraryAssetId"] == ""
        assert f"mixcut.render:{render['id']}" in get_queue()._by_key  # type: ignore[attr-defined]


def test_approve_twice_via_finalizing_cut_conflicts(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=[{"start": 0.0, "end": 1.0, "text": "第一句"}],
            temp_key=key,
        )
    )

    first = _approve(client, cut_id, reviewer_headers)
    assert first.status_code == 200, first.text
    second = _approve(client, cut_id, reviewer_headers)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == STATE_CODE


def test_retry_cut_after_final_failure_queues_final_kind_and_keeps_cues(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    edited_at = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    edited_cues = [
        {"start": 0.0, "end": 1.0, "text": "改过的文本"},
        {"start": 1.0, "end": 2.0, "text": ""},
    ]
    asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=edited_cues,
            temp_key=key,
            version=2,
            edited_by="u_editor",
            edited_at=edited_at,
        )
    )
    asyncio.run(
        _add_render(
            order["id"],
            cut_id,
            attempt=2,
            status="failed",
            kind="final",
            error="烧录字幕失败，请重试",
            error_code="FINALIZE_FAILED",
        )
    )
    asyncio.run(
        _set_statuses(order["id"], order_status="failed", cut_id=cut_id, cut_status="failed")
    )

    response = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "rendering"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "queued"
    assert cut["render"]["kind"] == "final"
    assert cut["render"]["attempt"] == 3
    assert cut["render"]["status"] == "queued"
    rows = asyncio.run(_render_rows(order["id"]))
    assert len(rows) == 3
    assert rows[-1]["kind"] == "final"
    assert rows[-1]["status"] == "queued"
    snapshot = asyncio.run(_snapshot_cut(cut_id))
    assert snapshot["cues"] == edited_cues
    assert snapshot["version"] == 2
    assert snapshot["edited_by"] == "u_editor"
    assert snapshot["edited_at"] is not None
    assert snapshot["edited_at"].replace(tzinfo=UTC) == edited_at


def test_retry_cut_after_review_failure_queues_review_kind(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    asyncio.run(
        _add_render(
            order["id"], cut_id, attempt=1, status="failed", kind="review", error="渲染失败"
        )
    )
    asyncio.run(
        _set_statuses(order["id"], order_status="failed", cut_id=cut_id, cut_status="failed")
    )

    response = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin)

    assert response.status_code == 200, response.text
    cut = next(item for item in response.json()["data"]["cuts"] if item["id"] == cut_id)
    assert cut["render"]["kind"] == "review"
    assert cut["render"]["attempt"] == 2
    assert cut["render"]["status"] == "queued"


def test_remake_clears_subtitle_cues_and_version(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=[{"start": 0.0, "end": 1.0, "text": "改过的文本"}],
            temp_key=key,
            version=2,
            edited_by="u_editor",
            edited_at=datetime(2026, 12, 15, 8, 0, tzinfo=UTC),
        )
    )

    response = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=reviewer_headers,
    )

    assert response.status_code == 200, response.text
    cut = next(
        item for item in response.json()["data"]["cuts"] if item["id"] == cut_id
    )
    assert cut["status"] == "queued"
    assert cut["render"]["kind"] == "review"
    assert cut["render"]["attempt"] == 2
    snapshot = asyncio.run(_snapshot_cut(cut_id))
    assert snapshot["cues"] is None
    assert snapshot["version"] == 0
    assert snapshot["edited_by"] == ""
    assert snapshot["edited_at"] is None
    assert blob_exists(key) is False


def test_cancel_during_finalize_discards_order_and_cuts(client: TestClient) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=[{"start": 0.0, "end": 1.0, "text": "第一句"}],
            temp_key=key,
        )
    )
    approved = _approve(client, cut_id, reviewer_headers)
    assert approved.status_code == 200, approved.text

    cancelled = client.post(f"{API}/mixcut/orders/{order['id']}/cancel", headers=admin)

    assert cancelled.status_code == 200, cancelled.text
    data = cancelled.json()["data"]
    assert data["status"] == "discarded"
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    assert cut["status"] == "discarded"
    rows = asyncio.run(_render_rows(order["id"]))
    final_row = next(row for row in rows if row["kind"] == "final")
    assert final_row["status"] == "discarded"
    assert all(row["temp_key"] == "" for row in rows)
    assert blob_exists(key) is False


def test_reviewer_streams_pending_and_finalizing_cuts(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, cut_count=2, reviewer_id=reviewer["id"])
    cut_a, cut_b = (cut["id"] for cut in order["cuts"])
    key_a = f"mixcut/tmp/sub-review/{cut_a}.mp4"
    key_b = f"mixcut/tmp/sub-review/{cut_b}.mp4"
    _put_video(key_a)
    _put_video(key_b)
    render_a = asyncio.run(
        _mark_pending(
            order["id"], cut_a, cues=[{"start": 0.0, "end": 1.0, "text": "A"}], temp_key=key_a
        )
    )
    render_b = asyncio.run(
        _mark_pending(
            order["id"], cut_b, cues=[{"start": 0.0, "end": 1.0, "text": "B"}], temp_key=key_b
        )
    )
    approved = _approve(client, cut_a, reviewer_headers)
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "rendering"

    cut_video = client.get(f"{API}/mixcut/cuts/{cut_b}/video", headers=reviewer_headers)
    assert cut_video.status_code == 200, cut_video.text
    render_video = client.get(
        f"{API}/mixcut/renders/{render_b}/video", headers=reviewer_headers
    )
    assert render_video.status_code == 200, render_video.text
    # 新口径：能看这张工单的审片人就能看它的每条成片，包括已通过进入烧录的那条。
    assert (
        client.get(
            f"{API}/mixcut/renders/{render_a}/video", headers=reviewer_headers
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{API}/mixcut/cuts/{cut_a}/video", headers=reviewer_headers
        ).status_code
        == 200
    )


def test_reviewer_can_view_approved_cut_in_rerendering_order(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    reviewer, reviewer_headers = make_user(client, admin, ["mixcut:review"])
    order = _create_order(client, admin, reviewer_id=reviewer["id"])
    cut_id = order["cuts"][0]["id"]
    key = f"mixcut/tmp/sub-review/{cut_id}.mp4"
    _put_video(key)
    review_render_id = asyncio.run(
        _mark_pending(
            order["id"],
            cut_id,
            cues=[{"start": 0.0, "end": 1.0, "text": "第一句"}],
            temp_key=key,
        )
    )
    asyncio.run(
        _set_statuses(order["id"], order_status="rendering", cut_id=cut_id, cut_status="approved")
    )

    reviewer_view = client.get(
        f"{API}/mixcut/renders/{review_render_id}/video", headers=reviewer_headers
    )
    assert reviewer_view.status_code == 200, reviewer_view.text
    owner = client.get(
        f"{API}/mixcut/renders/{review_render_id}/video", headers=admin
    )
    assert owner.status_code == 200, owner.text


# --------------------------------------------------------------------------- #
# 临时成片 GC（ADR-0017 T5）：审片/待烧录的 review temp 豁免 24h，最多 7 天
# --------------------------------------------------------------------------- #


async def _seed_gc_render(
    *,
    cut_status: str,
    review_age_hours: float,
    finalizing: bool = False,
) -> tuple[str, str, str, str]:
    """建带 review temp 的订单/cut/render（updated_at 可控）；finalizing 时加最新 final。"""
    from db.base import utcnow
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    order_id = uuid.uuid4().hex
    cut_id = uuid.uuid4().hex
    review_id = uuid.uuid4().hex
    review_key = f"mixcut/tmp/gc-review/{uuid.uuid4().hex}.mp4"
    order_status = {
        "pending_review": "pending_review",
        "approved": "completed",
    }.get(cut_status, "rendering")
    async with get_session_factory()() as session:
        await get_storage().put(review_key, _small_mp4(), "video/mp4")
        session.add(
            MixcutOrder(
                id=order_id,
                title=f"GC-{order_id[:6]}",
                owner_id="u_001",
                reviewer_id="u_001",
                framework_id="",
                product_id="",
                config=_config(AUTO),
                cut_count=1,
                seed="gc-seed",
                status=order_status,
                error="",
                state_version=0,
            )
        )
        session.add(
            MixcutCut(
                id=cut_id,
                order_id=order_id,
                index=0,
                status=cut_status,
                seed="gc-seed:0",
                picks=[],
            )
        )
        review = MixcutRender(
            id=review_id,
            order_id=order_id,
            cut_id=cut_id,
            attempt=1,
            kind="review",
            status="succeeded",
            progress=100,
            temp_key=review_key,
            temp_size_bytes=1024,
            duration=1.0,
            error="",
            error_code="",
            library_asset_id="",
        )
        session.add(review)
        if finalizing:
            session.add(
                MixcutRender(
                    id=uuid.uuid4().hex,
                    order_id=order_id,
                    cut_id=cut_id,
                    attempt=2,
                    kind="final",
                    status="queued",
                    progress=0,
                    temp_key="",
                    duration=None,
                    error="",
                    error_code="",
                    library_asset_id="",
                )
            )
        await session.flush()
        review.updated_at = utcnow() - timedelta(hours=review_age_hours)
        await session.commit()
    return order_id, cut_id, review_id, review_key


def _render_temp_state(render_id: str) -> dict:
    from modules.mixcut.models import MixcutRender

    async def run() -> dict:
        async with get_session_factory()() as session:
            row = await session.get(MixcutRender, render_id)
            assert row is not None
            return {
                "temp_key": row.temp_key,
                "temp_size_bytes": row.temp_size_bytes,
            }

    return asyncio.run(run())


def test_temp_gc_keeps_pending_review_temp_within_review_ttl(
    client: TestClient,
) -> None:
    from modules.mixcut.maintenance import reclaim_temp_renders

    _, _, review_id, key = asyncio.run(
        _seed_gc_render(cut_status="pending_review", review_age_hours=25)
    )

    asyncio.run(reclaim_temp_renders())

    state = _render_temp_state(review_id)
    assert state["temp_key"] == key
    assert state["temp_size_bytes"] == 1024
    assert blob_exists(key) is True


def test_temp_gc_keeps_review_temp_while_finalizing(client: TestClient) -> None:
    from modules.mixcut.maintenance import reclaim_temp_renders

    _, _, review_id, key = asyncio.run(
        _seed_gc_render(
            cut_status="queued", review_age_hours=25, finalizing=True
        )
    )

    asyncio.run(reclaim_temp_renders())

    state = _render_temp_state(review_id)
    assert state["temp_key"] == key
    assert state["temp_size_bytes"] == 1024
    assert blob_exists(key) is True


def test_temp_gc_removes_pending_review_temp_after_review_ttl(
    client: TestClient,
) -> None:
    from modules.mixcut.maintenance import reclaim_temp_renders

    _, _, review_id, key = asyncio.run(
        _seed_gc_render(cut_status="pending_review", review_age_hours=24 * 7 + 1)
    )

    asyncio.run(reclaim_temp_renders())

    state = _render_temp_state(review_id)
    assert state["temp_key"] == ""
    assert state["temp_size_bytes"] == 0
    assert blob_exists(key) is False


def test_temp_gc_removes_approved_cut_temp_after_24h(client: TestClient) -> None:
    from modules.mixcut.maintenance import reclaim_temp_renders

    _, _, review_id, key = asyncio.run(
        _seed_gc_render(cut_status="approved", review_age_hours=25)
    )

    asyncio.run(reclaim_temp_renders())

    state = _render_temp_state(review_id)
    assert state["temp_key"] == ""
    assert state["temp_size_bytes"] == 0
    assert blob_exists(key) is False
