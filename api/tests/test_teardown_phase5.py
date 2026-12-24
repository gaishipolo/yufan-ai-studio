"""Phase 5：批量归类、搜索排序摘要、任意范围洞察、导出与任务进度。"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import uuid
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import delete, select

from db.session import get_session_factory
from infra import get_storage
from modules.teardown.batches import TeardownBatchesService
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.exports import SHEET_NAMES
from modules.teardown.models import (
    TeardownAgentInsight,
    TeardownAgentMessage,
    TeardownAgentThread,
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownCompetitor,
    TeardownExport,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownProduct,
    TeardownReport,
    TeardownReportOriginal,
)
from modules.teardown.search import refresh_item_search_text_from_db


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _new_id() -> str:
    return uuid.uuid4().hex


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            for model in (
                TeardownAgentInsight,
                TeardownAgentMessage,
                TeardownAgentThread,
                TeardownExport,
                TeardownBatchEvent,
                TeardownBatchItem,
                TeardownBatch,
                TeardownReportOriginal,
                TeardownMetricSnapshot,
            ):
                await session.execute(delete(model))
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.title.like("p5-%"))
                )
            )
            if item_ids:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
                await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(item_ids)))
            await session.execute(delete(TeardownProduct).where(TeardownProduct.name.like("p5-%")))
            await session.execute(
                delete(TeardownCompetitor).where(TeardownCompetitor.name.like("p5-%"))
            )
            await session.commit()

    _run(run())


@pytest.fixture(autouse=True)
def _clean_phase5():
    _wipe()
    yield
    _wipe()


def _add_product(name: str = "p5-产品") -> str:
    pid = "p5p" + uuid.uuid4().hex[:16]

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(TeardownProduct(id=pid, name=name + pid[-4:], note=""))
            await session.commit()

    _run(run())
    return pid


def _add_competitor(name: str = "p5-竞品", status: str = "active") -> str:
    cid = "p5c" + uuid.uuid4().hex[:16]

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownCompetitor(
                    id=cid,
                    name=name + cid[-4:],
                    status=status,
                    shop_account="",
                    douyin_url="",
                    note="",
                )
            )
            await session.commit()

    _run(run())
    return cid


def _add_item(
    item_id: str,
    title: str,
    *,
    yyt_video_id: str = "",
    product_id: str | None = None,
    source_meta: dict[str, Any] | None = None,
    duration: float = 9.0,
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title=title,
                    duration_sec=duration,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                    product_id=product_id,
                    yyt_video_id=yyt_video_id,
                    source_meta=source_meta or {},
                )
            )
            await session.commit()

    _run(run())


def _add_report(
    item_id: str,
    *,
    report_id: str | None = None,
    status: str = "succeeded",
    result: dict[str, Any] | None = None,
    template_name: str = "p5-模板",
) -> str:
    rid = report_id or _new_id()

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=rid,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name=template_name,
                    template_snapshot=builtin_template_spec(),
                    template_digest="d" * 12,
                    status=status,
                    stage="done" if status == "succeeded" else "visual",
                    progress_pct=100 if status == "succeeded" else 30,
                    shots_done=1,
                    shots_total=1,
                    error_message="拆解失败" if status == "failed" else "",
                    result=result if result is not None else {"shots": []},
                    warnings=["warning-1"] if status == "succeeded" else [],
                )
            )
            await session.commit()

    _run(run())
    return rid


def _sample_result() -> dict[str, Any]:
    return {
        "transcript_language": "zh",
        "translated": False,
        "shots": [
            {
                "index": 1,
                "start_sec": 0.0,
                "end_sec": 3.0,
                "segment_index": 1,
                "transcript_zh": "这款去屑洗发水真的很好用",
                "transcript_original": "",
                "on_screen_text": ["限时特惠"],
                "proven_selling_points": "洗完不痒",
                "function_tags": [{"tag_id": "t1", "name": "痛点开场"}],
                "fields": {"shot_hook": "先抛痛点"},
                "elements": {"主体": "妈妈", "场景": "浴室"},
            },
            {
                "index": 2,
                "start_sec": 3.0,
                "end_sec": 6.0,
                "segment_index": 2,
                "transcript_zh": "现在下单只要九十九",
                "transcript_original": "",
                "on_screen_text": [],
                "proven_selling_points": "",
                "function_tags": [{"tag_id": "t2", "name": "产品展示"}],
                "fields": {},
            },
        ],
        "structure_segments": [
            {
                "index": 1,
                "start_sec": 0.0,
                "end_sec": 3.0,
                "tag_id": "t1",
                "label": "痛点开场",
                "stage": "opening",
            },
            {
                "index": 2,
                "start_sec": 3.0,
                "end_sec": 6.0,
                "tag_id": "t2",
                "label": "产品展示",
                "stage": "middle",
            },
            {
                "index": 3,
                "start_sec": 6.0,
                "end_sec": 9.0,
                "tag_id": "t3",
                "label": "行动号召",
                "stage": "ending",
            },
        ],
        "video_fields": [
            {"key": "selling", "label": "核心卖点", "value": "防脱去屑", "badge": "manual"}
        ],
        "video_tags": [{"group_id": "g-form", "tags": [{"name": "口播"}]}],
        "warnings": ["warning-1"],
    }


# ---------------------------------------------------------------- 5.1 批量归类
def test_batch_classify_success_conflict_and_validation(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    pid = _add_product()
    cid = _add_competitor()
    archived = _add_competitor("p5-归档", status="archived")
    ids = [_new_id(), _new_id(), _new_id()]
    for idx, item_id in enumerate(ids):
        _add_item(item_id, f"p5-归类-{idx}")
    _add_report(ids[0], result=_sample_result())

    ok = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={
            "items": [{"itemId": i, "revision": 1} for i in ids],
            "productId": pid,
            "ownershipKind": "competitor",
            "competitorId": cid,
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["updated"] == 3

    listed = client.get(api + "/teardown/creative/items", headers=headers)
    assert listed.status_code == 200
    by_id = {row["id"]: row for row in listed.json()["data"]}
    for item_id in ids:
        row = by_id[item_id]
        assert row["productId"] == pid
        assert row["ownershipKind"] == "competitor"
        assert row["competitorId"] == cid
        assert row["revision"] == 2

    # 冲突整批不保存：第二条 revision 过时
    conflict = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={
            "items": [
                {"itemId": ids[0], "revision": 2},
                {"itemId": ids[1], "revision": 1},
            ],
            "productId": None,
            "ownershipKind": "self",
        },
    )
    assert conflict.status_code == 409, conflict.text
    listed = client.get(api + "/teardown/creative/items", headers=headers).json()["data"]
    by_id = {row["id"]: row for row in listed}
    assert by_id[ids[0]]["productId"] == pid
    assert by_id[ids[0]]["ownershipKind"] == "competitor"
    assert by_id[ids[0]]["revision"] == 2

    # 重复 id / 归档竞品 / 空列表 / 超 200 条
    dup = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={
            "items": [
                {"itemId": ids[0], "revision": 2},
                {"itemId": ids[0], "revision": 2},
            ],
            "ownershipKind": "self",
        },
    )
    assert dup.status_code == 400
    bad_comp = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={
            "items": [{"itemId": ids[0], "revision": 2}],
            "ownershipKind": "competitor",
            "competitorId": archived,
        },
    )
    assert bad_comp.status_code == 400
    empty = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={"items": [], "ownershipKind": "self"},
    )
    assert empty.status_code == 422
    too_many = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={
            "items": [{"itemId": f"x{i}", "revision": 1} for i in range(201)],
            "ownershipKind": "self",
        },
    )
    assert too_many.status_code == 422

    # 单条归类也带乐观锁
    stale = client.put(
        api + f"/teardown/creative/items/{ids[0]}/classification",
        headers=headers,
        json={"productId": None, "ownershipKind": "self", "revision": 1},
    )
    assert stale.status_code == 409
    fresh = client.put(
        api + f"/teardown/creative/items/{ids[0]}/classification",
        headers=headers,
        json={"productId": None, "ownershipKind": "self", "revision": 2},
    )
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["data"]["revision"] == 3
    assert fresh.json()["data"]["ownershipKind"] == "self"

    # 报告结果不受归类影响
    rep = client.get(api + f"/teardown/creative/items/{ids[0]}", headers=headers)
    assert rep.json()["data"]["productId"] is None


def test_rerun_inherits_batch_classification(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    pid = _add_product()
    item_id = _new_id()
    _add_item(item_id, "p5-重拆继承")
    rid = _add_report(item_id, result=_sample_result())
    batch_id = _new_id()

    async def setup() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownBatch(
                    id=batch_id,
                    name="p5-重拆批次",
                    source="detail",
                    status="completed",
                    created_by="tester",
                    plan={"period": "12-01~12-07"},
                    source_rows=1,
                    item_count=1,
                )
            )
            session.add(
                TeardownBatchItem(
                    batch_id=batch_id,
                    video_id="700001",
                    title="p5-重拆继承",
                    state="completed",
                    item_id=item_id,
                    report_id=rid,
                    record={"fields": {}},
                )
            )
            await session.commit()

    _run(setup())
    upd = client.put(
        api + "/teardown/creative/items/classification/batch",
        headers=headers,
        json={
            "items": [{"itemId": item_id, "revision": 1}],
            "productId": pid,
            "ownershipKind": "self",
        },
    )
    assert upd.status_code == 200, upd.text

    async def rerun() -> str:
        async with get_session_factory()() as session:
            from core.context import CurrentUser

            actor = CurrentUser(id="tester", name="tester", roles=(), permissions=frozenset({"*"}))
            out = await TeardownBatchesService(session).rerun(batch_id, actor, "builtin")
            return out.id

    new_batch_id = _run(rerun())
    assert new_batch_id != batch_id

    async def check() -> tuple[str, str]:
        async with get_session_factory()() as session:
            bi = await session.scalar(
                select(TeardownBatchItem).where(TeardownBatchItem.batch_id == new_batch_id)
            )
            item = await session.get(TeardownItem, item_id)
            assert bi is not None and item is not None
            return bi.item_id, (item.product_id or "")

    new_item_id, product_id = _run(check())
    assert new_item_id == item_id
    assert product_id == pid


# ---------------------------------------------------------------- 5.3 搜索 / 筛选 / 排序 / 摘要
def test_creative_search_manual_metrics_and_summary(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    a = _new_id()
    b = _new_id()
    c = _new_id()
    _add_item(a, "p5-标题海盐洗发水", duration=10.0)
    _add_item(b, "p5-视频乙", yyt_video_id="700123", duration=6.0)
    _add_item(c, "p5-视频丙", duration=12.0)
    rid = _add_report(b, result=_sample_result())
    _add_report(a, result={"shots": []})

    async def refresh() -> None:
        async with get_session_factory()() as session:
            for item_id in (a, b, c):
                item = await session.get(TeardownItem, item_id)
                assert item is not None
                await refresh_item_search_text_from_db(session, item)
            await session.commit()
            session.add(
                TeardownMetricSnapshot(
                    id=_new_id(),
                    source="excel",
                    batch_id="",
                    video_id="700123",
                    title="p5-投放",
                    period_start="2026-12-01",
                    period_end="2026-12-07",
                    row_no=1,
                    fields={"消耗": "100"},
                    metrics={"cost": 100, "pay": 250},
                    excluded="",
                )
            )
            await session.commit()

    _run(refresh())

    all_rows = client.get(api + "/teardown/creative/items", headers=headers).json()["data"]
    mine = {row["id"]: row for row in all_rows if row["title"].startswith("p5-")}
    row_b = mine[b]
    assert row_b["openingPattern"] == "痛点开场 → 产品展示"
    assert row_b["wordCount"] == len("这款去屑洗发水真的很好用现在下单只要九十九")
    assert row_b["rhythmAvgSec"] == 3.0
    assert row_b["rhythmLabel"] == "偏快"
    assert row_b["manualEdited"] is False
    assert row_b["cost"] == 100.0
    assert row_b["roi"] == 2.5

    by_title = client.get(
        api + "/teardown/creative/items", headers=headers, params={"q": "海盐"}
    ).json()["data"]
    assert a in {r["id"] for r in by_title}
    assert b not in {r["id"] for r in by_title}

    by_video_id = client.get(
        api + "/teardown/creative/items", headers=headers, params={"q": "700123"}
    ).json()["data"]
    assert b in {r["id"] for r in by_video_id}

    by_line = client.get(
        api + "/teardown/creative/items", headers=headers, params={"q": "去屑洗发水"}
    ).json()["data"]
    assert b in {r["id"] for r in by_line}
    assert a not in {r["id"] for r in by_line}

    # LIKE 通配符按字面匹配
    wildcard = client.get(
        api + "/teardown/creative/items", headers=headers, params={"q": "%"}
    ).json()["data"]
    assert b not in {r["id"] for r in wildcard}

    # 报告存在未恢复的人工修订 → 已人工修改
    async def add_original() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReportOriginal(
                    id=_new_id(),
                    report_id=rid,
                    kind="video_field",
                    target_key="selling",
                    value="旧值",
                    badge="",
                )
            )
            await session.commit()

    _run(add_original())
    rows = client.get(api + "/teardown/creative/items", headers=headers).json()["data"]
    row_b = next(r for r in rows if r["id"] == b)
    assert row_b["manualEdited"] is True


# ---------------------------------------------------------------- 5.4 任意范围洞察
def test_insight_thread_item_scope(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    a = _new_id()
    b = _new_id()
    c = _new_id()
    _add_item(a, "p5-洞察甲")
    _add_item(b, "p5-洞察乙")
    _add_item(c, "p5-洞察丙未拆")
    _add_report(a, result=_sample_result())
    _add_report(b, result=_sample_result())

    created = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"itemIds": [b, a]},
    )
    assert created.status_code == 200, created.text
    thread = created.json()["data"]
    assert thread["scopeItemIds"] == [b, a]
    assert thread["scopeProductId"] == ""
    tid = thread["id"]

    detail = client.get(api + f"/teardown/insights/threads/{tid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["scopeItemIds"] == [b, a]

    listed = client.get(api + "/teardown/insights/threads", headers=headers).json()["data"]
    assert any(t["id"] == tid and t["scopeItemIds"] == [b, a] for t in listed)

    mixed = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"itemIds": [a], "productId": "p1"},
    )
    assert mixed.status_code == 400
    no_report = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"itemIds": [c]},
    )
    assert no_report.status_code == 400
    missing = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"itemIds": [_new_id()]},
    )
    assert missing.status_code == 400
    dup = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"itemIds": [a, a]},
    )
    assert dup.status_code == 400
    too_many = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"itemIds": [f"id{i}" for i in range(31)]},
    )
    assert too_many.status_code == 422

    # 旧的筛选范围模式仍可用（不传 itemIds）
    by_filter = client.post(
        api + "/teardown/insights/threads",
        headers=headers,
        json={"ownershipKind": ""},
    )
    assert by_filter.status_code == 200, by_filter.text
    assert by_filter.json()["data"]["scopeItemIds"] == []


# ---------------------------------------------------------------- 5.5 导出
def test_export_report_batch_xlsx_and_jsonl(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    item_id = _new_id()
    _add_item(
        item_id,
        "p5-导出视频",
        yyt_video_id="700999",
        source_meta={"contentSha256": "c" * 64, "videoId": "700999"},
    )
    rid = _add_report(item_id, result=_sample_result())
    batch_id = _new_id()
    batch_item_id = _new_id()

    async def setup() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownBatch(
                    id=batch_id,
                    name="p5-导出批次",
                    source="excel",
                    status="completed",
                    created_by="tester",
                    plan={"period": "2026-12-01~2026-12-07"},
                    source_rows=2,
                    item_count=1,
                    source_sha256="b" * 64,
                    raw_key="teardown/metric-imports/p5/source.xlsx",
                    file_name="p5-原表.xlsx",
                )
            )
            session.add(
                TeardownBatchItem(
                    id=batch_item_id,
                    batch_id=batch_id,
                    video_id="700999",
                    title="p5-导出视频",
                    state="completed",
                    item_id=item_id,
                    report_id=rid,
                    attempts=1,
                    total_attempts=2,
                    record={
                        "video_id": "700999",
                        "source_sheet": "工作表1",
                        "row_no": 3,
                        "fields": {"视频id": "700999", "视频名称": "p5-导出视频", "消耗": "100"},
                    },
                )
            )
            session.add(
                TeardownMetricSnapshot(
                    id=_new_id(),
                    source="excel",
                    batch_id=batch_id,
                    video_id="700999",
                    title="p5-导出视频",
                    period_start="2026-12-01",
                    period_end="2026-12-07",
                    row_no=3,
                    source_sheet="工作表1",
                    fields={"视频id": "700999", "视频名称": "p5-导出视频", "消耗": "100"},
                    metrics={"cost": 100, "pay": 250},
                    excluded="",
                )
            )
            session.add(
                TeardownMetricSnapshot(
                    id=_new_id(),
                    source="excel",
                    batch_id=batch_id,
                    video_id="700998",
                    title="p5-无消耗行",
                    period_start="2026-12-01",
                    period_end="2026-12-07",
                    row_no=4,
                    source_sheet="工作表1",
                    fields={"视频id": "700998", "消耗": "0"},
                    metrics={"cost": 0},
                    excluded="无正消耗",
                )
            )
            await session.commit()

    _run(setup())

    resp = client.get(api + f"/teardown/reports/{rid}/export.xlsx", headers=headers)
    assert resp.status_code == 200, resp.text
    assert "spreadsheetml" in resp.headers["content-type"]
    assert "attachment" in resp.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(resp.content))
    assert wb.sheetnames == list(SHEET_NAMES)
    src_text = "\n".join(
        " | ".join("" if c is None else str(c) for c in row)
        for row in wb[SHEET_NAMES[0]].iter_rows(values_only=True)
    )
    assert "teardown/metric-imports/p5/source.xlsx" in src_text
    assert "b" * 64 in src_text
    assert "p5-导出批次" in src_text
    assert "无正消耗" in src_text
    detail_text = "\n".join(
        " | ".join("" if c is None else str(c) for c in row)
        for row in wb[SHEET_NAMES[1]].iter_rows(values_only=True)
    )
    assert "p5-导出视频" in detail_text
    assert "防脱去屑" in detail_text
    assert "c" * 64 in detail_text
    shot_text = "\n".join(
        " | ".join("" if c is None else str(c) for c in row)
        for row in wb[SHEET_NAMES[2]].iter_rows(values_only=True)
    )
    assert "这款去屑洗发水真的很好用" in shot_text
    assert "痛点开场" in shot_text
    rule_text = "\n".join(
        " | ".join("" if c is None else str(c) for c in row)
        for row in wb[SHEET_NAMES[3]].iter_rows(values_only=True)
    )
    assert "p5-模板" in rule_text
    assert "warning-1" in rule_text

    batch_resp = client.get(api + f"/teardown/batches/{batch_id}/report.xlsx", headers=headers)
    assert batch_resp.status_code == 200, batch_resp.text
    wb2 = load_workbook(io.BytesIO(batch_resp.content))
    assert wb2.sheetnames == list(SHEET_NAMES)
    assert "p5-导出视频" in "\n".join(
        str(c) for row in wb2[SHEET_NAMES[1]].iter_rows(values_only=True) for c in row if c
    )

    ledger = client.get(api + f"/teardown/batches/{batch_id}/export.jsonl", headers=headers)
    assert ledger.status_code == 200, ledger.text
    assert "ndjson" in ledger.headers["content-type"]
    lines = [json.loads(line) for line in ledger.text.strip().splitlines()]
    assert len(lines) == 1
    entry = lines[0]
    assert entry["batchId"] == batch_id
    assert entry["videoId"] == "700999"
    assert entry["state"] == "completed"
    assert entry["attempts"] == 1
    assert entry["totalAttempts"] == 2
    assert entry["sourceObservation"]["fields"]["消耗"] == "100"
    assert entry["archive"]["rawKey"] == "teardown/metric-imports/p5/source.xlsx"
    assert entry["sha256"] == "c" * 64
    assert entry["sourceSha256"] == "b" * 64

    async def check_exports() -> list[TeardownExport]:
        async with get_session_factory()() as session:
            rows = list(await session.scalars(select(TeardownExport)))
            return rows

    exports = _run(check_exports())
    kinds = {row.kind for row in exports}
    assert kinds == {"report_xlsx", "batch_xlsx", "batch_jsonl"}
    report_export = next(row for row in exports if row.kind == "report_xlsx")
    assert report_export.ref_id == rid
    assert report_export.sha256 == hashlib.sha256(resp.content).hexdigest()
    assert report_export.size_bytes == len(resp.content)
    assert report_export.storage_key.startswith(f"teardown/exports/report_xlsx/{rid}/")

    async def stored() -> bytes:
        return await get_storage().get(report_export.storage_key)

    assert _run(stored()) == resp.content

    failed_item = _new_id()
    _add_item(failed_item, "p5-失败报告")
    failed_rid = _add_report(failed_item, status="failed", result=None)
    bad = client.get(api + f"/teardown/reports/{failed_rid}/export.xlsx", headers=headers)
    assert bad.status_code == 400
    missing = client.get(api + f"/teardown/reports/{_new_id()}/export.xlsx", headers=headers)
    assert missing.status_code == 404
    missing_batch = client.get(api + f"/teardown/batches/{_new_id()}/report.xlsx", headers=headers)
    assert missing_batch.status_code == 404


# ---------------------------------------------------------------- 5.6 任务 / 进度
def test_jobs_include_download_jobs(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    item_id = _new_id()
    _add_item(item_id, "p5-下载任务")
    report_item_id = _new_id()
    _add_item(report_item_id, "p5-拆解任务")
    report_id = _add_report(report_item_id, status="failed", result=None)
    batch_id = _new_id()
    batch_item_id = _new_id()

    async def setup() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownBatch(
                    id=batch_id,
                    name="p5-下载批次",
                    source="detail",
                    status="running",
                    created_by="tester",
                    plan={},
                    source_rows=1,
                    item_count=1,
                )
            )
            session.add(
                TeardownBatchItem(
                    id=batch_item_id,
                    batch_id=batch_id,
                    video_id="700555",
                    title="p5-下载任务",
                    state="pending",
                    item_id=item_id,
                    info={"download": "queued"},
                    record={"fields": {"视频名称": "p5-下载任务"}},
                )
            )
            await session.commit()

    _run(setup())

    queued = client.get(api + "/teardown/jobs", headers=headers, params={"status": "queued"})
    assert queued.status_code == 200, queued.text
    data = queued.json()["data"]
    assert any(
        j["kind"] == "download" and j["status"] == "queued" and j["title"] == "p5-下载任务"
        for j in data["items"]
    )
    assert data["counts"]["queued"] >= 1

    async def mark_downloading() -> None:
        async with get_session_factory()() as session:
            await TeardownBatchesService(session).mark_downloading(batch_id, "700555")

    _run(mark_downloading())
    running = client.get(api + "/teardown/jobs", headers=headers).json()["data"]
    assert any(
        j["kind"] == "download" and j["status"] == "running" and j["batchId"] == batch_id
        for j in running["items"]
    )
    assert any(
        j["kind"] == "analyze" and j["status"] == "failed" and j["id"] == report_id
        for j in running["items"]
    )

    async def fail_download() -> None:
        async with get_session_factory()() as session:
            await TeardownBatchesService(session).intake_failure(batch_id, "700555", "原片下载失败")

    _run(fail_download())
    failed = client.get(api + "/teardown/jobs", headers=headers, params={"status": "failed"})
    data = failed.json()["data"]
    dl_jobs = [j for j in data["items"] if j["kind"] == "download"]
    assert len(dl_jobs) == 1
    assert dl_jobs[0]["status"] == "failed"
    assert dl_jobs[0]["errorMessage"] == "原片下载失败"
    assert dl_jobs[0]["title"] == "p5-下载任务"
    assert data["counts"]["failed"] >= 2
