"""单条拆解同条件复用：同条目 + 同视频文件 + 同规则摘要 + 同归属时直接复用已完成报告。"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown import worker
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.evidence import EVIDENCE_VERSION
from modules.teardown.models import TeardownItem, TeardownReport, TeardownReportEvidence
from modules.teardown.rules import report_reuse_digest, spec_digest


def _new_id() -> str:
    return uuid.uuid4().hex


def _add_item(item_id: str, *, ownership_kind: str = "self") -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="复用测试",
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                    ownership_kind=ownership_kind,
                )
            )
            await session.commit()

    asyncio.run(run())


def _add_report(
    report_id: str,
    item_id: str,
    *,
    status: str,
    template_digest: str,
    reuse_digest: str,
    result: dict[str, Any] | None = None,
    with_evidence: bool = True,
    evidence_version: int = EVIDENCE_VERSION,
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="参考图式创意拆解",
                    template_snapshot=builtin_template_spec(),
                    template_digest=template_digest,
                    reuse_digest=reuse_digest,
                    status=status,
                    stage="done" if status in ("succeeded", "failed") else "preflight",
                    result=result,
                    warnings=[],
                )
            )
            if status == "succeeded" and with_evidence:
                session.add(
                    TeardownReportEvidence(
                        report_id=report_id, version=evidence_version, payload={}
                    )
                )
            await session.commit()

    asyncio.run(run())


def _cleanup(item_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            report_ids = list(
                await session.scalars(
                    select(TeardownReport.id).where(TeardownReport.item_id == item_id)
                )
            )
            if report_ids:
                await session.execute(
                    delete(TeardownReportEvidence).where(
                        TeardownReportEvidence.report_id.in_(report_ids)
                    )
                )
            await session.execute(delete(TeardownReport).where(TeardownReport.item_id == item_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    asyncio.run(run())


def _digest_for(item_id: str, ownership_kind: str = "self") -> tuple[str, str]:
    digest = spec_digest(builtin_template_spec())
    reuse = report_reuse_digest(digest, f"teardown/uploads/{item_id}.mp4", ownership_kind)
    return digest, reuse


def test_create_report_reuses_same_condition_report(client: TestClient, api: str) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id)
    digest, reuse = _digest_for(item_id)
    _add_report(
        report_id,
        item_id,
        status="succeeded",
        template_digest=digest,
        reuse_digest=reuse,
        result={"shots": []},
    )
    try:
        resp = client.post(
            api + f"/teardown/items/{item_id}/reports",
            json={"templateId": "builtin"},
            headers=admin_headers(client),
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["id"] == report_id and data["status"] == "succeeded"
        reports = client.get(
            api + f"/teardown/items/{item_id}/reports", headers=admin_headers(client)
        ).json()["data"]
        assert [r["id"] for r in reports] == [report_id]
    finally:
        _cleanup(item_id)


def test_reuse_skips_when_ownership_or_source_changed(client: TestClient, api: str) -> None:
    # 归属变了（报告按 self 生成，条目改成 competitor）→ 不复用，新建 queued 报告
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id, ownership_kind="competitor")
    digest, reuse = _digest_for(item_id, "self")
    _add_report(
        report_id, item_id, status="succeeded", template_digest=digest, reuse_digest=reuse
    )
    try:
        resp = client.post(
            api + f"/teardown/items/{item_id}/reports",
            json={"templateId": "builtin"},
            headers=admin_headers(client),
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["id"] != report_id and data["status"] == "queued"
    finally:
        _cleanup(item_id)


def test_reuse_skips_failed_report(client: TestClient, api: str) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id)
    digest, reuse = _digest_for(item_id)
    _add_report(
        report_id, item_id, status="failed", template_digest=digest, reuse_digest=reuse
    )
    try:
        resp = client.post(
            api + f"/teardown/items/{item_id}/reports",
            json={"templateId": "builtin"},
            headers=admin_headers(client),
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["id"] != report_id and data["status"] == "queued"
    finally:
        _cleanup(item_id)


def test_reuse_skips_report_without_current_evidence(client: TestClient, api: str) -> None:
    """升级前拆的报告（没有证据包 / 证据版本过旧）不复用：重新拆一次才能拿到新证据。"""
    item_id, old_report, stale_report = _new_id(), _new_id(), _new_id()
    _add_item(item_id)
    digest, reuse = _digest_for(item_id)
    _add_report(
        old_report,
        item_id,
        status="succeeded",
        template_digest=digest,
        reuse_digest=reuse,
        result={"shots": []},
        with_evidence=False,
    )
    try:
        resp = client.post(
            api + f"/teardown/items/{item_id}/reports",
            json={"templateId": "builtin"},
            headers=admin_headers(client),
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["id"] != old_report and data["status"] == "queued"

        async def mark_failed(report_id: str) -> None:
            async with get_session_factory()() as session:
                row = await session.get(TeardownReport, report_id)
                assert row is not None
                row.status = "failed"
                await session.commit()

        asyncio.run(mark_failed(data["id"]))

        # 证据包版本过旧（旧采集口径）同样不复用
        _add_report(
            stale_report,
            item_id,
            status="succeeded",
            template_digest=digest,
            reuse_digest=reuse,
            result={"shots": []},
            evidence_version=EVIDENCE_VERSION - 1,
        )
        again = client.post(
            api + f"/teardown/items/{item_id}/reports",
            json={"templateId": "builtin"},
            headers=admin_headers(client),
        )
        assert again.status_code == 201, again.text
        again_data = again.json()["data"]
        assert again_data["id"] not in (old_report, stale_report, data["id"])
        assert again_data["status"] == "queued"
    finally:
        _cleanup(item_id)


def test_worker_success_writes_reuse_digest() -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id, ownership_kind="competitor")
    digest, expected = _digest_for(item_id, "competitor")

    async def add_running() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="参考图式创意拆解",
                    template_snapshot=builtin_template_spec(),
                    template_digest=digest,
                    status="running",
                    stage="preflight",
                    warnings=[],
                )
            )
            await session.commit()

    asyncio.run(add_running())
    try:
        outcome = SimpleNamespace(
            result={"shots": []}, models="test-model", usage=0, usage_run=None
        )
        asyncio.run(worker._succeed(report_id, item_id, outcome))  # noqa: SLF001

        async def read_digest() -> str:
            async with get_session_factory()() as session:
                row = await session.scalar(
                    select(TeardownReport).where(TeardownReport.id == report_id)
                )
                assert row is not None
                return row.reuse_digest

        assert asyncio.run(read_digest()) == expected
    finally:
        _cleanup(item_id)
