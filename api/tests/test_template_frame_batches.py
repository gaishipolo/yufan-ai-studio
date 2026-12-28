"""模板帧候选批次：创建校验 / worker / 对账 / 回收 / 选择 / 编译 / 引用保护。

全部生图调用走注入的假 `FrameImageGeneration` 端口（不碰任何外部付费模型），
真实执行的部分只有：HTTP 路由、DB 状态机、对象存储、ffmpeg 抽帧。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import (
    blob_exists,
    make_user,
    png_bytes,
    put_blob,
)
from tests_template_helpers import (
    SPEC_TAG,
    spec_draft,
    spec_headers,
    spec_media,
    spec_save,
    upload,
)
from tests_template_helpers import png_bytes as template_png_bytes

from core.config import get_settings
from core.ports.frame_image_generation import (
    FrameImageJobStatus,
    FrameImageRequest,
    register_frame_image_generation,
    reset_frame_image_generation,
)
from core.ratelimit import reset_rate_limits
from db.session import get_session_factory
from infra import get_storage
from infra.queue.base import Job
from modules.library.models import LibraryAsset
from modules.template_pack.frame_service import compose_frame_prompt
from modules.template_pack.frame_worker import (
    reclaim_frame_batches,
    reconcile_frame_batches,
    run_frame_batch,
)
from modules.template_pack.models import TemplateFrameBatch, TemplateFrameCandidate

API = "/api/v1/template-specs"
FRAME_BATCH_JOB = "template_pack.frame_batch"
IMAGE_MODEL = "agnes-image-2.5-flash"


# --------------------------------------------------------------------------- #
# 夹具：假生图端口 / 模板 / 批次
# --------------------------------------------------------------------------- #
class FakeFrameImage:
    def __init__(self) -> None:
        self.submitted: list[tuple[str, FrameImageRequest]] = []
        self.statuses: dict[str, FrameImageJobStatus] = {}
        self.purged: list[str] = []
        self.fail_submit = False
        self.submit_entered: asyncio.Event | None = None
        self.submit_gate: asyncio.Event | None = None

    async def submit(self, request: FrameImageRequest) -> str:
        if self.fail_submit:
            raise RuntimeError("fake vendor down")
        job_id = f"fake-{uuid4().hex[:12]}"
        self.submitted.append((job_id, request))
        self.statuses[job_id] = FrameImageJobStatus(status="queued")
        if self.submit_entered is not None:
            self.submit_entered.set()
        if self.submit_gate is not None:
            await self.submit_gate.wait()
        return job_id

    async def status(self, job_id: str) -> FrameImageJobStatus | None:
        return self.statuses.get(job_id)

    async def purge_output(self, job_id: str) -> None:
        self.purged.append(job_id)


@pytest.fixture()
def fake_frame_image() -> Iterator[FakeFrameImage]:
    from modules.image.internal_image import InternalImageGeneration

    fake = FakeFrameImage()
    reset_frame_image_generation()
    register_frame_image_generation(fake)
    try:
        yield fake
    finally:
        reset_frame_image_generation()
        register_frame_image_generation(InternalImageGeneration())


def _me(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get("/api/v1/identity/me", headers=headers)
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


def _frame_slot_payload(
    key: str,
    *,
    position: int,
    target_slot_keys: list[str],
    label: str,
    prompt: str,
) -> dict[str, Any]:
    return {
        "key": key,
        "type": "image",
        "binding": "user",
        "refMode": "mixed",
        "minCount": 1,
        "maxCount": 1,
        "position": position,
        "label": label,
        "frame": {
            "videoSlotKey": "source",
            "timeSec": 1.0,
            "targetSlotKeys": target_slot_keys,
            "prompt": prompt,
        },
    }


def _frame_template(
    client: TestClient,
    headers: dict[str, str],
    *,
    candidate_count: int = 3,
    with_second_frame: bool = False,
) -> tuple[str, str, str, str]:
    video, first, second = spec_media(client, headers)
    draft = spec_draft(video, first, second)
    extra = ""
    if with_second_frame:
        draft["slots"].append(
            {
                "key": "extra",
                "type": "image",
                "binding": "user",
                "tagIds": [SPEC_TAG],
                "minCount": 1,
                "maxCount": 1,
                "position": 3,
                "label": "副图",
            }
        )
        extra = " {{slot:extra}}"
    draft["prompt"] = (
        f"{draft['prompt']}{extra}\n{{{{slot:frame_1}}}}"
        + (" {{slot:frame_2}}" if with_second_frame else "")
    )
    draft["frameCandidateCount"] = candidate_count
    draft["frameImageModel"] = IMAGE_MODEL
    base = 4 if with_second_frame else 3
    draft["slots"].append(
        _frame_slot_payload(
            "frame_1",
            position=base,
            target_slot_keys=["hero"],
            label="帧替换",
            prompt="把背景换成海边",
        )
    )
    if with_second_frame:
        draft["slots"].append(
            _frame_slot_payload(
                "frame_2",
                position=base + 1,
                target_slot_keys=["extra"],
                label="帧替换2",
                prompt="把细节换成红色",
            )
        )
    spec_save(client, headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    return str(draft["key"]), video, first, second


def _create_batch(
    client: TestClient,
    headers: dict[str, str],
    key: str,
    slot_values: dict[str, list[str]],
    **extra: Any,
) -> Any:
    return client.post(
        f"{API}/{key}/frame-batches",
        json={"slotValues": slot_values, **extra},
        headers=headers,
    )


def _batch(client: TestClient, headers: dict[str, str], key: str, batch_id: str) -> dict[str, Any]:
    response = client.get(f"{API}/{key}/frame-batches/{batch_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _run_worker(batch_id: str) -> None:
    asyncio.run(run_frame_batch(Job(name=FRAME_BATCH_JOB, payload={"id": batch_id})))


def _storage_get(key: str) -> bytes:
    async def run() -> bytes:
        return await get_storage().get(key)

    return asyncio.run(run())


def _asset_storage_key(asset_id: str) -> str:
    async def run() -> str:
        async with get_session_factory()() as session:
            row = await session.get(LibraryAsset, asset_id)
            assert row is not None
            return row.storage_key

    return asyncio.run(run())


def _set_asset_duration(asset_id: str, duration: float) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(LibraryAsset, asset_id)
            assert row is not None
            row.duration = duration
            await session.commit()

    asyncio.run(run())


def _update_batch(batch_id: str, **values: Any) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TemplateFrameBatch, batch_id)
            assert row is not None
            for key, value in values.items():
                setattr(row, key, value)
            await session.commit()

    asyncio.run(run())


def _update_candidate(candidate_id: str, **values: Any) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TemplateFrameCandidate, candidate_id)
            assert row is not None
            for key, value in values.items():
                setattr(row, key, value)
            await session.commit()

    asyncio.run(run())


def _candidate_row(candidate_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(TemplateFrameCandidate, candidate_id)
            assert row is not None
            return {
                "status": row.status,
                "image_job_id": row.image_job_id,
                "storage_key": row.storage_key,
                "attempts": row.attempts,
                "error": row.error,
            }

    return asyncio.run(run())


def _batch_row(batch_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(TemplateFrameBatch, batch_id)
            assert row is not None
            return {
                "status": row.status,
                "error": row.error,
                "selections": row.selections_json,
            }

    return asyncio.run(run())


def _succeed_job(fake: FakeFrameImage, job_id: str) -> tuple[str, bytes]:
    key = f"images/candidate-{uuid4().hex}.png"
    data = png_bytes(color="#" + uuid4().hex[:6], size=(48, 32))
    put_blob(key, data, "image/png")
    fake.statuses[job_id] = FrameImageJobStatus(
        status="succeeded", output_key=key, mime_type="image/png"
    )
    return key, data


def _create_succeeded_batch(
    client: TestClient,
    headers: dict[str, str],
    fake: FakeFrameImage,
    *,
    candidate_count: int = 3,
) -> dict[str, Any]:
    key, video, first, second = _frame_template(
        client, headers, candidate_count=candidate_count
    )
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])
    _run_worker(batch_id)
    assert len(fake.submitted) == candidate_count
    for job_id, _ in fake.submitted:
        _succeed_job(fake, job_id)
    asyncio.run(reconcile_frame_batches())
    done = _batch(client, headers, key, batch_id)
    assert done["status"] == "succeeded", done
    return {
        "key": key,
        "video": video,
        "first": first,
        "second": second,
        "batch": done,
        "batch_id": batch_id,
    }


# --------------------------------------------------------------------------- #
# 1. 主链路：创建 → worker → 对账 → 选择 → 编译 → 候选图流
# --------------------------------------------------------------------------- #
def test_create_worker_reconcile_select_compile_and_stream(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, video, first, _second = _frame_template(client, headers, candidate_count=3)
    owner = _me(client, headers)

    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["status"] == "queued"
    assert (data["specKey"], data["specVersion"]) == (key, 1)
    assert data["imageModel"] == IMAGE_MODEL
    assert data["candidateCount"] == 3
    assert data["ownerId"] == owner
    assert data["expiresAt"]
    batch_id = str(data["id"])
    assert len(data["frames"]) == 1
    frame = data["frames"][0]
    assert (frame["frameSlotKey"], frame["frameIndex"], frame["targetSlotKeys"]) == (
        "frame_1",
        0,
        ["hero"],
    )
    assert frame["timeSec"] == 1.0
    assert frame["prompt"] == "把背景换成海边"
    assert [c["status"] for c in frame["candidates"]] == ["pending"] * 3
    assert [c["candidateIndex"] for c in frame["candidates"]] == [0, 1, 2]

    listed = client.get(f"{API}/{key}/frame-batches", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["data"]] == [batch_id]

    _run_worker(batch_id)
    assert len(fake_frame_image.submitted) == 3
    frame_key = f"template-frames/{batch_id}/frame_1.jpg"
    assert blob_exists(frame_key), "worker 抽出的帧源必须落在批次自己的对象 key"
    assert _storage_get(frame_key).startswith(b"\xff\xd8")

    running = _batch(client, headers, key, batch_id)
    assert running["status"] == "running"
    cands = running["frames"][0]["candidates"]
    assert [c["status"] for c in cands] == ["queued"] * 3
    assert {c["imageJobId"] for c in cands} == {
        job_id for job_id, _ in fake_frame_image.submitted
    }

    first_target_key = _asset_storage_key(first)
    for _job_id, request in fake_frame_image.submitted:
        assert request.owner_id == owner
        assert request.model == IMAGE_MODEL
        assert request.prompt == compose_frame_prompt("把背景换成海边")
        assert request.name == "帧候选"
        assert request.params.get("size") == "1024x1024"
        assert [ref.id for ref in request.references] == ["frame:frame_1", "ref:hero"]
        assert request.references[0].storage_key == frame_key
        assert request.references[0].mime_type == "image/jpeg"
        assert request.references[1].storage_key == first_target_key
        assert request.references[1].mime_type == "image/png"

    # 还没生成成功的候选不能被选。
    early = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/select",
        json={"selections": {"frame_1": cands[0]["id"]}},
        headers=headers,
    )
    assert early.status_code == 400, early.text
    assert "尚未生成成功" in early.json()["message"]

    unknown_slot = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/select",
        json={"selections": {"bogus": cands[0]["id"]}},
        headers=headers,
    )
    assert unknown_slot.status_code == 400
    assert "未知帧槽位" in unknown_slot.json()["message"]

    unknown_candidate = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/select",
        json={"selections": {"frame_1": "no-such-candidate"}},
        headers=headers,
    )
    assert unknown_candidate.status_code == 400
    assert "候选帧不存在" in unknown_candidate.json()["message"]

    outputs: dict[str, tuple[str, bytes]] = {}
    for job_id, _ in fake_frame_image.submitted:
        outputs[job_id] = _succeed_job(fake_frame_image, job_id)
    asyncio.run(reconcile_frame_batches())

    done = _batch(client, headers, key, batch_id)
    assert done["status"] == "succeeded"
    assert done["error"] == ""
    done_cands = done["frames"][0]["candidates"]
    assert [c["status"] for c in done_cands] == ["succeeded"] * 3
    for cand in done_cands:
        assert (cand["mimeType"], cand["width"], cand["height"]) == ("image/png", 48, 32)
        _out_key, out_bytes = outputs[cand["imageJobId"]]
        assert cand["sizeBytes"] == len(out_bytes)

    chosen = done_cands[0]
    stream = client.get(
        f"{API}/{key}/frame-batches/{batch_id}/candidates/{chosen['id']}/image",
        headers=headers,
    )
    assert stream.status_code == 200, stream.text
    assert stream.headers["content-type"].startswith("image/png")
    assert stream.headers["cache-control"] == "private, max-age=300"
    assert stream.headers["x-content-type-options"] == "nosniff"
    assert stream.content == outputs[chosen["imageJobId"]][1]

    other = spec_headers(client)
    denied_stream = client.get(
        f"{API}/{key}/frame-batches/{batch_id}/candidates/{chosen['id']}/image",
        headers=other,
    )
    assert denied_stream.status_code == 404, denied_stream.text
    denied_batch = client.get(f"{API}/{key}/frame-batches/{batch_id}", headers=other)
    assert denied_batch.status_code == 404, denied_batch.text
    other_list = client.get(f"{API}/{key}/frame-batches", headers=other)
    assert other_list.status_code == 200
    assert other_list.json()["data"] == []

    selected = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/select",
        json={"selections": {"frame_1": chosen["id"]}},
        headers=headers,
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["data"]["selections"] == {"frame_1": chosen["id"]}
    assert _batch(client, headers, key, batch_id)["selections"] == {"frame_1": chosen["id"]}

    compiled = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first]},
            "frameSelections": {"frame_1": chosen["id"]},
        },
        headers=headers,
    )
    assert compiled.status_code == 200, compiled.text
    out = compiled.json()["data"]
    assert out["frameReferenceIds"] == [chosen["id"]]
    assert set(out["referenceLibraryIds"]) == {video, first}
    frame_slot = next(slot for slot in out["slots"] if slot["key"] == "frame_1")
    assert frame_slot["assetIds"] == [chosen["id"]]
    assert frame_slot["tokens"] == ["{{Mixed 3}}"]
    assert "{{Mixed 3}}" in out["prompt"]


def test_two_frame_slots_submit_k_candidates_per_frame(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, _video, first, second = _frame_template(
        client, headers, candidate_count=3, with_second_frame=True
    )
    created = _create_batch(client, headers, key, {"hero": [first], "extra": [second]})
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    batch_id = str(data["id"])
    assert len(data["frames"]) == 2
    assert [f["frameSlotKey"] for f in data["frames"]] == ["frame_1", "frame_2"]
    assert [f["frameIndex"] for f in data["frames"]] == [0, 1]
    assert [len(f["candidates"]) for f in data["frames"]] == [3, 3]

    _run_worker(batch_id)
    assert len(fake_frame_image.submitted) == 6
    by_frame: dict[str, set[str]] = {"frame_1": set(), "frame_2": set()}
    for _job_id, request in fake_frame_image.submitted:
        refs = [ref.id for ref in request.references]
        if refs == ["frame:frame_1", "ref:hero"]:
            by_frame["frame_1"].add(request.prompt)
        elif refs == ["frame:frame_2", "ref:extra"]:
            by_frame["frame_2"].add(request.prompt)
        else:  # pragma: no cover - 失败时给出可读信息
            raise AssertionError(f"意外的参考顺序：{refs}")
    assert by_frame["frame_1"] == {compose_frame_prompt("把背景换成海边")}
    assert by_frame["frame_2"] == {compose_frame_prompt("把细节换成红色")}
    assert blob_exists(f"template-frames/{batch_id}/frame_1.jpg")
    assert blob_exists(f"template-frames/{batch_id}/frame_2.jpg")

    for job_id, _ in fake_frame_image.submitted:
        _succeed_job(fake_frame_image, job_id)
    asyncio.run(reconcile_frame_batches())
    done = _batch(client, headers, key, batch_id)
    assert done["status"] == "succeeded"
    frame_1_candidate = done["frames"][0]["candidates"][0]["id"]
    frame_2_candidate = done["frames"][1]["candidates"][0]["id"]

    incomplete = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first], "extra": [second]},
            "frameSelections": {"frame_1": frame_1_candidate},
        },
        headers=headers,
    )
    assert incomplete.status_code == 400, incomplete.text
    assert "请为每个帧插槽选择候选帧" in incomplete.json()["message"]

    compiled = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first], "extra": [second]},
            "frameSelections": {
                "frame_1": frame_1_candidate,
                "frame_2": frame_2_candidate,
            },
        },
        headers=headers,
    )
    assert compiled.status_code == 200, compiled.text
    out = compiled.json()["data"]
    assert out["frameReferenceIds"] == [frame_1_candidate, frame_2_candidate]
    tokens = {
        slot["key"]: slot["tokens"] for slot in out["slots"] if slot["key"].startswith("frame_")
    }
    assert tokens == {"frame_1": ["{{Mixed 4}}"], "frame_2": ["{{Mixed 5}}"]}


# --------------------------------------------------------------------------- #
# 2. 编译期帧选择校验（归属 / 过期 / 失败 / 缺失）
# --------------------------------------------------------------------------- #
def test_compile_rejects_other_owner_expired_failed_and_missing(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    owner_h = spec_headers(client)
    other_h = spec_headers(client)
    key, _video, first, _second = _frame_template(client, owner_h, candidate_count=3)
    created = _create_batch(client, owner_h, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])
    _run_worker(batch_id)
    for job_id, _ in fake_frame_image.submitted:
        _succeed_job(fake_frame_image, job_id)
    asyncio.run(reconcile_frame_batches())
    done = _batch(client, owner_h, key, batch_id)
    candidate_id = done["frames"][0]["candidates"][0]["id"]

    missing = client.post(
        f"{API}/{key}/compile",
        json={"slotValues": {"hero": [first]}},
        headers=owner_h,
    )
    assert missing.status_code == 400, missing.text
    assert "请为每个帧插槽选择候选帧" in missing.json()["message"]

    unknown_key = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first]},
            "frameSelections": {"bogus": candidate_id},
        },
        headers=owner_h,
    )
    assert unknown_key.status_code == 400
    assert "未知帧槽位" in unknown_key.json()["message"]

    unknown_id = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first]},
            "frameSelections": {"frame_1": "missing-candidate"},
        },
        headers=owner_h,
    )
    assert unknown_id.status_code == 400
    assert "不存在或已失效" in unknown_id.json()["message"]

    other_owner = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first]},
            "frameSelections": {"frame_1": candidate_id},
        },
        headers=other_h,
    )
    assert other_owner.status_code == 403, other_owner.text
    assert "无权使用" in other_owner.json()["message"]

    # 过期：批次仍在，但有效期已过 → 400（不是 500）。
    _update_batch(batch_id, expires_at=datetime.now(UTC) - timedelta(seconds=10))
    expired = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first]},
            "frameSelections": {"frame_1": candidate_id},
        },
        headers=owner_h,
    )
    assert expired.status_code == 400, expired.text
    assert "已过期" in expired.json()["message"]

    # 失败候选：另起一个批次，生图失败 → 400「尚未生成成功」。
    second_batch = _create_batch(client, owner_h, key, {"hero": [first]})
    assert second_batch.status_code == 201, second_batch.text
    failed_batch_id = str(second_batch.json()["data"]["id"])
    fake_frame_image.fail_submit = False
    _run_worker(failed_batch_id)
    for new_job_id, _ in fake_frame_image.submitted[-3:]:
        fake_frame_image.statuses[new_job_id] = FrameImageJobStatus(
            status="failed", error="上游失败"
        )
    asyncio.run(reconcile_frame_batches())
    failed_batch = _batch(client, owner_h, key, failed_batch_id)
    assert failed_batch["status"] == "failed"
    failed_candidate_id = failed_batch["frames"][0]["candidates"][0]["id"]
    failed_compile = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [first]},
            "frameSelections": {"frame_1": failed_candidate_id},
        },
        headers=owner_h,
    )
    assert failed_compile.status_code == 400, failed_compile.text
    assert "尚未生成成功" in failed_compile.json()["message"]


# --------------------------------------------------------------------------- #
# 3. 丢弃 / 过期回收：清 blob + 阻止后续使用
# --------------------------------------------------------------------------- #
def test_discard_purges_blobs_and_invalidates_candidate(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    setup = _create_succeeded_batch(client, headers, fake_frame_image)
    key, batch_id = setup["key"], setup["batch_id"]
    batch = setup["batch"]
    candidate = batch["frames"][0]["candidates"][0]
    job_id = candidate["imageJobId"]
    candidate_blob = _candidate_row(candidate["id"])["storage_key"]
    frame_blob = f"template-frames/{batch_id}/frame_1.jpg"
    assert blob_exists(candidate_blob) and blob_exists(frame_blob)

    other = spec_headers(client)
    for method, path, body in (
        ("delete", f"{API}/{key}/frame-batches/{batch_id}", None),
        ("post", f"{API}/{key}/frame-batches/{batch_id}/select", {"selections": {}}),
        ("post", f"{API}/{key}/frame-batches/{batch_id}/retry", {}),
    ):
        if method == "delete":
            resp = client.delete(path, headers=other)
        else:
            resp = client.post(path, json=body, headers=other)
        assert resp.status_code == 404, (path, resp.status_code, resp.text)

    discarded = client.delete(f"{API}/{key}/frame-batches/{batch_id}", headers=headers)
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["data"] is None

    after = _batch(client, headers, key, batch_id)
    assert after["status"] == "discarded"
    assert job_id in fake_frame_image.purged
    assert not blob_exists(candidate_blob), "丢弃要清候选 blob"
    assert not blob_exists(frame_blob), "丢弃要清抽帧源 blob"
    assert _candidate_row(candidate["id"])["storage_key"] == ""

    stream = client.get(
        f"{API}/{key}/frame-batches/{batch_id}/candidates/{candidate['id']}/image",
        headers=headers,
    )
    assert stream.status_code == 404
    select = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/select",
        json={"selections": {"frame_1": candidate["id"]}},
        headers=headers,
    )
    assert select.status_code == 400
    assert "已过期或已丢弃" in select.json()["message"]
    retry = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={},
        headers=headers,
    )
    assert retry.status_code == 400
    assert "已过期或已丢弃" in retry.json()["message"]
    compile_resp = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [setup["first"]]},
            "frameSelections": {"frame_1": candidate["id"]},
        },
        headers=headers,
    )
    assert compile_resp.status_code == 400, compile_resp.text
    assert "已失效" in compile_resp.json()["message"]
    listed = client.get(f"{API}/{key}/frame-batches", headers=headers)
    assert batch_id not in {item["id"] for item in listed.json()["data"]}


def test_expired_batch_is_hidden_and_reclaim_cleans_storage(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    setup = _create_succeeded_batch(client, headers, fake_frame_image)
    key, batch_id = setup["key"], setup["batch_id"]
    candidate = setup["batch"]["frames"][0]["candidates"][0]
    job_id = candidate["imageJobId"]
    candidate_blob = _candidate_row(candidate["id"])["storage_key"]
    frame_blob = f"template-frames/{batch_id}/frame_1.jpg"
    _update_batch(batch_id, expires_at=datetime.now(UTC) - timedelta(seconds=10))

    listed = client.get(f"{API}/{key}/frame-batches", headers=headers)
    assert batch_id not in {item["id"] for item in listed.json()["data"]}
    stream = client.get(
        f"{API}/{key}/frame-batches/{batch_id}/candidates/{candidate['id']}/image",
        headers=headers,
    )
    assert stream.status_code == 404
    select = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/select",
        json={"selections": {"frame_1": candidate["id"]}},
        headers=headers,
    )
    assert select.status_code == 400
    assert "已过期或已丢弃" in select.json()["message"]
    compiled = client.post(
        f"{API}/{key}/compile",
        json={
            "slotValues": {"hero": [setup["first"]]},
            "frameSelections": {"frame_1": candidate["id"]},
        },
        headers=headers,
    )
    assert compiled.status_code == 400, compiled.text
    assert "已过期" in compiled.json()["message"]

    asyncio.run(reclaim_frame_batches())
    assert _batch_row(batch_id)["status"] == "expired"
    assert job_id in fake_frame_image.purged
    assert not blob_exists(candidate_blob)
    assert not blob_exists(frame_blob)
    assert _candidate_row(candidate["id"])["storage_key"] == ""

    # 回收幂等：再跑一轮不报错、状态保持。
    asyncio.run(reclaim_frame_batches())
    assert _batch_row(batch_id)["status"] == "expired"


# --------------------------------------------------------------------------- #
# 4. 部分失败重试 + 重试上限
# --------------------------------------------------------------------------- #
def test_reconcile_marks_stale_candidate_as_timeout(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])
    cands = created.json()["data"]["frames"][0]["candidates"]
    _run_worker(batch_id)
    running = _batch(client, headers, key, batch_id)
    job_ids = [c["imageJobId"] for c in running["frames"][0]["candidates"]]
    for job_id in job_ids:
        fake_frame_image.statuses[job_id] = FrameImageJobStatus(status="running")
    stale_at = datetime.now(UTC) - timedelta(seconds=700)
    for cand in cands:
        _update_candidate(cand["id"], updated_at=stale_at)

    asyncio.run(reconcile_frame_batches())

    timed_out = _batch(client, headers, key, batch_id)
    assert timed_out["status"] == "failed"
    for cand in timed_out["frames"][0]["candidates"]:
        assert cand["status"] == "failed"
        assert cand["error"] == "生成超时"

    retried = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={},
        headers=headers,
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["status"] == "running"
    cleanup = client.delete(f"{API}/{key}/frame-batches/{batch_id}", headers=headers)
    assert cleanup.status_code == 200, cleanup.text


def test_partial_failure_retries_only_failed_candidate(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])
    _run_worker(batch_id)
    assert len(fake_frame_image.submitted) == 3
    first_job = fake_frame_image.submitted[0][0]
    second_job = fake_frame_image.submitted[1][0]
    third_job = fake_frame_image.submitted[2][0]
    _succeed_job(fake_frame_image, first_job)
    _succeed_job(fake_frame_image, second_job)
    fake_frame_image.statuses[third_job] = FrameImageJobStatus(
        status="failed", error="上游生成失败"
    )
    asyncio.run(reconcile_frame_batches())

    partial = _batch(client, headers, key, batch_id)
    assert partial["status"] == "partial"
    assert "可重试" in partial["error"]
    cands = partial["frames"][0]["candidates"]
    succeeded = [c for c in cands if c["status"] == "succeeded"]
    failed = next(c for c in cands if c["status"] == "failed")
    assert len(succeeded) == 2
    assert failed["error"] == "上游生成失败"

    retry_succeeded = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={"candidateIds": [succeeded[0]["id"]]},
        headers=headers,
    )
    assert retry_succeeded.status_code == 400
    assert "只能重试失败的候选帧" in retry_succeeded.json()["message"]

    retry_unknown = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={"candidateIds": ["no-such-candidate"]},
        headers=headers,
    )
    assert retry_unknown.status_code == 400
    assert "不存在或不属于该批次" in retry_unknown.json()["message"]

    retried = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={},
        headers=headers,
    )
    assert retried.status_code == 200, retried.text
    body = retried.json()["data"]
    assert body["status"] == "running"
    retried_failed = next(c for c in body["frames"][0]["candidates"] if c["id"] == failed["id"])
    assert retried_failed["status"] == "pending"
    assert retried_failed["attempts"] == 1
    assert retried_failed["error"] == ""
    assert retried_failed["imageJobId"] is None
    other = next(c for c in body["frames"][0]["candidates"] if c["id"] == succeeded[0]["id"])
    assert other["status"] == "succeeded"

    _run_worker(batch_id)
    assert len(fake_frame_image.submitted) == 4
    new_job_id, new_request = fake_frame_image.submitted[-1]
    assert new_request.prompt == compose_frame_prompt("把背景换成海边")
    _succeed_job(fake_frame_image, new_job_id)
    asyncio.run(reconcile_frame_batches())

    done = _batch(client, headers, key, batch_id)
    assert done["status"] == "succeeded"
    assert done["error"] == ""
    final_cands = {c["id"]: c for c in done["frames"][0]["candidates"]}
    assert final_cands[failed["id"]]["status"] == "succeeded"
    assert final_cands[failed["id"]]["attempts"] == 1
    assert final_cands[succeeded[0]["id"]]["imageJobId"] == first_job
    assert final_cands[succeeded[1]["id"]]["imageJobId"] == second_job


def test_retry_cap_and_batch_state_validation(
    client: TestClient, fake_frame_image: FakeFrameImage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "template_frame_max_retries", 1)
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    fake_frame_image.fail_submit = True
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])
    candidate_id = created.json()["data"]["frames"][0]["candidates"][0]["id"]

    _run_worker(batch_id)
    failed = _batch(client, headers, key, batch_id)
    assert failed["status"] == "failed"
    failed_candidate = failed["frames"][0]["candidates"][0]
    assert failed_candidate["status"] == "failed"
    assert failed_candidate["attempts"] == 0
    assert "fake vendor down" in failed_candidate["error"]

    first_retry = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={"candidateIds": [candidate_id]},
        headers=headers,
    )
    assert first_retry.status_code == 200, first_retry.text
    assert first_retry.json()["data"]["status"] == "running"
    assert _candidate_row(candidate_id)["attempts"] == 1

    running_retry = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={},
        headers=headers,
    )
    assert running_retry.status_code == 400
    assert "只有部分失败或失败的批次可以重试" in running_retry.json()["message"]

    _run_worker(batch_id)
    again = _batch(client, headers, key, batch_id)
    assert again["status"] == "failed"
    assert again["frames"][0]["candidates"][0]["attempts"] == 1

    capped = client.post(
        f"{API}/{key}/frame-batches/{batch_id}/retry",
        json={"candidateIds": [candidate_id]},
        headers=headers,
    )
    assert capped.status_code == 400, capped.text
    assert "重试次数已达上限" in capped.json()["message"]

    # 成功批次不能再重试（没有失败候选可重试）。
    fake_frame_image.fail_submit = False
    ok = _create_succeeded_batch(client, headers, fake_frame_image)
    ok_retry = client.post(
        f"{API}/{ok['key']}/frame-batches/{ok['batch_id']}/retry",
        json={},
        headers=headers,
    )
    assert ok_retry.status_code == 400
    assert "只有部分失败或失败的批次可以重试" in ok_retry.json()["message"]


# --------------------------------------------------------------------------- #
# 5. 创建校验 / 配额 / 限流 / 权限
# --------------------------------------------------------------------------- #
def test_create_batch_validation(client: TestClient) -> None:
    headers = spec_headers(client)
    # 不含帧插槽的模板
    video, first, second = spec_media(client, headers)
    plain = spec_draft(video, first, second)
    spec_save(client, headers, plain)
    published = client.post(f"{API}/{plain['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    no_frame = _create_batch(client, headers, str(plain["key"]), {})
    assert no_frame.status_code == 400
    assert "不含帧插槽" in no_frame.json()["message"]

    key, video, first, second = _frame_template(client, headers, candidate_count=3)

    missing_target = _create_batch(client, headers, key, {})
    assert missing_target.status_code == 400
    assert "请先为参考图槽位「主图」选择素材" in missing_target.json()["message"]

    too_many = _create_batch(client, headers, key, {"hero": [first, second]})
    assert too_many.status_code == 400
    assert "只能选择 1 张素材" in too_many.json()["message"]

    unknown_asset = _create_batch(client, headers, key, {"hero": ["missing-asset"]})
    assert unknown_asset.status_code == 400
    assert "参考素材不存在或已被删除" in unknown_asset.json()["message"]

    other_h = spec_headers(client)
    private = upload(
        client, f"private-{suffix()}.png", "image", template_png_bytes(), headers=other_h
    )
    forbidden = _create_batch(client, headers, key, {"hero": [str(private["id"])]})
    assert forbidden.status_code == 403, forbidden.text
    assert "无权限使用这些参考素材" in forbidden.json()["message"]

    trashed = upload(
        client, f"trash-{suffix()}.png", "image", template_png_bytes(), headers=headers
    )
    deleted = client.delete(f"/api/v1/library/assets/{trashed['id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    trashed_target = _create_batch(client, headers, key, {"hero": [str(trashed["id"])]})
    assert trashed_target.status_code == 400, trashed_target.text
    assert "不可用（在回收站" in trashed_target.json()["message"]

    unknown_version = _create_batch(client, headers, key, {"hero": [first]}, version=99)
    assert unknown_version.status_code == 404, unknown_version.text
    unknown_template = _create_batch(client, headers, "no-such-template", {"hero": [first]})
    assert unknown_template.status_code == 404, unknown_template.text

    # 时间点超过视频时长：发布后才把原视频时长改短，验证创建时的复核分支。
    time_key, time_video, time_first, _ = _frame_template(client, headers, candidate_count=3)
    _set_asset_duration(time_video, 0.5)
    out_of_range = _create_batch(client, headers, time_key, {"hero": [time_first]})
    assert out_of_range.status_code == 400, out_of_range.text
    assert "超出参考视频时长" in out_of_range.json()["message"]

    disabled = client.post(f"{API}/{key}/disable", headers=headers)
    assert disabled.status_code == 200, disabled.text
    off = _create_batch(client, headers, key, {"hero": [first]})
    assert off.status_code == 409, off.text
    assert "已停用" in off.json()["message"]

    admin = admin_headers(client)
    _, weak_h = make_user(client, admin, [])
    denied = client.post(
        f"{API}/{key}/frame-batches",
        json={"slotValues": {"hero": [first]}},
        headers=weak_h,
    )
    assert denied.status_code == 403, denied.text


def test_active_batch_quota_and_discard_releases_slot(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "template_frame_max_active_batches_per_user", 1)
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)

    first_create = _create_batch(client, headers, key, {"hero": [first]})
    assert first_create.status_code == 201, first_create.text
    first_batch = str(first_create.json()["data"]["id"])

    blocked = _create_batch(client, headers, key, {"hero": [first]})
    assert blocked.status_code == 429, blocked.text
    assert "已有 1 个候选帧批次" in blocked.json()["message"]

    discarded = client.delete(f"{API}/{key}/frame-batches/{first_batch}", headers=headers)
    assert discarded.status_code == 200, discarded.text
    again = _create_batch(client, headers, key, {"hero": [first]})
    assert again.status_code == 201, again.text
    _update_batch(str(again.json()["data"]["id"]), status="discarded")


def test_frame_batch_write_rate_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    monkeypatch.setattr(settings, "rate_limit_overrides", '{"template_pack.frame_batch": 2}')
    reset_rate_limits()
    try:
        created = _create_batch(client, headers, key, {"hero": [first]})
        assert created.status_code == 201, created.text
        blocked = _create_batch(client, headers, key, {"hero": [first]})
        assert blocked.status_code == 429, blocked.text
        details = blocked.json()["details"]
        assert details["scope"] == "template_pack.frame_batch"
        assert details["limit"] == 2
        _update_batch(str(created.json()["data"]["id"]), status="discarded")
    finally:
        reset_rate_limits()


def test_frame_batches_require_read_permission(client: TestClient) -> None:
    admin = admin_headers(client)
    _, weak_h = make_user(client, admin, [])
    response = client.get(f"{API}/any-key/frame-batches", headers=weak_h)
    assert response.status_code == 403, response.text


# --------------------------------------------------------------------------- #
# 6. 失败语义：未装配端口 fail-closed
# --------------------------------------------------------------------------- #
def test_unregistered_frame_image_port_fails_batch(client: TestClient) -> None:
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])

    reset_frame_image_generation()
    try:
        _run_worker(batch_id)
        failed = _batch(client, headers, key, batch_id)
        assert failed["status"] == "failed"
        assert failed["error"] == "生图能力未装配"
        candidate = failed["frames"][0]["candidates"][0]
        assert candidate["status"] == "failed"
        assert "生图能力未装配" in candidate["error"]
    finally:
        from modules.image.internal_image import InternalImageGeneration

        reset_frame_image_generation()
        register_frame_image_generation(InternalImageGeneration())


def test_unregistered_frame_candidate_resolver_fails_closed() -> None:
    from core.exceptions import Unavailable
    from core.ports.frame_candidates import (
        get_frame_reference_resolver,
        register_frame_reference_resolver,
        reset_frame_reference_resolver,
    )
    from modules.template_pack.frame_service import SpecFrameReferenceResolver

    reset_frame_reference_resolver()
    try:
        with pytest.raises(Unavailable):
            get_frame_reference_resolver()
    finally:
        register_frame_reference_resolver(SpecFrameReferenceResolver())

def _multi_target_template(
    client: TestClient, headers: dict[str, str]
) -> tuple[str, str, str, str]:
    video, first, second = spec_media(client, headers)
    draft = spec_draft(video, first, second)
    draft["slots"].append(
        {
            "key": "extra",
            "type": "image",
            "binding": "user",
            "tagIds": [SPEC_TAG],
            "minCount": 1,
            "maxCount": 1,
            "position": 3,
            "label": "副图",
        }
    )
    draft["prompt"] = f"{draft['prompt']} {{{{slot:extra}}}}\n{{{{slot:frame_1}}}}"
    draft["frameCandidateCount"] = 1
    draft["frameImageModel"] = IMAGE_MODEL
    draft["slots"].append(
        _frame_slot_payload(
            "frame_1",
            position=4,
            target_slot_keys=["hero", "extra"],
            label="帧替换多参考",
            prompt="把背景换成海边",
        )
    )
    spec_save(client, headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    return str(draft["key"]), video, first, second


def test_multi_target_references_keep_slot_order(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, _video, first, second = _multi_target_template(client, headers)

    missing = _create_batch(client, headers, key, {"hero": [first]})
    assert missing.status_code == 400, missing.text
    assert "副图" in missing.json()["message"]

    created = _create_batch(client, headers, key, {"hero": [first], "extra": [second]})
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["frames"][0]["targetSlotKeys"] == ["hero", "extra"]
    batch_id = str(data["id"])

    _run_worker(batch_id)
    assert len(fake_frame_image.submitted) == 1
    _job, request = fake_frame_image.submitted[0]
    assert [ref.id for ref in request.references] == ["frame:frame_1", "ref:hero", "ref:extra"]
    assert request.references[0].storage_key == f"template-frames/{batch_id}/frame_1.jpg"
    assert request.references[1].storage_key == _asset_storage_key(first)
    assert request.references[2].storage_key == _asset_storage_key(second)
    assert request.prompt == compose_frame_prompt("把背景换成海边", 2)
    assert "{{Mixed 2}}、{{Mixed 3}}" in request.prompt


def test_duplicate_target_images_are_deduped_before_prompt(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    """两个目标槽填了同一张图：按内容去重后只传一张，提示词也只写 Mixed 2。"""
    headers = spec_headers(client)
    key, _video, first, _second = _multi_target_template(client, headers)
    created = _create_batch(client, headers, key, {"hero": [first], "extra": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])

    _run_worker(batch_id)
    assert len(fake_frame_image.submitted) == 1
    _job, request = fake_frame_image.submitted[0]
    assert [ref.id for ref in request.references] == ["frame:frame_1", "ref:hero"]
    assert request.prompt == compose_frame_prompt("把背景换成海边", 1)
    assert "{{Mixed 3}}" not in request.prompt


def test_multi_target_references_check_model_max_references(
    client: TestClient, fake_frame_image: FakeFrameImage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """参考图张数按所选生图模型声明的 max_references 校验，不只认 Agnes 的 4 张。"""
    from dataclasses import replace

    from modules.template_pack import frame_service

    headers = spec_headers(client)
    key, _video, first, second = _multi_target_template(client, headers)
    real = frame_service.image_model_catalog()[IMAGE_MODEL]
    monkeypatch.setattr(
        frame_service,
        "image_model_catalog",
        lambda: {IMAGE_MODEL: replace(real, max_references=2)},
    )
    rejected = _create_batch(client, headers, key, {"hero": [first], "extra": [second]})
    assert rejected.status_code == 400, rejected.text
    assert "最多接受 2 张" in rejected.json()["message"]


# --------------------------------------------------------------------------- #
# 6. 并发提交：同一候选只允许一次付费生图提交（2026-12-27 审查 P2-19）
# --------------------------------------------------------------------------- #
def test_concurrent_frame_batch_runs_submit_each_candidate_once(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])

    async def race() -> None:
        entered = asyncio.Event()
        gate = asyncio.Event()
        fake_frame_image.submit_entered = entered
        fake_frame_image.submit_gate = gate
        job = Job(name=FRAME_BATCH_JOB, payload={"id": batch_id})
        first_run = asyncio.create_task(run_frame_batch(job))
        await asyncio.wait_for(entered.wait(), timeout=5)
        second_run = asyncio.create_task(run_frame_batch(job))
        deadline = asyncio.get_running_loop().time() + 2.0
        while len(fake_frame_image.submitted) < 2 and not second_run.done():
            if asyncio.get_running_loop().time() >= deadline:
                break
            await asyncio.sleep(0.02)
        gate.set()
        results = await asyncio.gather(first_run, second_run, return_exceptions=True)
        errors = [item for item in results if isinstance(item, BaseException)]
        assert errors == [], errors
        fake_frame_image.submit_entered = None
        fake_frame_image.submit_gate = None

    asyncio.run(race())
    # 修复前两个并发调用各提交 3 个候选（共 6 次付费生图）；修复后每个候选只提交一次。
    assert len(fake_frame_image.submitted) == 3
    batch = _batch(client, headers, key, batch_id)
    job_ids = [c["imageJobId"] for c in batch["frames"][0]["candidates"]]
    assert None not in job_ids
    assert sorted(job_ids) == sorted(job_id for job_id, _ in fake_frame_image.submitted)


def test_reconcile_recovers_stale_submitting_candidates(
    client: TestClient, fake_frame_image: FakeFrameImage
) -> None:
    headers = spec_headers(client)
    key, _video, first, _second = _frame_template(client, headers, candidate_count=3)
    created = _create_batch(client, headers, key, {"hero": [first]})
    assert created.status_code == 201, created.text
    batch_id = str(created.json()["data"]["id"])
    cands = created.json()["data"]["frames"][0]["candidates"]
    stale_at = datetime.now(UTC) - timedelta(seconds=600)
    for cand in cands:
        _update_candidate(cand["id"], status="submitting", updated_at=stale_at)
    _update_batch(batch_id, status="running", started_at=datetime.now(UTC))

    asyncio.run(reconcile_frame_batches())

    assert len(fake_frame_image.submitted) == 3
    batch = _batch(client, headers, key, batch_id)
    assert batch["status"] == "running"
    for cand in batch["frames"][0]["candidates"]:
        assert cand["status"] == "queued"
        assert cand["imageJobId"] is not None
