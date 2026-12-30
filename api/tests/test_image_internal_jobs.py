"""模板帧候选的「内部生图作业」（`ImageJob.purpose='frame_candidate'`）。

内部作业复用生图框架（队列 / 重试 / 落盘 / 计费 / 用量），但有三处刻意不同：

- 成功**不**进草稿箱/素材库（`archive_request` 返回 None；`runner` 跳过入库）；
- 不出现在 `/images` 历史、不能从用户入口删除或重试；
- 不计入模板使用次数（`read_template_counts` 只算 `purpose='user'`），但计入用量看板。
"""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import blob_exists, png_bytes, put_blob
from sqlalchemy import delete, select

from core.exceptions import BadRequest
from core.ports.billing import BillingSample, register_billing, reset_billing
from core.ports.frame_image_generation import FrameImageReference, FrameImageRequest
from core.ports.library_ingest import IngestRequest
from core.ports.usage_metrics import UsageQuery
from db.session import get_session_factory
from generation.runner import JOB_POLL, GenerationRunner
from infra.ai.base import GenerationProgress, GenerationState
from infra.queue.base import Job
from infra.queue.memory import MemoryJobQueue
from modules.image.internal_image import PURPOSE_FRAME_CANDIDATE, InternalImageGeneration
from modules.image.models import ImageJob, parse_references_json
from modules.image.pipeline import ImageGenerationPipeline
from modules.image.usage_provider import (
    aggregate_usage,
    read_template_counts,
    read_usage_records,
)
from modules.library.models import LibraryAsset
from modules.model_driver.drivers.echo import EchoProvider

API = "/api/v1"
IMAGE_MODEL = "agnes-image-2.5-flash"


def _me(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get(f"{API}/identity/me", headers=headers)
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


def _insert(
    *,
    owner_id: str,
    purpose: str = "user",
    status: str = "succeeded",
    name: str = "内部生图测试",
    model: str = "Agnes · Image 2.5 Flash",
    model_id: str = IMAGE_MODEL,
    count: int = 1,
    template_key: str | None = None,
    template_name: str | None = None,
    template_version: int | None = None,
    created_at: datetime | None = None,
    external_id: str | None = None,
    output_url: str | None = None,
) -> str:
    row = ImageJob(
        name=name,
        prompt="内部作业测试提示词",
        purpose=purpose,
        model=model,
        model_id=model_id,
        count=count,
        size="1024x1024",
        params_json="",
        reference_json="",
        text_json="",
        status=status,
        progress=100 if status == "succeeded" else 0,
        output_url=output_url,
        cover_url="",
        owner_id=owner_id,
        template_key=template_key,
        template_name=template_name,
        template_version=template_version,
        external_id=external_id,
    )

    async def run() -> str:
        async with get_session_factory()() as session:
            if created_at is not None:
                row.created_at = created_at
                row.updated_at = created_at
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _row(job_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(ImageJob, job_id)
            assert row is not None, f"生图记录不存在：{job_id}"
            return {
                "id": row.id,
                "name": row.name,
                "purpose": row.purpose,
                "status": row.status,
                "model": row.model,
                "model_id": row.model_id,
                "size": row.size,
                "count": row.count,
                "params_json": row.params_json,
                "reference_json": row.reference_json,
                "output_url": row.output_url,
                "owner_id": row.owner_id,
                "error_message": row.error_message,
            }

    return asyncio.run(run())


def _patch_job(job_id: str, **values: Any) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(ImageJob, job_id)
            assert row is not None
            for key, value in values.items():
                setattr(row, key, value)
            await session.commit()

    asyncio.run(run())


def _cleanup_jobs(job_ids: list[str]) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            for job_id in job_ids:
                row = await session.get(ImageJob, job_id)
                if row is not None:
                    await session.delete(row)
            await session.commit()

    asyncio.run(run())


def _library_assets_of_job(job_id: str) -> list[str]:
    async def run() -> list[str]:
        async with get_session_factory()() as session:
            rows = await session.scalars(
                select(LibraryAsset.id).where(
                    LibraryAsset.source_key.like(f"image:{job_id}%")
                )
            )
            return list(rows)

    return asyncio.run(run())


def _poll_once(job_id: str) -> None:
    from db.outbox import dispatch_pending

    async def run() -> None:
        await GenerationRunner(MemoryJobQueue()).handle_poll(
            Job(name=JOB_POLL, payload={"kind": "image", "record_id": job_id, "polls": 0})
        )
        await dispatch_pending()

    asyncio.run(run())


@pytest.fixture()
def made_jobs() -> Iterator[list[str]]:
    made: list[str] = []
    yield made
    _cleanup_jobs(made)


class _BillingRecorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def record_sample(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, Any]:
        return {}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> Any:
        return None

    async def pending_settlements(self, **_: Any) -> tuple[Any, ...]:
        return ()

    async def recent_settled(self, **_: Any) -> tuple[Any, ...]:
        return ()


@pytest.fixture()
def billing_recorder() -> Iterator[_BillingRecorder]:
    from billing_support import restore_billing_port

    reset_billing()
    recorder = _BillingRecorder()
    register_billing(recorder)
    try:
        yield recorder
    finally:
        reset_billing()
        restore_billing_port()


# --------------------------------------------------------------------------- #
# 1. 提交：真实模型校验 + purpose='frame_candidate'
# --------------------------------------------------------------------------- #
def test_submit_creates_frame_candidate_job_and_purges_output(client: TestClient) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    frame_key = put_blob(f"template-frames/test/{uuid4().hex}.jpg", png_bytes(), "image/jpeg")
    target_key = put_blob(f"library/test/{uuid4().hex}.png", png_bytes(), "image/png")

    request = FrameImageRequest(
        owner_id=owner,
        model=IMAGE_MODEL,
        prompt="替换提示词",
        references=(
            FrameImageReference(
                id="frame:frame_1", storage_key=frame_key, mime_type="image/jpeg"
            ),
            FrameImageReference(id="ref:hero", storage_key=target_key, mime_type="image/png"),
        ),
        params={"size": "1024x1024"},
        name="帧候选",
    )
    generator = InternalImageGeneration()
    job_id = asyncio.run(generator.submit(request))
    try:
        row = _row(job_id)
        assert row["purpose"] == PURPOSE_FRAME_CANDIDATE
        assert row["status"] == "queued"
        assert row["model_id"] == IMAGE_MODEL
        assert row["name"] == "帧候选"
        assert row["count"] == 1
        assert row["size"] == "1024x1024"
        assert row["owner_id"] == owner
        assert "size" not in json.loads(row["params_json"] or "{}")
        assert "count" not in json.loads(row["params_json"] or "{}")
        assert parse_references_json(row["reference_json"]) == [
            {"assetId": "frame:frame_1", "storageKey": frame_key, "mimeType": "image/jpeg"},
            {"assetId": "ref:hero", "storageKey": target_key, "mimeType": "image/png"},
        ]
        status = asyncio.run(generator.status(job_id))
        assert status is not None
        assert (status.status, status.output_key) == ("queued", None)

        output_key = put_blob(f"images/frame-out-{uuid4().hex}.png", png_bytes(), "image/png")
        _patch_job(job_id, status="succeeded", output_url=output_key)
        done = asyncio.run(generator.status(job_id))
        assert done is not None
        assert done.status == "succeeded"
        assert done.output_key == output_key
        assert done.mime_type == "image/png"

        asyncio.run(generator.purge_output(job_id))
        assert not blob_exists(output_key), "内部作业产物在丢弃/回收时要能被清掉"
    finally:
        _cleanup_jobs([job_id])


def test_submit_with_same_idempotency_key_reuses_job(client: TestClient) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    frame_key = put_blob(f"template-frames/test/{uuid4().hex}.jpg", png_bytes(), "image/jpeg")
    target_key = put_blob(f"library/test/{uuid4().hex}.png", png_bytes(), "image/png")
    key = f"frame-candidate:{uuid4().hex}:0"
    request = FrameImageRequest(
        owner_id=owner,
        model=IMAGE_MODEL,
        prompt="替换提示词",
        references=(
            FrameImageReference(
                id="frame:frame_1", storage_key=frame_key, mime_type="image/jpeg"
            ),
            FrameImageReference(id="ref:hero", storage_key=target_key, mime_type="image/png"),
        ),
        name="帧候选",
        idempotency_key=key,
    )
    generator = InternalImageGeneration()
    first_id = asyncio.run(generator.submit(request))
    second_id = asyncio.run(generator.submit(request))
    try:
        assert second_id == first_id

        async def rows() -> list[str]:
            async with get_session_factory()() as session:
                return list(
                    await session.scalars(
                        select(ImageJob).where(
                            ImageJob.owner_id == owner,
                            ImageJob.idempotency_key == key,
                        )
                    )
                )

        found = asyncio.run(rows())
        assert len(found) == 1, "同一幂等键重复提交不能创建第二条付费生图作业"
    finally:
        _cleanup_jobs([first_id, second_id])


def test_submit_rejects_placeholder_models(client: TestClient) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    request = FrameImageRequest(
        owner_id=owner,
        model="seedream-3",
        prompt="替换提示词",
        references=(),
    )

    with pytest.raises(BadRequest, match="不能用于帧候选生图"):
        asyncio.run(InternalImageGeneration().submit(request))


def test_status_and_purge_ignore_user_jobs(client: TestClient, made_jobs: list[str]) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    user_job = _insert(owner_id=owner, status="succeeded")
    made_jobs.append(user_job)

    generator = InternalImageGeneration()
    assert asyncio.run(generator.status(user_job)) is None
    # purge 对普通作业也必须幂等空操作（不能误删用户产物）
    output_key = put_blob(f"images/user-out-{uuid4().hex}.png", png_bytes(), "image/png")
    _patch_job(user_job, output_url=output_key)
    asyncio.run(generator.purge_output(user_job))
    assert blob_exists(output_key)


# --------------------------------------------------------------------------- #
# 2. 用户入口看不见内部作业
# --------------------------------------------------------------------------- #
def test_internal_job_is_hidden_from_history_delete_and_retry(
    client: TestClient, made_jobs: list[str]
) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    internal_id = _insert(owner_id=owner, purpose="frame_candidate", status="failed")
    user_id = _insert(owner_id=owner, purpose="user", status="succeeded")
    made_jobs.extend([internal_id, user_id])

    hidden = client.get(f"{API}/images", params={"job": internal_id}, headers=headers)
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["data"]["items"] == []
    assert hidden.json()["data"]["total"] == 0

    visible = client.get(f"{API}/images", params={"job": user_id}, headers=headers)
    assert visible.status_code == 200, visible.text
    assert [item["id"] for item in visible.json()["data"]["items"]] == [user_id]

    retried = client.post(f"{API}/images/{internal_id}/retry", headers=headers)
    assert retried.status_code == 404, retried.text

    removed = client.request(
        "DELETE", f"{API}/images", headers=headers, json={"ids": [internal_id]}
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"] == {"deleted": 0, "skipped": [internal_id]}
    assert _row(internal_id)["status"] == "failed", "内部作业不能被用户入口删掉"


def test_read_template_counts_only_counts_user_jobs(
    client: TestClient, made_jobs: list[str]
) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    template_key = f"frame-usage-{suffix()}"
    user_id = _insert(
        owner_id=owner,
        purpose="user",
        template_key=template_key,
        template_name="帧模板",
        template_version=1,
    )
    internal_id = _insert(
        owner_id=owner,
        purpose="frame_candidate",
        template_key=template_key,
        template_name="帧模板",
        template_version=1,
    )
    made_jobs.extend([user_id, internal_id])

    counts = asyncio.run(read_template_counts([template_key]))
    assert counts == {template_key: 1}, "候选内部作业不能被算成一次模板使用"


# --------------------------------------------------------------------------- #
# 3. 用量与计费：内部作业照常计入
# --------------------------------------------------------------------------- #
def test_usage_includes_internal_jobs_but_template_counts_do_not(
    client: TestClient,
) -> None:
    owner = f"u-internal-usage-{suffix()}"
    template_key = f"frame-internal-usage-{suffix()}"
    now = datetime.now(UTC) - timedelta(minutes=5)
    user_id = _insert(
        owner_id=owner,
        purpose="user",
        status="succeeded",
        count=2,
        template_key=template_key,
        template_name="帧模板",
        template_version=1,
        created_at=now,
    )
    internal_id = _insert(
        owner_id=owner,
        purpose="frame_candidate",
        status="succeeded",
        count=1,
        template_key=template_key,
        template_name="帧模板",
        template_version=1,
        created_at=now,
    )
    try:
        query = UsageQuery(
            actor_id=owner,
            can_read_all=False,
            scope="mine",
            start=now - timedelta(hours=1),
            end=now + timedelta(hours=1),
            granularity="day",
            limit=50,
        )
        aggregate = asyncio.run(aggregate_usage(query))
        assert aggregate.summary.total == 2
        assert aggregate.summary.succeeded == 2
        assert aggregate.summary.quantity == 3

        page = asyncio.run(read_usage_records(query))
        assert page.total == 2
        assert {item.id for item in page.items} == {user_id, internal_id}
    finally:
        _cleanup_jobs([user_id, internal_id])


def test_internal_job_success_does_not_create_library_asset(
    client: TestClient, made_jobs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """内部作业走同一条生图管道：成功、有产物，但不进素材库/草稿箱。"""
    headers = admin_headers(client)
    owner = _me(client, headers)
    output_key = put_blob(f"images/internal-{uuid4().hex}.png", png_bytes())
    external_id = f"echo-image-{uuid4().hex[:8]}-1"

    async def fake_poll(
        self: EchoProvider, external_id: str, *, model: str = ""
    ) -> GenerationProgress:
        return GenerationProgress(
            external_id=external_id,
            state=GenerationState.SUCCEEDED,
            progress=100,
            output_url=output_key,
        )

    async def fake_persist(self: ImageGenerationPipeline, record_id: str, url: str) -> str:
        return url

    monkeypatch.setattr(EchoProvider, "poll", fake_poll)
    monkeypatch.setattr(ImageGenerationPipeline, "persist_output", fake_persist)

    job_id = _insert(
        owner_id=owner,
        purpose="frame_candidate",
        status="running",
        model="Seedream 3",
        model_id="seedream-3",
        external_id=external_id,
        created_at=datetime.now(UTC),
    )
    made_jobs.append(job_id)
    try:
        _poll_once(job_id)

        assert _row(job_id)["status"] == "succeeded"
        assert _library_assets_of_job(job_id) == [], (
            "内部帧候选作业成功不应产生草稿/素材库资产"
        )

        async def archive_of(job: str) -> IngestRequest | None:
            async with get_session_factory()() as session:
                pipeline = ImageGenerationPipeline()
                record = await pipeline.store(session).load(job)
                assert record is not None
                return await pipeline.archive_request(session, record, output_key)

        assert asyncio.run(archive_of(job_id)) is None
        user_job = _insert(
            owner_id=owner,
            purpose="user",
            status="succeeded",
            model="Seedream 3",
            model_id="seedream-3",
        )
        made_jobs.append(user_job)
        assert asyncio.run(archive_of(user_job)) is not None
    finally:
        async def drop_assets() -> None:
            async with get_session_factory()() as session:
                await session.execute(
                    delete(LibraryAsset).where(
                        LibraryAsset.source_key.like(f"image:{job_id}%")
                    )
                )
                await session.commit()

        asyncio.run(drop_assets())


def test_internal_job_poll_records_billing_sample(
    client: TestClient,
    made_jobs: list[str],
    billing_recorder: _BillingRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = admin_headers(client)
    owner = _me(client, headers)
    output_key = put_blob(f"images/billing-{uuid4().hex}.png", png_bytes())
    external_id = f"echo-image-{uuid4().hex[:8]}-1"

    async def fake_poll(
        self: EchoProvider, external_id: str, *, model: str = ""
    ) -> GenerationProgress:
        return GenerationProgress(
            external_id=external_id,
            state=GenerationState.SUCCEEDED,
            progress=100,
            output_url=output_key,
            billing=BillingSample(
                "credits", Decimal("3"), "credit", "estimate", external_id
            ),
        )

    async def fake_persist(self: ImageGenerationPipeline, record_id: str, url: str) -> str:
        return url

    monkeypatch.setattr(EchoProvider, "poll", fake_poll)
    monkeypatch.setattr(ImageGenerationPipeline, "persist_output", fake_persist)

    job_id = _insert(
        owner_id=owner,
        purpose="frame_candidate",
        status="running",
        model="Seedream 3",
        model_id="seedream-3",
        external_id=external_id,
        created_at=datetime.now(UTC),
    )
    made_jobs.append(job_id)

    _poll_once(job_id)

    assert _row(job_id)["status"] == "succeeded"
    calls = [call for call in billing_recorder.calls if call.get("task_id") == job_id]
    assert len(calls) == 1, "内部作业的消耗样本必须照常落计费事件"
    assert calls[0]["source"] == "image"
    assert calls[0]["owner_id"] == owner
    assert calls[0]["task_state"] == "succeeded"
    assert calls[0]["sample"].value == Decimal("3")


def _noise_png(width: int = 220, height: int = 220) -> bytes:
    import os

    from PIL import Image

    buffer = io.BytesIO()
    Image.frombytes("RGB", (width, height), os.urandom(width * height * 3)).save(
        buffer, format="PNG"
    )
    return buffer.getvalue()


def test_submit_compresses_oversized_reference_instead_of_failing_later(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-30：>6MB 的参考图在受理期就压成 ≤ 上限的副本，不在 worker 才失败。"""
    import modules.image.internal_image as internal_mod
    from modules.image.reference_fit import COMPRESSED_PREFIX

    headers = admin_headers(client)
    owner = _me(client, headers)
    limit = 20 * 1024
    big = _noise_png()
    assert len(big) > limit, "前提：测试参考图要真的超限"
    source_key = put_blob(f"library/test/{uuid4().hex}.png", big, "image/png")
    frame_key = put_blob(f"template-frames/test/{uuid4().hex}.jpg", png_bytes(), "image/jpeg")
    monkeypatch.setattr(internal_mod, "MAX_REFERENCE_BYTES", limit)

    request = FrameImageRequest(
        owner_id=owner,
        model=IMAGE_MODEL,
        prompt="替换提示词",
        references=(
            FrameImageReference(id="frame:frame_1", storage_key=frame_key, mime_type="image/jpeg"),
            FrameImageReference(id="ref:big", storage_key=source_key, mime_type="image/png"),
        ),
        params={"size": "1024x1024"},
        name="帧候选",
    )
    job_id = asyncio.run(InternalImageGeneration().submit(request))
    try:
        refs = parse_references_json(_row(job_id)["reference_json"])
        assert refs[0]["storageKey"] == frame_key
        assert refs[0]["mimeType"] == "image/jpeg"
        assert refs[1]["assetId"] == "ref:big"
        assert refs[1]["storageKey"].startswith(f"{COMPRESSED_PREFIX}/")
        assert refs[1]["mimeType"] == "image/jpeg"
        assert blob_exists(refs[1]["storageKey"]), "压缩副本必须真的落进对象存储"
    finally:
        _cleanup_jobs([job_id])

