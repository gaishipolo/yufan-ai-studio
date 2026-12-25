"""Phase 2：规则参数、规则绑定、批次状态机、领取租约、复用重拆、任务进度与启动回收。"""

from __future__ import annotations

import asyncio
import io
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import delete, select, update

from core.exceptions import BadRequest
from db.session import get_session_factory
from modules.teardown import pipeline, rules, worker
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.metrics import LINK_HEADER
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownItem,
    TeardownProduct,
    TeardownReport,
    TeardownRuleBinding,
    TeardownTemplate,
)


# ---------------------------------------------------------------- helpers
def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.title.like("p2-test-%"))
                )
            )
            for model in (
                TeardownBatchEvent,
                TeardownBatchItem,
                TeardownBatch,
                TeardownRuleBinding,
            ):
                await session.execute(delete(model))
            if item_ids:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
                await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(item_ids)))
            await session.execute(
                delete(TeardownTemplate).where(TeardownTemplate.built_in.is_(False))
            )
            await session.execute(
                delete(TeardownProduct).where(TeardownProduct.name.like("p2-test-%"))
            )
            await session.commit()

    _run(run())


@pytest.fixture(autouse=True)
def _clean_phase2():
    _wipe()
    yield
    _wipe()


def _new_vid() -> str:
    return "71" + str(uuid.uuid4().int)[:17]


def _add_item(
    item_id: str,
    title: str,
    *,
    product_id: str | None = None,
    source_meta: dict[str, Any] | None = None,
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title=title,
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                    product_id=product_id,
                    source_meta=source_meta or {},
                )
            )
            await session.commit()

    _run(run())


def _add_report(
    item_id: str,
    *,
    template_id: str = "builtin",
    status: str = "succeeded",
    digest: str = "",
    report_id: str | None = None,
) -> str:
    rid = report_id or uuid.uuid4().hex

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=rid,
                    item_id=item_id,
                    template_id=template_id,
                    template_revision=1,
                    template_name="参考图式创意拆解",
                    template_snapshot=builtin_template_spec(),
                    template_digest=digest,
                    status=status,
                    stage="visual" if status == "running" else "done",
                    progress_pct=45 if status == "running" else 0,
                    shots_done=2,
                    shots_total=5,
                    error_message="失败原因" if status == "failed" else "",
                    warnings=[],
                )
            )
            await session.commit()

    _run(run())
    return rid


def _make_batch(
    batch_id: str,
    *,
    status: str = "pending",
    plan: dict[str, Any] | None = None,
    items: list[dict[str, Any]] | None = None,
    source: str = "excel",
    name: str = "p2-test-批次",
    raw_key: str = "",
    sha: str = "",
    parent: str = "",
) -> None:
    rows = items or []

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownBatch(
                    id=batch_id,
                    name=name,
                    source=source,
                    status=status,
                    parent_batch_id=parent,
                    created_by="tester",
                    plan=plan or {},
                    source_rows=len(rows),
                    excluded_count=0,
                    invalid_count=0,
                    item_count=len(rows),
                    source_sha256=sha,
                    raw_key=raw_key,
                    file_name="p2-test.xlsx",
                )
            )
            for row in rows:
                session.add(
                    TeardownBatchItem(
                        batch_id=batch_id,
                        video_id=row["video_id"],
                        title=row.get("title", ""),
                        state=row.get("state", "pending"),
                        item_id=row.get("item_id", ""),
                        report_id=row.get("report_id", ""),
                        record=row.get("record", {}),
                    )
                )
            await session.commit()

    _run(run())


def _batch_row(batch_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(TeardownBatch, batch_id)
            assert row is not None
            return {
                "status": row.status,
                "raw_key": row.raw_key,
                "source_sha256": row.source_sha256,
                "parent": row.parent_batch_id,
            }

    return _run(run())


def _update_batch_row(batch_id: str, **values: Any) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(TeardownBatch).where(TeardownBatch.id == batch_id).values(**values)
            )
            await session.commit()

    _run(run())


def _item_row(batch_id: str, video_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(TeardownBatchItem).where(
                    TeardownBatchItem.batch_id == batch_id,
                    TeardownBatchItem.video_id == video_id,
                )
            )
            assert row is not None
            return {
                "state": row.state,
                "attempts": row.attempts,
                "total_attempts": row.total_attempts,
                "lease": row.lease,
                "after": row.after,
                "error": row.error,
                "report_id": row.report_id,
                "item_id": row.item_id,
            }

    return _run(run())


def _update_item_row(batch_id: str, video_id: str, **values: Any) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(TeardownBatchItem)
                .where(
                    TeardownBatchItem.batch_id == batch_id,
                    TeardownBatchItem.video_id == video_id,
                )
                .values(**values)
            )
            await session.commit()

    _run(run())


def _event_names(batch_id: str) -> list[str]:
    async def run() -> list[str]:
        async with get_session_factory()() as session:
            rows = await session.scalars(
                select(TeardownBatchEvent.event)
                .where(TeardownBatchEvent.batch_id == batch_id)
                .order_by(TeardownBatchEvent.created_at.asc())
            )
            return [str(x) for x in rows]

    return _run(run())


def _reports_for(item_id: str) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        async with get_session_factory()() as session:
            rows = list(
                await session.scalars(
                    select(TeardownReport)
                    .where(TeardownReport.item_id == item_id)
                    .order_by(TeardownReport.created_at.asc())
                )
            )
            return [
                {
                    "id": row.id,
                    "status": row.status,
                    "template_id": row.template_id,
                    "template_digest": row.template_digest,
                }
                for row in rows
            ]

    return _run(run())


def _report_row(report_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, report_id)
            assert row is not None
            return {
                "id": row.id,
                "status": row.status,
                "template_id": row.template_id,
                "template_digest": row.template_digest,
            }

    return _run(run())


def _update_report(report_id: str, **values: Any) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(TeardownReport).where(TeardownReport.id == report_id).values(**values)
            )
            await session.commit()

    _run(run())


def _import_batch(
    client: TestClient,
    api: str,
    rows: list[tuple[str, float, str]],
    *,
    period_start: str = "2026-12-01",
    period_end: str = "2026-12-07",
) -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = "投放数据"
    ws.append(["视频id", LINK_HEADER, "消耗", "视频名称"])
    for vid, cost, title in rows:
        link = f"https://demo.douyoyo.com/videoDetails?key={vid}"
        ws.append([vid, link, cost, title])
    buf = io.BytesIO()
    wb.save(buf)
    resp = client.post(
        api + "/teardown/performance/metrics/import-excel",
        content=buf.getvalue(),
        headers={
            "X-File-Name": "p2-test.xlsx",
            "X-Period-Start": period_start,
            "X-Period-End": period_end,
            "X-Include-Unspent": "0",
        },
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["id"])


def _minimal_spec(name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "name": name,
        "description": "",
        "analysisGuidance": "看画面证据",
        "structureInstruction": "",
        "shotFields": [{"key": "visual", "label": "画面", "type": "text", "instruction": ""}],
        "videoFields": [],
        "videoTagGroupIds": [],
        "shotTagGroupId": "",
    }
    if params is not None:
        spec["params"] = params
    return spec


def _create_template(
    client: TestClient, api: str, name: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    resp = client.post(
        api + "/teardown/templates",
        json={"name": name, "description": "", "spec": _minimal_spec(name, params)},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


# ---------------------------------------------------------------- 规则参数
def test_rule_params_defaults_normalize_digest_and_guidance() -> None:
    default = rules.normalize_rule_params(None)
    assert default["scene_threshold"] == 9.0
    assert default["min_seconds"] == 0.8 and default["max_seconds"] == 15.0
    assert default["frame_positions"] == [0.15, 0.5, 0.85]
    assert default["anchors"] == [] and default["asr"] is True
    assert default["language"] == "" and default["questions"] == []

    single = rules.normalize_rule_params({"frame_position": 0.4})
    assert single["frame_positions"] == [0.4] and single["frame_position"] == 0.4

    custom = rules.normalize_rule_params(
        {
            "scene_threshold": 15,
            "min_seconds": 0.6,
            "max_seconds": 6,
            "frame_positions": [0.2, 0.8, 0.2],
            "anchors": [5, 2, 2],
            "asr": False,
            "language": "ZH",
            "questions": [" 问一句 ", "", " 再问 "],
        }
    )
    assert custom["scene_threshold"] == 15.0
    assert custom["frame_positions"] == [0.2, 0.8]
    assert custom["anchors"] == [2.0, 5.0]
    assert custom["asr"] is False and custom["language"] == "zh"
    assert custom["questions"] == ["问一句", "再问"]

    bad_inputs: list[dict[str, Any]] = [
        {"min_seconds": 2, "max_seconds": 1},
        {"frame_positions": [1.2]},
        {"frame_positions": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]},
        {"anchors": [0]},
        {"language": "中文"},
        {"questions": ["x"] * 11},
        {"questions": ["x" * 201]},
        {"scene_threshold": 0},
    ]
    for bad in bad_inputs:
        with pytest.raises(BadRequest):
            rules.normalize_rule_params(bad)

    base: dict[str, Any] = {
        "name": "A",
        "description": "",
        "analysis_guidance": "看画面",
        "shot_fields": [{"key": "visual", "label": "画面", "type": "text", "instruction": ""}],
    }
    plain = dict(base)
    explicit = dict(base, params=rules.normalize_rule_params(None))
    renamed = dict(base, name="B", description="改了名")
    assert rules.spec_digest(plain) == rules.spec_digest(explicit) == rules.spec_digest(renamed)
    changed = dict(base, params={"questions": ["有没有价格牌"]})
    assert rules.spec_digest(changed) != rules.spec_digest(plain)
    assert "有没有价格牌" in rules.spec_analysis_guidance(changed)
    assert rules.spec_analysis_guidance(plain) == "看画面"
    assert rules.stored_template_problems(base) == []
    assert rules.stored_template_problems({"params": {"min_seconds": 3, "max_seconds": 1}})


def test_build_shots_params_anchors_and_bounds() -> None:
    shots = pipeline.build_shots([3.0, 7.5], 10.0)
    assert [(s.start_sec, s.end_sec) for s in shots] == [(0.0, 3.0), (3.0, 7.5), (7.5, 10.0)]
    assert [s.index for s in shots] == [1, 2, 3]

    anchored = pipeline.build_shots([], 10.0, anchors=[2.5])
    assert 2.5 in [s.start_sec for s in anchored]
    assert anchored[0].start_sec == 0.0 and anchored[-1].end_sec == 10.0
    assert all(a.end_sec == b.start_sec for a, b in zip(anchored, anchored[1:], strict=False))

    # 切点双向间距：距上一个保留切点或下一个锚点太近的切点被丢弃（保留较早切点）
    guarded = pipeline.build_shots([1.0, 1.5], 4.0, min_seconds=0.8, anchors=[1.0])
    assert [s.start_sec for s in guarded] == [0.0, 1.0]
    spaced = pipeline.build_shots([1.0, 1.5], 4.0, min_seconds=0.8, anchors=[])
    assert [s.start_sec for s in spaced] == [0.0, 1.0]
    near_anchor = pipeline.build_shots([3.5, 3.8], 5.0, min_seconds=0.8, anchors=[4.0])
    assert [s.start_sec for s in near_anchor] == [0.0, 4.0]

    assert len(pipeline.build_shots([], 12.0, max_seconds=4.0)) == 3
    assert len(pipeline.build_shots([], 12.0)) == 1
    assert len(pipeline.build_shots([], 30.0)) == 2
    # 超过 max_seconds 的段按口播句子边界拆（目标 4.1 + 17.63/2 = 12.915，最近句子边界 13.22）
    split = pipeline.build_shots(
        [2.13, 4.1],
        21.73,
        sentence_marks=[4.86, 6.06, 7.28, 9.54, 12.28, 13.22, 13.86, 16.28, 21.58],
    )
    assert [(s.start_sec, s.end_sec) for s in split] == [
        (0.0, 2.13),
        (2.13, 4.1),
        (4.1, 13.22),
        (13.22, 21.73),
    ]


def test_detect_boundaries_threshold_and_strip_positions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        calls.append(cmd)
        if any("scdet=" in str(part) for part in cmd):
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        Path(cmd[-1]).write_bytes(b"jpg-bytes")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    assert pipeline.detect_boundaries(Path("v.mp4"), 10.0) == []
    assert "scdet=threshold=9," in " ".join(calls[-1])
    assert pipeline.detect_boundaries(Path("v.mp4"), 10.0, threshold=15.0) == []
    assert "scdet=threshold=15," in " ".join(calls[-1])

    target = tmp_path / "strip.jpg"
    data = pipeline.extract_shot_strip(
        Path("v.mp4"), 0.0, 4.0, target, positions=(0.2, 0.8)
    )
    assert data == b"jpg-bytes"
    cmd = calls[-1]
    assert "hstack=inputs=2[out]" in cmd[cmd.index("-filter_complex") + 1]
    assert sum(1 for part in cmd if part == "-ss") == 2

    three = tmp_path / "strip3.jpg"
    assert pipeline.extract_shot_strip(Path("v.mp4"), 0.0, 4.0, three) == b"jpg-bytes"
    cmd3 = calls[-1]
    assert "hstack=inputs=3[out]" in cmd3[cmd3.index("-filter_complex") + 1]


# ---------------------------------------------------------------- 模板 / 绑定 / 建单解析
def test_template_params_bindings_and_report_resolution(client: TestClient, api: str) -> None:
    templates = client.get(api + "/teardown/templates").json()["data"]
    builtin = next(t for t in templates if t["id"] == "builtin")
    assert builtin["spec"]["params"]["sceneThreshold"] is None
    assert isinstance(builtin["ready"], bool) and isinstance(builtin["readyReason"], str)

    created = _create_template(
        client,
        api,
        "p2-test-规则A",
        {
            "sceneThreshold": 12,
            "minSeconds": 0.6,
            "maxSeconds": 6,
            "framePositions": [0.2, 0.8],
            "anchors": [5, 2, 2],
            "asr": False,
            "language": "ZH",
            "questions": [" 问答一 ", ""],
        },
    )
    tid = created["id"]
    params = created["spec"]["params"]
    assert params["sceneThreshold"] == 12.0
    assert params["framePositions"] == [0.2, 0.8]
    assert params["anchors"] == [2.0, 5.0]
    assert params["language"] == "zh" and params["questions"] == ["问答一"]
    assert params["asr"] is False

    bad = client.post(
        api + "/teardown/templates",
        json={
            "name": "p2-test-坏规则",
            "description": "",
            "spec": _minimal_spec("p2-test-坏规则", {"minSeconds": 3, "maxSeconds": 1}),
        },
    )
    assert bad.status_code == 400 and "不能大于" in bad.text
    bad2 = client.post(
        api + "/teardown/templates",
        json={
            "name": "p2-test-坏抽帧",
            "description": "",
            "spec": _minimal_spec("p2-test-坏抽帧", {"framePositions": [1.5]}),
        },
    )
    assert bad2.status_code == 400

    empty = client.get(api + "/teardown/rule-bindings").json()["data"]
    assert empty["company"] is None and empty["products"] == []
    company = client.put(
        api + "/teardown/rule-bindings", json={"productId": "", "templateId": tid}
    )
    assert company.status_code == 200, company.text
    assert company.json()["data"]["company"]["templateId"] == tid
    assert company.json()["data"]["company"]["templateName"] == "p2-test-规则A"

    product = client.post(api + "/teardown/products", json={"name": "p2-test-产品A", "note": ""})
    assert product.status_code == 201, product.text
    pid = product.json()["data"]["id"]
    bound = client.put(
        api + "/teardown/rule-bindings", json={"productId": pid, "templateId": "builtin"}
    )
    assert bound.status_code == 200, bound.text
    products = bound.json()["data"]["products"]
    assert [p["productId"] for p in products] == [pid]
    assert products[0]["productName"] == "p2-test-产品A"

    # 省略模板：商品的条目走商品默认（builtin）；无商品的条目走公司默认（规则A）；显式指定优先
    item_prod = uuid.uuid4().hex
    _add_item(item_prod, "p2-test-产品条目", product_id=pid)
    r1 = client.post(api + f"/teardown/items/{item_prod}/reports", json={})
    assert r1.status_code == 201, r1.text
    assert r1.json()["data"]["templateId"] == "builtin"
    assert len(_report_row(r1.json()["data"]["id"])["template_digest"]) == 64

    item_company = uuid.uuid4().hex
    _add_item(item_company, "p2-test-公司条目")
    r2 = client.post(api + f"/teardown/items/{item_company}/reports", json={})
    assert r2.status_code == 201, r2.text
    assert r2.json()["data"]["templateId"] == tid

    item_explicit = uuid.uuid4().hex
    _add_item(item_explicit, "p2-test-显式条目")
    r3 = client.post(
        api + f"/teardown/items/{item_explicit}/reports", json={"templateId": "builtin"}
    )
    assert r3.status_code == 201, r3.text
    assert r3.json()["data"]["templateId"] == "builtin"

    removed = client.delete(api + f"/teardown/rule-bindings?productId={pid}")
    assert removed.status_code == 200 and removed.json()["data"]["products"] == []
    removed_company = client.delete(api + "/teardown/rule-bindings?productId=")
    assert removed_company.status_code == 200 and removed_company.json()["data"]["company"] is None


def test_batch_reports_resolve_default_rule_per_item(client: TestClient, api: str) -> None:
    """批量拆解不传模板：每条视频按商品默认 → 公司默认 → builtin 解析；显式模板优先。"""
    company_tpl = _create_template(client, api, "p2-test-公司规则")
    product = client.post(
        api + "/teardown/products", json={"name": "p2-test-批量商品", "note": ""}
    )
    assert product.status_code == 201, product.text
    pid = product.json()["data"]["id"]
    assert (
        client.put(
            api + "/teardown/rule-bindings",
            json={"productId": "", "templateId": company_tpl["id"]},
        ).status_code
        == 200
    )
    assert (
        client.put(
            api + "/teardown/rule-bindings",
            json={"productId": pid, "templateId": "builtin"},
        ).status_code
        == 200
    )

    item_prod = uuid.uuid4().hex
    item_company = uuid.uuid4().hex
    item_explicit = uuid.uuid4().hex
    _add_item(item_prod, "p2-test-批量商品条目", product_id=pid)
    _add_item(item_company, "p2-test-批量公司条目")
    _add_item(item_explicit, "p2-test-批量显式条目")

    r = client.post(
        api + "/teardown/reports/batch",
        json={"itemIds": [item_prod, item_company]},
    )
    assert r.status_code == 201, r.text
    created = {row["itemId"]: row["templateId"] for row in r.json()["data"]["created"]}
    assert created == {item_prod: "builtin", item_company: company_tpl["id"]}

    explicit = client.post(
        api + "/teardown/reports/batch",
        json={"itemIds": [item_explicit], "templateId": company_tpl["id"]},
    )
    assert explicit.status_code == 201, explicit.text
    assert explicit.json()["data"]["created"][0]["templateId"] == company_tpl["id"]

    missing = client.post(
        api + "/teardown/reports/batch",
        json={"itemIds": [item_explicit], "templateId": "missing"},
    )
    assert missing.status_code == 400 and "拆解模板不存在" in missing.text


# ---------------------------------------------------------------- 批次状态机与租约
def test_batch_lifecycle_claim_lease_fail_transfer_retry(client: TestClient, api: str) -> None:
    vids = [_new_vid() for _ in range(3)]
    batch_id = _import_batch(
        client, api, [(vid, 10 + i, f"p2-test-{i}") for i, vid in enumerate(vids)]
    )
    assert _batch_row(batch_id)["status"] == "pending"

    started = client.post(api + f"/teardown/batches/{batch_id}/start")
    assert started.status_code == 200, started.text
    assert started.json()["data"]["status"] == "running"
    assert "start" in _event_names(batch_id)

    paused = client.post(api + f"/teardown/batches/{batch_id}/pause")
    assert paused.status_code == 200 and paused.json()["data"]["status"] == "paused"
    assert client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"] is None
    resumed = client.post(api + f"/teardown/batches/{batch_id}/start")
    assert resumed.json()["data"]["status"] == "running"

    c1 = client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"]
    assert c1 is not None and c1["videoId"] in vids
    assert c1["expiresIn"] == 95 and c1["attempts"] == 1 and c1["lease"]
    assert c1["detailUrl"].endswith(c1["videoId"])
    c2 = client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"]
    assert c2 is not None and c2["videoId"] != c1["videoId"]

    bad_fail = client.post(
        api + f"/teardown/batches/{batch_id}/items/{c1['videoId']}/fail",
        json={"lease": "wrong", "error": "x"},
    )
    assert bad_fail.status_code == 409
    failed = client.post(
        api + f"/teardown/batches/{batch_id}/items/{c1['videoId']}/fail",
        json={"lease": c1["lease"], "error": "取址失败"},
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["data"]["state"] == "pending"
    assert failed.json()["data"]["error"] == "取址失败"
    row1 = _item_row(batch_id, c1["videoId"])
    assert row1["after"] > time.time()

    # 退避期内不再领取这条失败项，拿到第三条
    c3 = client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"]
    assert c3 is not None and c3["videoId"] not in (c1["videoId"], c2["videoId"])

    # 插件中转：租约延长到约 600 秒
    transferred = client.post(
        api + f"/teardown/batches/{batch_id}/items/{c2['videoId']}/transfer",
        json={"lease": c2["lease"]},
    )
    assert transferred.status_code == 200, transferred.text
    assert transferred.json()["data"]["state"] == "claimed"
    assert _item_row(batch_id, c2["videoId"])["after"] >= time.time() + 590

    assert client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"] is None

    # 过期租约自动回收后可以立即再领（autoflush=False 下也要能读到回收后的状态）
    _update_item_row(batch_id, c1["videoId"], after=time.time() - 1)
    reclaimed = client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"]
    assert reclaimed is not None and reclaimed["videoId"] == c1["videoId"]
    assert reclaimed["attempts"] == 2 and reclaimed["lease"] != c1["lease"]


def test_batch_three_attempts_then_partial_failed_and_retry(client: TestClient, api: str) -> None:
    vid = _new_vid()
    batch_id = _import_batch(client, api, [(vid, 20, "p2-test-cap")])
    client.post(api + f"/teardown/batches/{batch_id}/start")

    for attempt in (1, 2):
        claim = client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"]
        assert claim is not None and claim["attempts"] == attempt
        resp = client.post(
            api + f"/teardown/batches/{batch_id}/items/{vid}/fail",
            json={"lease": claim["lease"], "error": f"第 {attempt} 次失败"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()["data"]
        assert body["state"] == "pending" and body["after"] > time.time()
        _update_item_row(batch_id, vid, after=0.0)

    third = client.post(api + f"/teardown/batches/{batch_id}/claim").json()["data"]
    assert third is not None and third["attempts"] == 3
    last = client.post(
        api + f"/teardown/batches/{batch_id}/items/{vid}/fail",
        json={"lease": third["lease"], "error": "第三次失败"},
    )
    assert last.status_code == 200, last.text
    final = last.json()["data"]
    assert final["state"] == "failed" and final["attempts"] == 3 and final["error"] == "第三次失败"

    batch = client.get(api + f"/teardown/batches/{batch_id}").json()["data"]
    assert batch["status"] == "partial_failed"
    assert batch["items"][0]["state"] == "failed"
    names = [e["event"] for e in batch["events"]]
    assert names.count("claim") == 3 and names.count("fail") == 3

    retried = client.post(api + f"/teardown/batches/{batch_id}/retry")
    assert retried.status_code == 200, retried.text
    data = retried.json()["data"]
    assert data["status"] == "running"
    assert data["items"][0]["state"] == "pending" and data["items"][0]["error"] == ""
    row = _item_row(batch_id, vid)
    assert row["attempts"] == 0 and row["total_attempts"] == 3
    assert "retry" in _event_names(batch_id)


def test_batch_legacy_imported_status_can_start(client: TestClient, api: str) -> None:
    vid = _new_vid()
    batch_id = _import_batch(client, api, [(vid, 5, "p2-test-legacy")])
    _update_batch_row(batch_id, status="imported")
    resp = client.post(api + f"/teardown/batches/{batch_id}/start")
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["status"] == "running"


# ---------------------------------------------------------------- 复用与重拆
def test_batch_start_reuse_rerun_inheritance_and_digest_fallback(
    client: TestClient, api: str
) -> None:
    item_id = uuid.uuid4().hex
    _add_item(item_id, "p2-test-重拆条目")
    raw_key = "teardown/metric-imports/p2source/source.xlsx"
    plan = {
        "templateId": "builtin",
        "periodStart": "2026-12-01",
        "periodEnd": "2026-12-07",
        "period": "2026-12-01 ~ 2026-12-07",
        "productId": "",
        "includeUnspent": False,
    }
    source_batch = uuid.uuid4().hex
    _make_batch(
        source_batch,
        status="pending",
        plan=plan,
        items=[{"video_id": "v-1", "title": "p2-test-重拆条目", "item_id": item_id}],
        raw_key=raw_key,
        sha="a" * 64,
    )
    started = client.post(api + f"/teardown/batches/{source_batch}/start")
    assert started.status_code == 200, started.text
    first_item = started.json()["data"]["items"][0]
    assert first_item["state"] == "queued" and first_item["itemId"] == item_id
    old_report_id = first_item["reportId"]
    assert old_report_id
    reports = _reports_for(item_id)
    assert len(reports) == 1 and reports[0]["template_id"] == "builtin"
    assert len(reports[0]["template_digest"]) == 64

    _update_report(old_report_id, status="succeeded")
    custom = _create_template(client, api, "p2-test-规则X")
    rerun = client.post(
        api + f"/teardown/batches/{source_batch}/rerun", json={"templateId": custom["id"]}
    )
    assert rerun.status_code == 200, rerun.text
    new_batch = rerun.json()["data"]
    assert new_batch["id"] != source_batch and new_batch["source"] == "rerun"
    assert new_batch["parentBatchId"] == source_batch
    assert new_batch["plan"]["periodStart"] == "2026-12-01"
    assert new_batch["plan"]["periodEnd"] == "2026-12-07"
    assert new_batch["plan"]["templateId"] == custom["id"]
    assert len(new_batch["plan"]["templateDigest"]) == 64
    # 原表与原片只引用、不复制
    assert new_batch["rawKey"] == raw_key and new_batch["sourceSha256"] == "a" * 64
    assert new_batch["items"][0]["itemId"] == item_id
    new_item = new_batch["items"][0]
    assert new_item["state"] == "queued" and new_item["reportId"] != old_report_id
    new_report = _report_row(new_item["reportId"])
    assert new_report["template_id"] == custom["id"]
    assert new_report["template_digest"] == new_batch["plan"]["templateDigest"]
    # 旧批次 / 旧报告原样保留
    assert _report_row(old_report_id)["status"] == "succeeded"
    old_view = client.get(api + f"/teardown/batches/{source_batch}").json()["data"]
    assert old_view["items"][0]["reportId"] == old_report_id
    assert len(_reports_for(item_id)) == 2

    # 同条件复用：同一条目 + 同一规则（builtin）+ 同商品 → 指向 old_report_id，不新建报告
    reuse_batch = uuid.uuid4().hex
    _make_batch(
        reuse_batch,
        status="pending",
        plan=plan,
        items=[{"video_id": "v-1", "title": "p2-test-重拆条目", "item_id": item_id}],
    )
    reused_resp = client.post(api + f"/teardown/batches/{reuse_batch}/start")
    assert reused_resp.status_code == 200, reused_resp.text
    reused_item = reused_resp.json()["data"]["items"][0]
    assert reused_item["state"] == "reused" and reused_item["reportId"] == old_report_id
    assert "reused" in _event_names(reuse_batch)
    assert len(_reports_for(item_id)) == 2

    # 旧报告没有 template_digest：按 template_snapshot 现算摘要仍能命中复用
    _update_report(old_report_id, template_digest="")
    legacy_batch = uuid.uuid4().hex
    _make_batch(
        legacy_batch,
        status="pending",
        plan=plan,
        items=[{"video_id": "v-1", "title": "p2-test-重拆条目", "item_id": item_id}],
    )
    legacy = client.post(api + f"/teardown/batches/{legacy_batch}/start")
    assert legacy.status_code == 200, legacy.text
    legacy_item = legacy.json()["data"]["items"][0]
    assert legacy_item["state"] == "reused" and legacy_item["reportId"] == old_report_id
    assert len(_reports_for(item_id)) == 2


def test_rerun_rejects_batches_without_linked_items_or_completed_results(
    client: TestClient, api: str
) -> None:
    vid = _new_vid()
    excel_batch = _import_batch(client, api, [(vid, 10, "p2-test-excel")])
    resp = client.post(api + f"/teardown/batches/{excel_batch}/rerun", json={})
    assert resp.status_code == 400 and "还没有关联创意条目" in resp.text

    item_id = uuid.uuid4().hex
    _add_item(item_id, "p2-test-未完成条目")
    pending_batch = uuid.uuid4().hex
    _make_batch(
        pending_batch,
        status="paused",
        plan={"templateId": "builtin"},
        items=[{"video_id": "v-1", "item_id": item_id}],
    )
    none_done = client.post(api + f"/teardown/batches/{pending_batch}/rerun", json={})
    assert none_done.status_code == 400 and "已完成的拆解结果" in none_done.text

    report_id = _add_report(item_id, status="succeeded")
    _update_item_row(pending_batch, "v-1", report_id=report_id)
    missing = client.post(
        api + f"/teardown/batches/{pending_batch}/rerun", json={"templateId": "nope"}
    )
    assert missing.status_code == 400 and "拆解模板不存在" in missing.text


# ---------------------------------------------------------------- 任务进度与启动回收
def test_jobs_api_lists_active_and_failed_with_progress(client: TestClient, api: str) -> None:
    item_id = uuid.uuid4().hex
    _add_item(item_id, "p2-test-任务条目")
    running_id = _add_report(item_id, status="running")
    failed_id = _add_report(item_id, status="failed")
    done_id = _add_report(item_id, status="succeeded")

    listing = client.get(api + "/teardown/jobs").json()["data"]
    ids = [row["id"] for row in listing["items"]]
    assert running_id in ids and failed_id in ids and done_id not in ids
    assert listing["counts"]["running"] >= 1 and listing["counts"]["failed"] >= 1
    row = next(r for r in listing["items"] if r["id"] == running_id)
    assert row["title"] == "p2-test-任务条目"
    assert row["status"] == "running" and row["progressPct"] == 45
    assert row["shotsDone"] == 2 and row["shotsTotal"] == 5
    assert row["templateId"] == "builtin"

    one = client.get(api + f"/teardown/jobs/{running_id}").json()["data"]
    assert one["id"] == running_id and one["title"] == "p2-test-任务条目"
    failed_only = client.get(api + "/teardown/jobs?status=failed").json()["data"]
    assert [r["id"] for r in failed_only["items"]] == [failed_id]
    assert failed_only["items"][0]["errorMessage"] == "失败原因"
    assert client.get(api + "/teardown/jobs/nope").status_code == 404


def test_worker_recovery_reclaims_expired_batch_leases() -> None:
    batch_id = uuid.uuid4().hex
    vids = ["v-pending", "v-exhausted"]
    _make_batch(
        batch_id,
        status="running",
        items=[
            {"video_id": vids[0], "state": "claimed"},
            {"video_id": vids[1], "state": "claimed"},
        ],
    )
    _update_item_row(batch_id, vids[0], lease="old-lease", after=time.time() - 5, attempts=1)
    _update_item_row(batch_id, vids[1], lease="old-lease", after=time.time() - 5, attempts=3)

    _run(worker.recover_interrupted())

    first = _item_row(batch_id, vids[0])
    assert first["state"] == "pending" and first["lease"] == ""
    assert first["error"] == "租约已过期，已回收"
    second = _item_row(batch_id, vids[1])
    assert second["state"] == "failed" and second["lease"] == ""
    assert _event_names(batch_id).count("lease_expired") == 2
