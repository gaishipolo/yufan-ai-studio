"""Phase 11：报告原始档案（脱敏只读）与 Web 批次任务视角（汇总 / 筛选 / 搜索）。"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownReport,
    TeardownReportOriginal,
)

PREFIX = "p11-test-"
RAW_ITEM = "p11itemraw000000000000000000001"
RAW_REPORT = "p11reportraw0000000000000000001"
SHORT_REPORT = "p11reportshort000000000000000001"
RUN_REPORT = "p11reportrun0000000000000000001"
DONE_REPORT = "p11reportdone000000000000000001"
QUEUE_REPORT = "p11reportqueue00000000000000001"
BATCH_MAIN = "p11batchmain000000000000000001"
BATCH_OTHER = "p11batchother00000000000000001"
VID = "72000000000000011"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.title.like(PREFIX + "%"))
                )
            )
            batch_ids = list(
                await session.scalars(
                    select(TeardownBatch.id).where(TeardownBatch.name.like(PREFIX + "%"))
                )
            )
            report_ids = list(
                await session.scalars(
                    select(TeardownReport.id).where(TeardownReport.item_id.in_(item_ids))
                )
            ) if item_ids else []
            if report_ids:
                await session.execute(
                    delete(TeardownReportOriginal).where(
                        TeardownReportOriginal.report_id.in_(report_ids)
                    )
                )
            if batch_ids:
                await session.execute(
                    delete(TeardownMetricSnapshot).where(
                        TeardownMetricSnapshot.batch_id.in_(batch_ids)
                    )
                )
                await session.execute(
                    delete(TeardownBatchEvent).where(TeardownBatchEvent.batch_id.in_(batch_ids))
                )
                await session.execute(
                    delete(TeardownBatchItem).where(TeardownBatchItem.batch_id.in_(batch_ids))
                )
                await session.execute(delete(TeardownBatch).where(TeardownBatch.id.in_(batch_ids)))
            if item_ids:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
                await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(item_ids)))
            await session.commit()

    _run(run())


@pytest.fixture(autouse=True)
def _clean_phase11():
    _wipe()
    yield
    _wipe()


def _now() -> datetime:
    return datetime.now(UTC)


def _seed() -> None:
    now = _now()
    earlier = now - timedelta(days=10)

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=RAW_ITEM,
                    title=PREFIX + "原始档案条目",
                    origin="youmi_web",
                    source_label="有米云·关键词",
                    source_url="https://www.example.com/video?signature=SECRET-SIG",
                    keyword="夜钓头灯",
                    platform="抖音",
                    author_name="户外老周",
                    source_meta={
                        "videoId": VID,
                        "downloadUrl": "https://bucket.example/x.mp4?X-Amz-Signature=abc",
                        "token": "sk-secret-value-123",
                        "note": "keep",
                    },
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{RAW_ITEM}.mp4",
                    cover_seed="up-p11",
                    import_status="ready",
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                TeardownReport(
                    id=RAW_REPORT,
                    item_id=RAW_ITEM,
                    template_id="builtin",
                    template_revision=2,
                    template_name="模板A",
                    template_snapshot={
                        "name": "模板A",
                        "analysisGuidance": "规则见 https://signed.example/a?token=abc",
                    },
                    template_digest="tdig",
                    reuse_digest="",
                    contract_digest="cdig",
                    status="succeeded",
                    stage="done",
                    progress_pct=100,
                    shots_done=1,
                    shots_total=1,
                    models="mock-vl",
                    usage=120,
                    usage_detail={
                        "totalTokens": 120,
                        "calls": [
                            {"url": "https://api.example/v1?api_key=abc", "apiKey": "key-123"}
                        ],
                    },
                    result={
                        "shots": [{"index": 1, "fields": {"visual": "画面 https://x.example/?sig=1"}}],
                        "blob": "x" * 10000,
                    },
                    warnings=["示例提示"],
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                TeardownReportOriginal(
                    report_id=RAW_REPORT,
                    kind="video_field",
                    target_key="hook_5s",
                    value="AI 原值",
                    badge="ai_draft",
                )
            )
            session.add(
                TeardownReport(
                    id=SHORT_REPORT,
                    item_id=RAW_ITEM,
                    template_id="builtin",
                    template_revision=1,
                    template_name="短报告",
                    template_snapshot={"name": "短报告"},
                    status="succeeded",
                    stage="done",
                    result={"note": "见 https://signed.example/x?token=1"},
                    warnings=[],
                    created_at=now,
                    updated_at=now,
                )
            )
            # 批次主：6 条覆盖 6 个进度桶
            session.add(
                TeardownBatch(
                    id=BATCH_MAIN,
                    name=PREFIX + "批次主",
                    source="excel",
                    status="running",
                    plan={"period": "2026-12-01 ~ 2026-12-07", "productId": "p11-prod"},
                    source_rows=6,
                    item_count=6,
                    file_name="p11-test.xlsx",
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                TeardownBatch(
                    id=BATCH_OTHER,
                    name=PREFIX + "另一批",
                    source="yyt",
                    status="completed",
                    plan={"period": "2026-11-01 ~ 2026-11-07"},
                    item_count=1,
                    created_at=earlier,
                    updated_at=earlier,
                )
            )
            # 额外报告给主批次条目引用
            for rid, status in (
                (RUN_REPORT, "running"),
                (DONE_REPORT, "succeeded"),
                (QUEUE_REPORT, "queued"),
            ):
                session.add(
                    TeardownReport(
                        id=rid,
                        item_id=RAW_ITEM,
                        template_id="builtin",
                        template_revision=1,
                        template_name="参考图式创意拆解",
                        template_snapshot={"name": "参考图式创意拆解"},
                        status=status,
                        stage="done" if status == "succeeded" else "visual",
                        result=None,
                        warnings=[],
                        created_at=now,
                        updated_at=now,
                    )
                )
            rows = [
                # video_id, state, report_id, download, error, item_id, row, title
                (VID + "1", "queued", RUN_REPORT, "", "", RAW_ITEM, 2, PREFIX + "第一条"),
                (VID + "2", "queued", DONE_REPORT, "", "", RAW_ITEM, 3, PREFIX + "已完成条目"),
                (VID + "3", "failed", "", "", "取址失败", "", 4, PREFIX + "失败条目"),
                (VID + "4", "pending", "", "downloading", "", "", 5, PREFIX + "下载中条目"),
                (VID + "5", "pending", "", "", "", "", 6, PREFIX + "等待条目"),
                (VID + "6", "queued", QUEUE_REPORT, "", "", RAW_ITEM, 7, PREFIX + "排队条目"),
            ]
            for vid, state, report_id, download, error, item_id, row_no, title in rows:
                info = {"download": download} if download else {}
                session.add(
                    TeardownBatchItem(
                        batch_id=BATCH_MAIN,
                        video_id=vid,
                        title=title,
                        state=state,
                        item_id=item_id,
                        report_id=report_id,
                        record={"source_row": row_no, "source_sheet": "投放数据", "fields": {}},
                        error=error,
                        attempts=1,
                        info=info,
                        created_at=now,
                        updated_at=now,
                    )
                )
            session.add(
                TeardownBatchItem(
                    batch_id=BATCH_OTHER,
                    video_id=VID + "9",
                    title=PREFIX + "另一批条目",
                    state="reused",
                    report_id=DONE_REPORT,
                    record={"source_row": 2, "source_sheet": "投放数据"},
                    info={},
                    created_at=now,
                    updated_at=now,
                )
            )
            # 主批次：RAW_REPORT 所属批次条目（改绑 video 到 VID 与快照一致）
            session.add(
                TeardownBatchItem(
                    batch_id=BATCH_MAIN,
                    video_id=VID,
                    title=PREFIX + "原始档案条目",
                    state="queued",
                    item_id=RAW_ITEM,
                    report_id=RAW_REPORT,
                    record={
                        "source_row": 1,
                        "source_sheet": "投放数据",
                        "fields": {"链接": "https://signed.example/x?sig=abc"},
                    },
                    info={},
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                TeardownMetricSnapshot(
                    id="p11ms0000000000000000000000001",
                    source="excel",
                    batch_id=BATCH_MAIN,
                    video_id=VID,
                    title=PREFIX + "原始档案条目",
                    period_start="2026-12-01",
                    period_end="2026-12-07",
                    row_no=1,
                    source_sheet="投放数据",
                    excluded="",
                    fields={"secret": "abc", "note": "ok"},
                    metrics={"cost": 12.5},
                    fetched_at=now,
                    contract_digest="sdig",
                    created_by="",
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.commit()

    _run(run())


def _admin_headers(client: TestClient) -> dict[str, str]:
    login = client.post(
        "/api/v1/identity/login", json={"username": "admin", "password": "admin@12345"}
    )
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["data"]["accessToken"]}


def test_report_raw_archive_redacted_and_traceable(client: TestClient, api: str) -> None:
    _seed()
    url = api + f"/teardown/reports/{RAW_REPORT}/raw"
    got = client.get(url)
    assert got.status_code == 200, got.text
    data = got.json()["data"]
    assert data["reportId"] == RAW_REPORT
    assert data["itemTitle"] == PREFIX + "原始档案条目"
    assert data["templateId"] == "builtin" and data["templateRevision"] == 2
    assert data["templateName"] == "模板A"
    assert data["templateSnapshot"]["name"] == "模板A"
    assert "https://signed.example" not in data["templateSnapshot"]["analysisGuidance"]
    assert data["result"]["shots"][0]["index"] == 1
    assert data["originals"] == [
        {"kind": "video_field", "targetKey": "hook_5s", "value": "AI 原值", "badge": "ai_draft"}
    ]
    assert data["usageDetail"]["calls"][0]["apiKey"] == "[REDACTED]"
    assert data["usageDetail"]["calls"][0]["url"] == "[URL]"
    # 来源脱敏
    assert data["source"]["sourceUrl"] == "[URL]"
    assert data["source"]["sourceMeta"]["token"] == "[REDACTED]"
    assert data["source"]["sourceMeta"]["downloadUrl"] == "[URL]"
    assert data["source"]["sourceMeta"]["note"] == "keep"
    # 批次与原表行
    batch = data["batch"]
    assert batch["batchId"] == BATCH_MAIN
    assert batch["plan"]["period"] == "2026-12-01 ~ 2026-12-07"
    assert batch["sourceRow"] == 1
    assert batch["record"]["fields"]["链接"] == "[URL]"
    assert batch["metricRows"][0]["metrics"]["cost"] == 12.5
    assert batch["metricRows"][0]["fields"]["secret"] == "[REDACTED]"
    assert batch["metricRowsTotal"] == 1
    # 长文本截断与整体标记
    assert len(data["result"]["blob"]) == 4000
    assert data["truncated"] is True
    raw_text = json.dumps(data, ensure_ascii=False)
    assert "SECRET-SIG" not in raw_text and "X-Amz-Signature" not in raw_text
    assert "sk-secret-value-123" not in raw_text and "signed.example" not in raw_text

    # 只读用户可看（D-A3 方案 A）
    from library_support import make_user

    _user, read_headers = make_user(client, _admin_headers(client), ["teardown:read"])
    assert client.get(url, headers=read_headers).status_code == 200
    _other, ops_headers = make_user(client, _admin_headers(client), ["page:ops"])
    assert client.get(url, headers=ops_headers).status_code == 403
    # 无效令牌 401
    assert (
        client.get(url, headers={"Authorization": "Bearer bad-token"}).status_code == 401
    )
    # 只有 URL 被替换（脱敏）但没有超长截断：truncated 应为 False
    short = client.get(api + f"/teardown/reports/{SHORT_REPORT}/raw")
    assert short.status_code == 200, short.text
    short_data = short.json()["data"]
    assert short_data["result"]["note"] == "见 [URL]"
    assert short_data["truncated"] is False
    # 未知报告 404
    assert client.get(api + "/teardown/reports/no-such-report/raw").status_code == 404


def test_batch_task_list_summary_search_and_permission(client: TestClient, api: str) -> None:
    _seed()
    listed = client.get(api + "/teardown/batches", params={"q": PREFIX})
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    assert [r["id"] for r in rows] == [BATCH_MAIN, BATCH_OTHER]
    main = rows[0]
    assert main["name"] == PREFIX + "批次主"
    assert main["summary"] == {
        "total": 7,
        "pending": 1,
        "queued": 1,
        "running": 1,
        "downloading": 1,
        "done": 2,
        "failed": 1,
    }
    assert main["updatedAt"]
    assert rows[1]["summary"]["done"] == 1

    # 按编号搜
    by_id = client.get(api + "/teardown/batches", params={"q": BATCH_OTHER})
    assert [r["id"] for r in by_id.json()["data"]] == [BATCH_OTHER]
    # 无匹配
    missing = client.get(api + "/teardown/batches", params={"q": "no-such-" + uuid.uuid4().hex})
    assert missing.json()["data"] == []

    # 权限：只读可看，无权限 403
    from library_support import make_user

    _user, read_headers = make_user(client, _admin_headers(client), ["teardown:read"])
    assert client.get(api + "/teardown/batches", headers=read_headers).status_code == 200
    _other, ops_headers = make_user(client, _admin_headers(client), ["page:ops"])
    assert client.get(api + "/teardown/batches", headers=ops_headers).status_code == 403


def test_batch_task_detail_filter_search_and_items(client: TestClient, api: str) -> None:
    _seed()
    url = api + f"/teardown/batches/{BATCH_MAIN}"
    got = client.get(url)
    assert got.status_code == 200, got.text
    data = got.json()["data"]
    assert data["summary"]["total"] == 7
    assert len(data["items"]) == 7
    stages = {item["videoId"]: item["stage"] for item in data["items"]}
    assert stages[VID + "1"] == "running"
    assert stages[VID + "2"] == "done"
    assert stages[VID + "3"] == "failed"
    assert stages[VID + "4"] == "downloading"
    assert stages[VID + "5"] == "pending"
    assert stages[VID + "6"] == "queued"
    assert stages[VID] == "done"  # 原始档案报告 succeeded
    item3 = next(item for item in data["items"] if item["videoId"] == VID + "3")
    assert item3["error"] == "取址失败" and item3["sourceRow"] == 4 and item3["attempts"] == 1
    item4 = next(item for item in data["items"] if item["videoId"] == VID + "4")
    assert item4["downloadState"] == "downloading"

    failed = client.get(url, params={"state": "failed"}).json()["data"]
    assert [item["videoId"] for item in failed["items"]] == [VID + "3"]
    assert failed["summary"]["total"] == 7
    processing = client.get(url, params={"state": "processing"}).json()["data"]
    assert {item["videoId"] for item in processing["items"]} == {VID + "1", VID + "4", VID + "6"}
    pending = client.get(url, params={"state": "pending"}).json()["data"]
    assert [item["videoId"] for item in pending["items"]] == [VID + "5"]
    done = client.get(url, params={"state": "done"}).json()["data"]
    assert {item["videoId"] for item in done["items"]} == {VID + "2", VID}

    searched = client.get(url, params={"q": "第一条"}).json()["data"]
    assert [item["videoId"] for item in searched["items"]] == [VID + "1"]
    by_video = client.get(url, params={"q": VID + "5"}).json()["data"]
    assert [item["videoId"] for item in by_video["items"]] == [VID + "5"]
    # 组合筛选
    combo = client.get(url, params={"state": "processing", "q": "下载"}).json()["data"]
    assert [item["videoId"] for item in combo["items"]] == [VID + "4"]
    # 未知批次 404
    assert client.get(api + "/teardown/batches/no-such-batch").status_code == 404
