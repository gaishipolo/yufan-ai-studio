"""混剪状态守卫矩阵（T1）：非法状态跳跃逐个端点必须 409。

本文件覆盖两层：
- 端点级守卫：submit / update_draft / cancel / retry_cut / review_cut / reuse 在
  错误前置状态下返回 409 `MixcutOrderState`（码 40996），合法路径不受影响；
- 「审核全部」：工单不在 `pending_review` 时必须 409，而不是 200 空结果。
  回退 `orders.py::approve_all` 的状态守卫后，`test_approve_all_illegal_order_status`
  会重新变红（返回 200）—— 这是本修复的回归锚点。

「不能直接写 status」也在这里守卫：请求模型与 OpenAPI 请求体都不允许出现
`status` 字段，状态只能由业务动作推进。
"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

import imageio_ffmpeg
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import upload_mixcut_video
from sqlalchemy import select

API = "/api/v1"
#: MixcutOrderState：409 * 100 + slot 9 * 10 + seq 6
STATE_CODE = 40996
#: MixcutRenderNotReady：40997（证明 review_cut 越过了状态守卫、卡在渲染检查）
NOT_READY_CODE = 40997


def _auto_config() -> dict[str, object]:
    return {
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
    }


def _product_with_clip(client: TestClient, headers: dict[str, str]) -> str:
    """一个产品 + 一条视频素材：状态矩阵里每张工单都复用这一份。"""
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"状态守卫-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]
    video = upload_mixcut_video(client, API, headers, name=f"state-{suffix}.mp4")
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [video["id"]],
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    return product_id


def _create_order(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    *,
    submit: bool = False,
) -> dict[str, Any]:
    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product_id,
            "submit": submit,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["data"]


def _set_statuses(order_id: str, *, order: str, cut: str | None = None) -> None:
    """测试捷径：直接改库摆前置状态（与 `test_mixcut_review_fixes.py` 同一手法）。

    这里不经过任何产品端点，正是为了构造「正常操作路径到不了」的组合。
    """
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutOrder, order_id)
            assert row is not None
            row.status = order
            if cut is not None:
                cuts = (
                    await session.scalars(
                        select(MixcutCut).where(MixcutCut.order_id == order_id)
                    )
                ).all()
                assert cuts
                for item in cuts:
                    item.status = cut
            await session.commit()

    asyncio.run(run())


def _assert_state_conflict(response: Any) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["code"] == STATE_CODE, response.text


def _mark_rendered(order_id: str, cut_id: str, render_id: str) -> None:
    """把一条剪辑做成「真的渲染成功、待审」：真实小 mp4 落到本地存储。"""
    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    async def run() -> None:
        with tempfile.TemporaryDirectory(prefix="mixcut-guard-") as folder:
            output = Path(folder) / "out.mp4"
            await asyncio.to_thread(
                subprocess.run,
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
                    str(output),
                ],
                check=True,
                capture_output=True,
            )
            key = f"mixcut/tmp/guard/{render_id}.mp4"
            await get_storage().put_file(key, output, "video/mp4")
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "succeeded"
            render.progress = 100
            render.temp_key = key
            cut = await session.get(MixcutCut, cut_id)
            assert cut is not None
            cut.status = "pending_review"
            order = await session.get(MixcutOrder, order_id)
            assert order is not None
            order.status = "pending_review"
            await session.commit()

    asyncio.run(run())


@pytest.mark.parametrize(
    "status",
    ["rendering", "pending_review", "failed", "completed", "discarded"],
)
def test_submit_requires_draft(client: TestClient, status: str) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    _set_statuses(order["id"], order=status)

    response = client.post(f"{API}/mixcut/orders/{order['id']}/submit", headers=admin)
    _assert_state_conflict(response)


@pytest.mark.parametrize("status", ["rendering", "pending_review", "completed"])
def test_update_draft_requires_draft(client: TestClient, status: str) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    _set_statuses(order["id"], order=status)

    response = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"title": "改个名"},
        headers=admin,
    )
    _assert_state_conflict(response)


def test_cancel_state_matrix(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)

    draft = _create_order(client, admin, product_id)
    cancelled = client.post(f"{API}/mixcut/orders/{draft['id']}/cancel", headers=admin)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "discarded"

    for status in ("pending_review", "failed", "completed", "discarded"):
        order = _create_order(client, admin, product_id)
        _set_statuses(order["id"], order=status)
        blocked = client.post(f"{API}/mixcut/orders/{order['id']}/cancel", headers=admin)
        _assert_state_conflict(blocked)


def test_retry_cut_requires_failed(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    cut_id = order["cuts"][0]["id"]

    # 草稿单的片子是 queued：不是 failed，重试必须 409。
    blocked = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin)
    _assert_state_conflict(blocked)

    # 合法路径：failed 的片子可以重试，状态回到 rendering。
    _set_statuses(order["id"], order="failed", cut="failed")
    retried = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin)
    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["status"] == "rendering"


def test_review_cut_requires_pending_review_cut(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    cut_id = order["cuts"][0]["id"]

    # 片子还是 queued：审片必须 409 状态不允许。
    blocked = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "approve"},
        headers=admin,
    )
    _assert_state_conflict(blocked)

    # 状态对了但没有成功的渲染：越过状态守卫后应停在「没有成片」的 40997，
    # 而不是回到 40996 —— 这证明守卫顺序没有被改动。
    _set_statuses(order["id"], order="pending_review", cut="pending_review")
    not_ready = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "approve"},
        headers=admin,
    )
    assert not_ready.status_code == 409, not_ready.text
    assert not_ready.json()["code"] == NOT_READY_CODE, not_ready.text


@pytest.mark.parametrize("status", ["draft", "rendering", "pending_review"])
def test_reuse_requires_finished_order(client: TestClient, status: str) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    _set_statuses(order["id"], order=status)

    blocked = client.get(f"{API}/mixcut/orders/{order['id']}/reuse", headers=admin)
    _assert_state_conflict(blocked)


def test_reuse_allows_completed_order(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    _set_statuses(order["id"], order="completed", cut="approved")

    reuse = client.get(f"{API}/mixcut/orders/{order['id']}/reuse", headers=admin)
    assert reuse.status_code == 200, reuse.text
    assert reuse.json()["data"]["cutCount"] == order["cutCount"]


@pytest.mark.parametrize(
    "status",
    ["draft", "rendering", "failed", "completed", "discarded"],
)
def test_approve_all_illegal_order_status(client: TestClient, status: str) -> None:
    """非 `pending_review` 工单批量通过必须 409。

    修复前这里返回 200（空结果或把 pending 的片子直接放过），是本任务的核心
    red 用例：回退 `approve_all` 的状态守卫后它会再次变红。
    """
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    # 故意让片子处于待审：这正是守卫缺失时「批量通过」唯一还干活的场景。
    _set_statuses(order["id"], order=status, cut="pending_review")

    response = client.post(
        f"{API}/mixcut/orders/{order['id']}/review/approve-all", headers=admin
    )
    _assert_state_conflict(response)
    # 守卫失败不能留下副作用：工单状态原样不动。
    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=admin).json()["data"]
    assert detail["status"] == status


def test_approve_all_keeps_pending_review_legal(client: TestClient) -> None:
    """合法路径不变：`pending_review` 工单没有待审片子时仍是 200 + 空结果。"""
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id)
    _set_statuses(order["id"], order="pending_review")

    response = client.post(
        f"{API}/mixcut/orders/{order['id']}/review/approve-all", headers=admin
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["results"] == []


def test_status_is_not_writable_via_requests(client: TestClient) -> None:
    """状态只能由业务动作推进：请求模型与 OpenAPI 请求体都没有 `status` 字段。"""
    from modules.mixcut.schema import MixcutOrderIn, MixcutOrderPatchIn, MixcutReviewIn

    for model in (MixcutOrderIn, MixcutOrderPatchIn, MixcutReviewIn):
        assert "status" not in model.model_fields, f"{model.__name__} 不应接受 status"

    paths = client.get("/openapi.json").json()
    components = paths["components"]["schemas"]
    checked: list[str] = []
    for path, methods in paths["paths"].items():
        if not path.startswith(f"{API}/mixcut/"):
            continue
        for method, operation in methods.items():
            if method not in {"post", "put", "patch"}:
                continue
            body = operation.get("requestBody")
            if not body:
                continue
            schema = body["content"]["application/json"]["schema"]
            name = schema.get("$ref", "").rsplit("/", 1)[-1]
            if not name:
                continue
            properties = components.get(name, {}).get("properties", {})
            assert "status" not in properties, f"{method.upper()} {path} 不允许写 status"
            checked.append(f"{method.upper()} {path}")
    assert checked, "应至少检查到一个 mixcut 写接口的请求体"


def test_review_cut_twice_second_time_conflicts(client: TestClient) -> None:
    """SQLite 顺序回归（并发语义在 `test_mixcut_concurrency.py`，PG-only）。

    同一剪辑第一次通过后状态变 `approved`，第二次必须 409 且不产生第二条 review。
    """
    admin = admin_headers(client)
    product_id = _product_with_clip(client, admin)
    order = _create_order(client, admin, product_id, submit=True)
    cut = order["cuts"][0]
    _mark_rendered(order["id"], cut["id"], cut["render"]["id"])

    first = client.post(
        f"{API}/mixcut/cuts/{cut['id']}/review",
        json={"decision": "approve"},
        headers=admin,
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["cuts"][0]["status"] == "approved"

    second = client.post(
        f"{API}/mixcut/cuts/{cut['id']}/review",
        json={"decision": "approve"},
        headers=admin,
    )
    _assert_state_conflict(second)

    detail = client.get(f"{API}/mixcut/orders/{order['id']}/review", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert len(data["reviews"]) == 1, "同一条剪辑只允许一条审片记录"
    assert data["approvedCount"] == 1


def test_preview_seed_is_length_bounded() -> None:
    """previewSeed 落库到 String(40) 的 seed 列；超长必须在入口 422，而不是 PG 500。"""
    from pydantic import ValidationError

    from modules.mixcut.schema import MixcutEstimateIn, MixcutOrderIn

    base = {
        "productId": "p1",
        "config": {
            "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}]
        },
        "cutCount": 1,
    }
    for model in (MixcutEstimateIn, MixcutOrderIn):
        ok = model.model_validate({**base, "previewSeed": "a" * 32})
        assert ok.preview_seed == "a" * 32
        with pytest.raises(ValidationError):
            model.model_validate({**base, "previewSeed": "a" * 33})
