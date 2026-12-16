"""任务受理使用模板帧候选：归属/过期/模板版本校验、参考快照复制与加载合并。

帧候选来自 `template_pack`，任务模块只经 `core.ports.frame_candidates` 端口读取；
候选字节在受理时复制到 `task-frames/{task_id}/{i}{suffix}`，因此候选批次过期
回收/删除候选 blob 不影响已受理任务的加载与物化。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import (
    blob_exists,
    make_user,
    png_bytes,
    put_blob,
    upload_image,
)
from sqlalchemy import func, select
from tests_template_helpers import (
    spec_draft,
    spec_media,
    spec_save,
)

from core.config import settings
from core.exceptions import BadRequest
from db.session import get_session_factory
from infra import get_storage
from infra.ai.base import Capability, GenerationRequest
from infra.archive import get_archive_storage, reset_archive_storage, run_dir
from infra.archive.local import get_archive_settings
from infra.media_channel import MediaChannel
from infra.reference_inline import MIME_BY_SUFFIX, prepare_inline_payloads
from modules.model_driver.generic_inputs import materialize
from modules.task.models import TaskAssetReference, VideoTask
from modules.task.pipeline import VideoTaskStore
from modules.template_pack.models import TemplateFrameBatch, TemplateFrameCandidate

API = "/api/v1"
IMAGE_MODEL = "agnes-image-2.5-flash"
FRAME_MODEL = "libtv-wan3-replacement"


# --------------------------------------------------------------------------- #
# 夹具 / 辅助
# --------------------------------------------------------------------------- #
def _me(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get(f"{API}/identity/me", headers=headers)
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


def _publish_frame_template(client: TestClient, headers: dict[str, str]) -> str:
    """发布一份含 1 个帧槽的模板，返回模板 key（version=1）。"""
    video, first, second = spec_media(client, headers)
    draft = spec_draft(video, first, second)
    draft["prompt"] = f"{draft['prompt']}\n{{{{slot:frame_1}}}}"
    draft["frameCandidateCount"] = 3
    draft["frameImageModel"] = IMAGE_MODEL
    draft["slots"].append(
        {
            "key": "frame_1",
            "type": "image",
            "binding": "user",
            "refMode": "mixed",
            "minCount": 1,
            "maxCount": 1,
            "position": 3,
            "label": "帧替换",
            "frame": {
                "videoSlotKey": "source",
                "timeSec": 1.0,
                "targetSlotKey": "hero",
                "prompt": "把背景换成海边",
            },
        }
    )
    spec_save(client, headers, draft)
    published = client.post(
        f"{API}/template-specs/{draft['key']}/publish", headers=headers
    )
    assert published.status_code == 200, published.text
    return str(draft["key"])


def _seed_candidate(
    *,
    owner_id: str,
    template_key: str,
    template_version: int = 1,
    candidate_status: str = "succeeded",
    batch_status: str = "succeeded",
    expires_at: datetime | None = None,
    frame_slot_key: str = "frame_1",
    candidate_index: int = 0,
    mime_type: str = "image/png",
) -> dict[str, Any]:
    """直接插一条批次 + 成功候选与真实存储 blob（绕开生图 worker）。"""
    blob_key = f"images/cand-{uuid4().hex}.png"
    data = png_bytes(color="#" + uuid4().hex[:6], size=(32, 32))
    put_blob(blob_key, data, mime_type)
    batch_id = uuid4().hex
    candidate_id = uuid4().hex
    expires = expires_at or datetime.now(UTC) + timedelta(hours=1)

    async def run() -> None:
        async with get_session_factory()() as session:
            batch = TemplateFrameBatch(
                id=batch_id,
                owner_id=owner_id,
                spec_key=template_key,
                spec_version=template_version,
                status=batch_status,
                image_model=IMAGE_MODEL,
                candidate_count=3,
                inputs_json="{}",
                selections_json="",
                error="",
                expires_at=expires,
            )
            candidate = TemplateFrameCandidate(
                id=candidate_id,
                batch_id=batch_id,
                frame_slot_key=frame_slot_key,
                frame_index=0,
                candidate_index=candidate_index,
                status=candidate_status,
                storage_key=blob_key,
                mime_type=mime_type,
                size_bytes=len(data),
                width=32,
                height=32,
                error="",
                attempts=0,
            )
            session.add(batch)
            session.add(candidate)
            await session.commit()

    asyncio.run(run())
    return {
        "id": candidate_id,
        "batch_id": batch_id,
        "storage_key": blob_key,
        "data": data,
        "mime": mime_type,
    }


def _task_post(
    client: TestClient,
    headers: dict[str, str] | None,
    **overrides: Any,
) -> Any:
    payload: dict[str, Any] = {
        "prompt": "{{Mixed 1}} 与 {{Mixed 2}} 的帧替换",
        "title": "帧参考任务",
        "model": FRAME_MODEL,
    }
    payload.update(overrides)
    return client.post(f"{API}/tasks", json=payload, headers=headers)


def _task_row(task_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(VideoTask, task_id)
            assert row is not None, f"任务不存在：{task_id}"
            raw = row.frame_refs_json or ""
            return {
                "id": row.id,
                "frame_refs_json": raw,
                "frame_refs": json.loads(raw) if raw else [],
                "reference_library_ids": list(row.reference_library_ids or []),
                "template_key": row.template_key,
                "template_version": row.template_version,
                "model_id": row.model_id,
            }

    return asyncio.run(run())


def _task_count() -> int:
    async def run() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(select(func.count()).select_from(VideoTask)) or 0
            )

    return asyncio.run(run())


def _asset_storage_key(asset_id: str) -> str:
    async def run() -> str:
        from modules.library.models import LibraryAsset

        async with get_session_factory()() as session:
            row = await session.get(LibraryAsset, asset_id)
            assert row is not None
            return row.storage_key

    return asyncio.run(run())


def _load_record(task_id: str) -> Any:
    async def run() -> Any:
        async with get_session_factory()() as session:
            record = await VideoTaskStore(session).load(task_id)
            assert record is not None
            return record

    return asyncio.run(run())


def _drop_blob(key: str) -> None:
    async def run() -> None:
        await get_storage().delete(key)

    asyncio.run(run())


def _storage_get(key: str) -> bytes:
    async def run() -> bytes:
        return await get_storage().get(key)

    return asyncio.run(run())


def _update_task_frame_refs(task_id: str, raw: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(VideoTask, task_id)
            assert row is not None
            row.frame_refs_json = raw
            await session.commit()

    asyncio.run(run())


def _inline_uris(record: Any) -> tuple[str, ...]:
    uris, _plans = asyncio.run(
        prepare_inline_payloads(
            record.reference_urls,
            accepted={"image": frozenset({MediaChannel.BASE64})},
            preferred=None,
            supported=frozenset({MediaChannel.BASE64}),
            mime_by_suffix=MIME_BY_SUFFIX,
            max_bytes=15 * 1024 * 1024,
        )
    )
    return tuple(uris)


def _materialize(record: Any) -> dict[str, Any]:
    request = GenerationRequest(
        capability=Capability.VIDEO,
        model=record.model,
        prompt=record.prompt,
        params=dict(record.params),
        request_id=record.id,
    )
    asyncio.run(materialize(request))
    folder = run_dir(get_archive_storage(), record.id)
    return json.loads((folder / "inputs/prompt-spec.json").read_text(encoding="utf-8"))


@pytest.fixture()
def archive_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "archive"
    root.mkdir()
    monkeypatch.setattr(get_archive_settings(), "root", str(root))
    monkeypatch.setattr(settings, "archive_driver", "local")
    monkeypatch.setattr(settings, "task_runs_root", "")
    reset_archive_storage()
    yield root
    reset_archive_storage()


# --------------------------------------------------------------------------- #
# 1. 受理：快照复制 + 旧请求不变
# --------------------------------------------------------------------------- #
def test_create_task_with_frame_reference_copies_snapshot(client: TestClient) -> None:
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    cand = _seed_candidate(owner_id=owner, template_key=key)

    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 帧参考",
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )

    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]
    row = _task_row(task_id)
    assert row["reference_library_ids"] == []
    assert len(row["frame_refs"]) == 1
    entry = row["frame_refs"][0]
    assert entry["id"] == cand["id"]
    assert entry["kind"] == "image"
    assert entry["key"] == f"task-frames/{task_id}/0.png"
    assert entry["key"] != cand["storage_key"]
    assert blob_exists(entry["key"]), "受理时必须把候选字节复制到任务自有 key"
    assert _storage_get(entry["key"]) == cand["data"]
    # 任务出参保持旧形状：帧参考不进 referenceLibraryIds
    assert response.json()["data"]["referenceLibraryIds"] == []


def test_existing_task_without_frame_ids_is_unchanged(client: TestClient) -> None:
    admin = admin_headers(client)
    asset = upload_image(client, API, admin, name="no-frame.png", color="seagreen")

    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 只有库参考",
        referenceLibraryIds=[asset["id"]],
    )

    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]
    row = _task_row(task_id)
    assert row["frame_refs_json"] == ""
    assert row["reference_library_ids"] == [asset["id"]]
    record = _load_record(task_id)
    keys = record.params["referenceKeys"]
    assert [item["id"] for item in keys] == [asset["id"]]
    assert record.reference_urls == (_asset_storage_key(asset["id"]),)


# --------------------------------------------------------------------------- #
# 2. 校验矩阵：归属 / 过期 / 丢弃 / 失败 / 不存在 / 模板版本 / 张数
# --------------------------------------------------------------------------- #
def test_frame_reference_validation_matrix(client: TestClient) -> None:
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    good = _seed_candidate(owner_id=owner, template_key=key)
    base = {
        "prompt": "{{Mixed 1}} 校验",
        "frameReferenceIds": [good["id"]],
        "templateKey": key,
        "templateVersion": 1,
    }

    # 非本人：别人拿我的候选 → 403。
    _, other_h = make_user(client, admin, ["task:create", "task:read"])
    other_owner = _task_post(client, other_h, **base)
    assert other_owner.status_code == 403, other_owner.text
    assert "无权" in other_owner.json()["message"]

    # 候选失败 / 未成功 → 400。
    failed = _seed_candidate(owner_id=owner, template_key=key, candidate_status="failed")
    failed_resp = _task_post(
        client, admin, **{**base, "frameReferenceIds": [failed["id"]]}
    )
    assert failed_resp.status_code == 400, failed_resp.text
    assert "尚未生成成功" in failed_resp.json()["message"]

    # 批次过期（expires_at 已过）/ 已标记 expired / discarded → 400。
    expired_at = datetime.now(UTC) - timedelta(seconds=10)
    expired = _seed_candidate(
        owner_id=owner, template_key=key, expires_at=expired_at
    )
    expired_resp = _task_post(
        client, admin, **{**base, "frameReferenceIds": [expired["id"]]}
    )
    assert expired_resp.status_code == 400, expired_resp.text
    assert "已过期" in expired_resp.json()["message"]

    for batch_status in ("expired", "discarded"):
        dead = _seed_candidate(
            owner_id=owner, template_key=key, batch_status=batch_status
        )
        dead_resp = _task_post(
            client, admin, **{**base, "frameReferenceIds": [dead["id"]]}
        )
        assert dead_resp.status_code == 400, (batch_status, dead_resp.text)
        assert "已失效" in dead_resp.json()["message"]

    # 不存在 / 空 id → 400。
    missing = _task_post(
        client, admin, **{**base, "frameReferenceIds": ["candidate-does-not-exist"]}
    )
    assert missing.status_code == 400, missing.text
    assert "不存在或已失效" in missing.json()["message"]
    blank = _task_post(client, admin, **{**base, "frameReferenceIds": ["   "]})
    assert blank.status_code == 400, blank.text
    assert "不能为空" in blank.json()["message"]

    # 模板版本不匹配 / 缺失 → 400。
    wrong_key = _task_post(
        client, admin, **{**base, "templateKey": "another-template"}
    )
    assert wrong_key.status_code == 400, wrong_key.text
    assert "不属于当前模板版本" in wrong_key.json()["message"]
    wrong_version = _task_post(client, admin, **{**base, "templateVersion": 2})
    assert wrong_version.status_code == 400, wrong_version.text
    assert "不属于当前模板版本" in wrong_version.json()["message"]
    no_template = _task_post(
        client,
        admin,
        prompt=base["prompt"],
        frameReferenceIds=[good["id"]],
    )
    assert no_template.status_code == 400, no_template.text
    assert "templateKey" in no_template.json()["message"]

    # 最多 3 个：schema 直接 422。
    too_many = _task_post(
        client,
        admin,
        **{
            **base,
            "frameReferenceIds": [good["id"], good["id"], good["id"], good["id"]],
        },
    )
    assert too_many.status_code == 422, too_many.text


def test_frame_reference_limits_total_and_provider_image_count(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    candidates = [
        _seed_candidate(owner_id=owner, template_key=key, candidate_index=i)
        for i in range(3)
    ]
    colors = ["red", "green", "blue", "yellow", "orange", "purple", "teal", "navy"]
    library_ids = [
        upload_image(client, API, admin, name=f"ref-{i}.png", color=color)["id"]
        for i, color in enumerate(colors)
    ]

    # LibTV Wan 3.0：maxReferences=10；8 库 + 3 帧 = 11 > 10 → 400（总数报清楚）。
    over_total = _task_post(
        client,
        admin,
        prompt="总数超限",
        referenceLibraryIds=library_ids,
        frameReferenceIds=[item["id"] for item in candidates],
        templateKey=key,
        templateVersion=1,
    )
    assert over_total.status_code == 400, over_total.text
    message = over_total.json()["message"]
    assert "最多接受 10 张参考素材" in message
    assert "11" in message and "帧参考 3 张" in message

    # Agnes Video 2.5 Flash：maxReferences=8、image max_count=5；
    # 4 库 + 2 帧 = 6 张图片（总数 6 ≤ 8）仍被供应商图片张数拦下 → 400。
    provider_over = _task_post(
        client,
        admin,
        model="agnes-video-2.5-flash",
        prompt="{{Mixed 1}} 与 {{Mixed 2}} 图太多",
        referenceLibraryIds=library_ids[:4],
        frameReferenceIds=[item["id"] for item in candidates[:2]],
        templateKey=key,
        templateVersion=1,
    )
    assert provider_over.status_code == 400, provider_over.text
    provider_message = provider_over.json()["message"]
    assert "最多接受 5" in provider_message and "6" in provider_message

    # 纯文生视频（maxReferences=0）带帧参考 → 400。
    no_ref_model = _task_post(
        client,
        admin,
        model="Seedance 2.5",
        prompt="不支持参考素材",
        frameReferenceIds=[candidates[0]["id"]],
        templateKey=key,
        templateVersion=1,
    )
    assert no_ref_model.status_code == 400, no_ref_model.text
    assert "不支持参考素材" in no_ref_model.json()["message"]


# --------------------------------------------------------------------------- #
# 3. 加载 / 物化：顺序、快照独立于候选 blob
# --------------------------------------------------------------------------- #
def test_load_merges_library_refs_then_frame_refs_in_order(
    client: TestClient, archive_root: Path
) -> None:
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    asset = upload_image(client, API, admin, name="library-ref.png", color="crimson")
    cand = _seed_candidate(owner_id=owner, template_key=key)

    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 与 {{Mixed 2}} 合成",
        referenceLibraryIds=[asset["id"]],
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]
    row = _task_row(task_id)
    assert row["reference_library_ids"] == [asset["id"]]
    frame_key = row["frame_refs"][0]["key"]
    assert frame_key.startswith(f"task-frames/{task_id}/")

    record = _load_record(task_id)
    keys = record.params["referenceKeys"]
    assert [item["id"] for item in keys] == [asset["id"], cand["id"]]
    assert keys[0]["key"] == _asset_storage_key(asset["id"])
    assert keys[1]["key"] == frame_key
    assert keys[1]["kind"] == "image"
    expected_urls = (_asset_storage_key(asset["id"]), frame_key)
    assert record.reference_urls == expected_urls

    uris = _inline_uris(record)
    assert len(uris) == 2
    assert all(uri.startswith("data:image/png;base64,") for uri in uris)

    prompt_spec = _materialize(record)
    references = prompt_spec["references"]
    assert [item["id"] for item in references] == [asset["id"], cand["id"]]
    assert [item["type"] for item in references] == ["image", "image"]


def test_task_still_loads_and_materializes_after_candidate_blob_deleted(
    client: TestClient, archive_root: Path
) -> None:
    """模拟候选批次过期回收删掉候选 blob：任务快照仍能重建全部参考。"""
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    asset = upload_image(client, API, admin, name="library-ref2.png", color="indigo")
    cand = _seed_candidate(owner_id=owner, template_key=key)

    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 与 {{Mixed 2}} 合成",
        referenceLibraryIds=[asset["id"]],
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]
    task_key = _task_row(task_id)["frame_refs"][0]["key"]

    # 受理后删除候选原始 blob（任务自有快照不受影响）。
    _drop_blob(cand["storage_key"])
    assert not blob_exists(cand["storage_key"])
    assert blob_exists(task_key)

    record = _load_record(task_id)
    assert record.reference_urls == (_asset_storage_key(asset["id"]), task_key)
    uris = _inline_uris(record)
    assert len(uris) == 2
    prompt_spec = _materialize(record)
    assert [item["id"] for item in prompt_spec["references"]] == [
        asset["id"],
        cand["id"],
    ]


def test_copy_failure_rejects_without_creating_task(client: TestClient) -> None:
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    cand = _seed_candidate(owner_id=owner, template_key=key)
    _drop_blob(cand["storage_key"])

    before = _task_count()
    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 快照复制失败",
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    after = _task_count()

    assert response.status_code == 400, response.text
    assert "参考帧" in response.json()["message"]
    assert after == before, "复制快照失败时不能留下任务行"


def test_load_rejects_missing_frame_key(client: TestClient) -> None:
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    cand = _seed_candidate(owner_id=owner, template_key=key)
    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 缺 key",
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]
    _update_task_frame_refs(
        task_id, json.dumps([{"id": cand["id"], "key": "", "kind": "image"}])
    )

    async def run() -> None:
        async with get_session_factory()() as session:
            with pytest.raises(BadRequest, match="参考帧素材已不可用"):
                await VideoTaskStore(session).load(task_id)

    asyncio.run(run())


def test_task_frame_reference_does_not_break_task_reference_index(
    client: TestClient,
) -> None:
    """帧候选不是库资产：不写入 TaskAssetReference 反向索引，避免引用保护错位。"""
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    asset = upload_image(client, API, admin, name="index-ref.png", color="olive")
    cand = _seed_candidate(owner_id=owner, template_key=key)
    response = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 与 {{Mixed 2}}",
        referenceLibraryIds=[asset["id"]],
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]

    async def refs() -> list[str]:
        async with get_session_factory()() as session:
            rows = await session.scalars(
                select(TaskAssetReference.asset_id).where(
                    TaskAssetReference.task_id == task_id
                )
            )
            return list(rows)

    assert asyncio.run(refs()) == [asset["id"]]


def test_delete_task_cleans_own_frame_snapshot_blobs(client: TestClient) -> None:
    """删除任务时清掉它自己的 `task-frames/` 快照，不动候选原始 blob 与其它任务。"""
    admin = admin_headers(client)
    owner = _me(client, admin)
    key = _publish_frame_template(client, admin)
    cand = _seed_candidate(owner_id=owner, template_key=key)

    first = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 要删除",
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    second = _task_post(
        client,
        admin,
        prompt="{{Mixed 1}} 保留",
        frameReferenceIds=[cand["id"]],
        templateKey=key,
        templateVersion=1,
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    first_id = first.json()["data"]["id"]
    second_id = second.json()["data"]["id"]
    first_key = _task_row(first_id)["frame_refs"][0]["key"]
    second_key = _task_row(second_id)["frame_refs"][0]["key"]
    assert blob_exists(first_key) and blob_exists(second_key)

    response = client.request(
        "DELETE", f"{API}/tasks", json={"ids": [first_id]}, headers=admin
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["deleted"] == 1

    assert not blob_exists(first_key), "删除任务应清掉其帧快照 blob"
    assert blob_exists(second_key), "不能误删其它任务的帧快照"
    assert blob_exists(cand["storage_key"]), "候选原始 blob 由批次管理，不随任务删除"
    assert _load_record(second_id).reference_urls == (second_key,)

    async def gone() -> bool:
        async with get_session_factory()() as session:
            return await session.get(VideoTask, first_id) is None

    assert asyncio.run(gone())


def test_delete_task_without_frame_refs_is_unchanged(client: TestClient) -> None:
    """旧任务（`frame_refs_json` 为空）删除行为不变，不额外报错。"""
    admin = admin_headers(client)
    created = _task_post(client, admin, prompt="普通任务", referenceLibraryIds=[])
    assert created.status_code == 201, created.text
    task_id = created.json()["data"]["id"]
    assert _task_row(task_id)["frame_refs"] == []

    response = client.request(
        "DELETE", f"{API}/tasks", json={"ids": [task_id]}, headers=admin
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["deleted"] == 1

    async def gone() -> bool:
        async with get_session_factory()() as session:
            return await session.get(VideoTask, task_id) is None

    assert asyncio.run(gone())
