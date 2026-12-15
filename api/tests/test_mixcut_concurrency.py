"""混剪并发控制（T2 容量 / T3 重复审片）：**只在 PostgreSQL 上跑**。

为什么不在 SQLite 上跑并发：SQLite 的 `SELECT ... FOR UPDATE` 是空操作
（见 `service.py::_lock_projection_rows` 的注释），并发语义只由 PG 提供。
SQLite 只保留顺序回归：
- 容量上限的顺序行为在 `test_mixcut_review_fixes.py`；
- 同一剪辑第二次审片在 `test_mixcut_state_guards.py`。

运行方式（专用库，串行；**不要** `-n auto`，多个 worker 会共享同一库互相 reset）：
```
TEST_DATABASE_URL=postgresql+asyncpg://yufan:<pwd>@127.0.0.1:5433/mixcut_fullchain_test \
  .venv/Scripts/python.exe -m pytest -q tests/test_mixcut_concurrency.py
```

回退修复就会失败：
- 去掉 `_assert_render_capacity` 的 owner 锁 → 50 并发出现 >2 个成功；
- 去掉 `review_cut` 的 cut 行锁 → 两个并发审批都能通过、`mixcut_reviews` 出现 2 行。
"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import uuid
from pathlib import Path

import imageio_ffmpeg
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import upload_mixcut_video
from sqlalchemy import func, select

from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import AppError

API = "/api/v1"

pytestmark = pytest.mark.skipif(
    get_settings().is_sqlite,
    reason="FOR UPDATE 仅在 PostgreSQL 生效；SQLite 只做顺序回归",
)

ADMIN = CurrentUser(
    id="u_001", name="admin", roles=("admin",), permissions=frozenset({"*"})
)
#: 第二个审片人：没有通配权限，靠 `mixcut:order:read:any` 读别人的单。
SECOND_REVIEWER = CurrentUser(
    id="u_reviewer_2",
    name="reviewer2",
    roles=("reviewer",),
    permissions=frozenset({"mixcut:review", "mixcut:order:read:any"}),
)


# --------------------------------------------------------------- 造数据的小工具


def _cap(monkeypatch: pytest.MonkeyPatch, value: int) -> None:
    """改服务每次现读的那个设置单例。"""
    monkeypatch.setattr(get_settings(), "mixcut_max_rendering_orders_per_user", value)


def _disable_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """本模块按 50 单/轮造数据，超过 mixcut.api 的 120/min 基线；限流不是本测试对象。"""
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)


def _product_with_clip(client: TestClient, headers: dict[str, str]) -> str:
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"并发产品-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = str(product.json()["data"]["id"])
    video = upload_mixcut_video(client, API, headers, name=f"conc-{suffix}.mp4")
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


def _draft_orders(
    client: TestClient, headers: dict[str, str], product_id: str, count: int
) -> list[str]:
    ids: list[str] = []
    for index in range(count):
        created = client.post(
            f"{API}/mixcut/orders",
            json={
                "title": f"并发-{index}",
                "config": {
                    "segments": [
                        {"key": "s1", "categoryId": "cat_front", "tagIds": []}
                    ],
                    "limits": {"assetMaxUsesPerOrder": 1},
                },
                "cutCount": 1,
                "productId": product_id,
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        ids.append(str(created.json()["data"]["id"]))
    return ids


def _submitted_order_with_rendered_cut(
    client: TestClient, headers: dict[str, str]
) -> tuple[str, str]:
    """一张已提交的工单 + 一条「渲染成功、待审」的剪辑（真实小 mp4 落到本地存储）。"""
    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    product_id = _product_with_clip(client, headers)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": {
                "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
                "limits": {"assetMaxUsesPerOrder": 1},
            },
            "cutCount": 1,
            "productId": product_id,
            "submit": True,
        },
        headers=headers,
    )
    assert order.status_code == 201, order.text
    data = order.json()["data"]
    cut = data["cuts"][0]
    render_id = cut["render"]["id"]

    async def mark_rendered() -> None:
        with tempfile.TemporaryDirectory(prefix="mixcut-conc-") as folder:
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
            await get_storage().put_file(
                f"mixcut/tmp/conc/{render_id}.mp4", output, "video/mp4"
            )
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "succeeded"
            render.progress = 100
            render.temp_key = f"mixcut/tmp/conc/{render_id}.mp4"
            current_cut = await session.get(MixcutCut, cut["id"])
            assert current_cut is not None
            current_cut.status = "pending_review"
            current_order = await session.get(MixcutOrder, data["id"])
            assert current_order is not None
            current_order.status = "pending_review"
            await session.commit()

    asyncio.run(mark_rendered())
    return str(data["id"]), str(cut["id"])


def _statuses(order_ids: list[str]) -> dict[str, str]:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutOrder

    async def run() -> dict[str, str]:
        async with get_session_factory()() as session:
            rows = (
                await session.execute(
                    select(MixcutOrder.id, MixcutOrder.status).where(
                        MixcutOrder.id.in_(order_ids)
                    )
                )
            ).all()
            return {str(order_id): str(status) for order_id, status in rows}

    return asyncio.run(run())


def _review_count(cut_id: str) -> int:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutReview

    async def run() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count())
                    .select_from(MixcutReview)
                    .where(MixcutReview.cut_id == cut_id)
                )
                or 0
            )

    return asyncio.run(run())


def _cut_status(cut_id: str) -> str:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut

    async def run() -> str:
        async with get_session_factory()() as session:
            row = await session.get(MixcutCut, cut_id)
            assert row is not None
            return str(row.status)

    return asyncio.run(run())


# --------------------------------------------------------------- 并发执行器


async def _submit_one(order_id: str) -> str:
    from db.session import get_session_factory
    from modules.mixcut.orders import MixcutOrderService

    async with get_session_factory()() as session:
        service = MixcutOrderService(session)
        try:
            await service.submit(ADMIN, order_id)
            return "ok"
        except AppError as exc:
            await session.rollback()
            if exc.http_status == 409 and exc.code == 40998:  # MixcutRenderBusy
                return "busy"
            return f"error:{exc.code}"
        except BaseException:
            await session.rollback()
            raise


async def _gather_submits(order_ids: list[str]) -> list[str]:
    return list(
        await asyncio.wait_for(
            asyncio.gather(*(_submit_one(order_id) for order_id in order_ids)),
            timeout=30,
        )
    )


async def _review_one(actor: CurrentUser, cut_id: str) -> str:
    from db.session import get_session_factory
    from modules.mixcut.orders import MixcutOrderService

    async with get_session_factory()() as session:
        service = MixcutOrderService(session)
        try:
            await service.review_cut(
                actor, cut_id, decision="approve", reason="", on_reject=None
            )
            return "ok"
        except AppError as exc:
            await session.rollback()
            if exc.http_status == 409 and exc.code == 40996:  # MixcutOrderState
                return "state"
            return f"error:{exc.code}"
        except BaseException:
            await session.rollback()
            raise


# --------------------------------------------------------------- T2：容量


def test_50_concurrent_submits_never_oversell(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """50 个并发提交、上限 2：每轮恰好 2 成功、48 个 409*8，DB 恰好 2 单 rendering。

    重复 3 轮，避免偶然；每轮结束后取消这 2 单，让下一轮从 0 在途开始。
    """
    admin = admin_headers(client)
    _disable_rate_limit(monkeypatch)
    _cap(monkeypatch, 2)
    product_id = _product_with_clip(client, admin)

    for round_no in range(1, 4):
        ids = _draft_orders(client, admin, product_id, 50)
        results = asyncio.run(_gather_submits(ids))
        ok = results.count("ok")
        busy = results.count("busy")
        assert ok == 2, f"第 {round_no} 轮超卖/少卖：ok={ok} 结果分布={_tally(results)}"
        assert busy == 48, f"第 {round_no} 轮 409 数不对：结果分布={_tally(results)}"
        statuses = _statuses(ids)
        rendering = [order_id for order_id, status in statuses.items() if status == "rendering"]
        assert len(rendering) == 2, (
            f"第 {round_no} 轮 DB 里 rendering 单数不是 2：{_tally(list(statuses.values()))}"
        )
        # 清场：把这 2 单取消（rendering 可取消），下一轮重新从 0 在途开始。
        for order_id in rendering:
            cancelled = client.post(
                f"{API}/mixcut/orders/{order_id}/cancel", headers=admin
            )
            assert cancelled.status_code == 200, cancelled.text


def _tally(values: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return counts


def test_unlimited_capacity_lets_all_concurrent_submits_through(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """上限 0 = 不限：锁不能误杀合法提交（10 并发全部成功）。"""
    admin = admin_headers(client)
    _disable_rate_limit(monkeypatch)
    _cap(monkeypatch, 0)
    product_id = _product_with_clip(client, admin)

    ids = _draft_orders(client, admin, product_id, 10)
    results = asyncio.run(_gather_submits(ids))
    assert results.count("ok") == 10, f"不限流时不该被拒：{_tally(results)}"
    statuses = _statuses(ids)
    assert list(statuses.values()).count("rendering") == 10


# --------------------------------------------------------------- T3：重复审片


def test_two_concurrent_reviews_of_same_cut_only_one_wins(client: TestClient) -> None:
    """两个审片人并发通过同一条剪辑：一个 200、一个 409；review 行恰好 1。"""
    admin = admin_headers(client)
    order_id, cut_id = _submitted_order_with_rendered_cut(client, admin)

    async def run() -> list[str]:
        return list(
            await asyncio.wait_for(
                asyncio.gather(
                    _review_one(ADMIN, cut_id),
                    _review_one(SECOND_REVIEWER, cut_id),
                ),
                timeout=30,
            )
        )

    results = asyncio.run(run())
    assert sorted(results) == ["ok", "state"], f"并发审片结果异常：{_tally(results)}"
    assert _review_count(cut_id) == 1, "同一条剪辑被审了不止一次"
    assert _cut_status(cut_id) == "approved"
    detail = client.get(f"{API}/mixcut/orders/{order_id}/review", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert len(data["reviews"]) == 1
    assert data["approvedCount"] == 1


# --------------------------------------------------------------- T8：字幕编辑 / 烧录分支并发


def _prepare_subtitle_cut(order_id: str, cut_id: str, *, auto: bool) -> None:
    """给待审 cut 写入两条识别文本；auto=True 时把工单字幕配置改为自动字幕。"""
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder

    async def run() -> None:
        async with get_session_factory()() as session:
            order = await session.get(MixcutOrder, order_id)
            cut = await session.get(MixcutCut, cut_id)
            assert order is not None and cut is not None
            if auto:
                config = dict(order.config)
                config["subtitle"] = {"mode": "auto"}
                order.config = config
            cut.subtitle_cues = [
                {"start": 0.0, "end": 1.5, "text": "第一句"},
                {"start": 1.5, "end": 3.0, "text": "第二句"},
            ]
            cut.subtitle_version = 0
            await session.commit()

    asyncio.run(run())


async def _edit_subtitle_one(
    actor: CurrentUser,
    cut_id: str,
    *,
    expected_version: int,
    texts: list[str],
) -> str:
    from db.session import get_session_factory
    from modules.mixcut.orders import MixcutOrderService

    async with get_session_factory()() as session:
        service = MixcutOrderService(session)
        try:
            await service.update_cut_subtitle(
                actor, cut_id, expected_version=expected_version, texts=texts
            )
            return "ok"
        except AppError as exc:
            await session.rollback()
            if exc.http_status == 409 and exc.code == 40996:  # MixcutOrderState
                return "state"
            return f"error:{exc.code}"
        except BaseException:
            await session.rollback()
            raise


def _subtitle_snapshot(cut_id: str) -> tuple[int, list[dict], str]:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut

    async def run() -> tuple[int, list[dict], str]:
        async with get_session_factory()() as session:
            cut = await session.get(MixcutCut, cut_id)
            assert cut is not None
            return (
                int(cut.subtitle_version),
                list(cut.subtitle_cues or []),
                str(cut.subtitle_edited_by),
            )

    return asyncio.run(run())


def _renders_for_cut(cut_id: str) -> list[dict]:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutRender

    async def run() -> list[dict]:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutRender)
                    .where(MixcutRender.cut_id == cut_id)
                    .order_by(MixcutRender.attempt)
                )
            ).all()
            return [
                {
                    "attempt": row.attempt,
                    "kind": row.kind,
                    "status": row.status,
                    "temp_key": row.temp_key,
                }
                for row in rows
            ]

    return asyncio.run(run())


def test_concurrent_subtitle_edit_versions_only_one_wins(client: TestClient) -> None:
    """两个并发 PATCH 同 expectedVersion：一个成功、一个 409；version 只 +1。"""
    admin = admin_headers(client)
    order_id, cut_id = _submitted_order_with_rendered_cut(client, admin)
    _prepare_subtitle_cut(order_id, cut_id, auto=False)

    async def run() -> list[str]:
        return list(
            await asyncio.wait_for(
                asyncio.gather(
                    _edit_subtitle_one(
                        ADMIN,
                        cut_id,
                        expected_version=0,
                        texts=["并发A1", "并发A2"],
                    ),
                    _edit_subtitle_one(
                        SECOND_REVIEWER,
                        cut_id,
                        expected_version=0,
                        texts=["并发B1", "并发B2"],
                    ),
                ),
                timeout=30,
            )
        )

    results = asyncio.run(run())
    assert sorted(results) == ["ok", "state"], f"并发字幕编辑结果异常：{_tally(results)}"
    version, cues, edited_by = _subtitle_snapshot(cut_id)
    assert version == 1
    assert [str(cue.get("text")) for cue in cues] in (
        ["并发A1", "并发A2"],
        ["并发B1", "并发B2"],
    )
    assert edited_by in {"u_001", "u_reviewer_2"}


def test_concurrent_approve_auto_with_cues_queues_one_final_render(
    client: TestClient,
) -> None:
    """auto + 有识别文本的 cut 并发通过：一个成功、一个 409；只建一条 final render。"""
    admin = admin_headers(client)
    order_id, cut_id = _submitted_order_with_rendered_cut(client, admin)
    _prepare_subtitle_cut(order_id, cut_id, auto=True)

    async def run() -> list[str]:
        return list(
            await asyncio.wait_for(
                asyncio.gather(
                    _review_one(ADMIN, cut_id),
                    _review_one(SECOND_REVIEWER, cut_id),
                ),
                timeout=30,
            )
        )

    results = asyncio.run(run())
    assert sorted(results) == ["ok", "state"], f"并发审片结果异常：{_tally(results)}"
    assert _review_count(cut_id) == 1
    assert _cut_status(cut_id) == "queued"
    renders = _renders_for_cut(cut_id)
    assert [(r["attempt"], r["kind"], r["status"]) for r in renders] == [
        (1, "review", "succeeded"),
        (2, "final", "queued"),
    ]
    assert renders[0]["temp_key"], "审片 temp 必须保留给 final 渲染"
    detail = client.get(f"{API}/mixcut/orders/{order_id}/review", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert len(data["reviews"]) == 1
