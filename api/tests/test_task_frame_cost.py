"""截帧生图费用：任务中心过滤内部作业 + 视频任务花费并入整批截帧费用。

用户口径：
- 方案 A：模板截帧候选（purpose='frame_candidate'）不进任务中心列表与统计；
- 视频任务的「花费」= 视频自身流水 + 整批截帧生图费用（含未选中的候选与历次尝试）；
- 同一批次被多条视频任务引用时，截帧费用只归第一条；
- 没有生成视频的批次费用只留在用量看板；合并只是展示口径，计费流水不动，
  用量看板的费用合计不能重复计。
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete
from tests_template_helpers import ADMIN, API

from core.ports.billing import BillingSample, CostQuery, TaskCost
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing import read as billing_read
from infra.billing import store as billing_store
from modules.image.models import ImageJob
from modules.task.models import VideoTask, dumps_frame_refs
from modules.task.service import cost_out, merge_task_costs
from modules.template_pack.frame_service import SpecFrameReferenceResolver
from modules.template_pack.models import TemplateFrameBatch, TemplateFrameCandidate


async def test_feed_excludes_frame_candidate_internal_jobs(client: TestClient) -> None:
    headers = admin_headers(client)
    keyword = f"内部截帧过滤{uuid.uuid4().hex[:8]}"
    async with get_session_factory()() as session:
        user_job = ImageJob(
            name=f"{keyword}-user",
            prompt="p",
            size="1024x1024",
            count=1,
            status="succeeded",
            model="m",
            owner_id=ADMIN,
            output_url="images/u.png",
            purpose="user",
        )
        internal_job = ImageJob(
            name=f"{keyword}-candidate",
            prompt="p",
            size="1024x1024",
            count=1,
            status="succeeded",
            model="m",
            owner_id=ADMIN,
            output_url="images/c.png",
            purpose="frame_candidate",
        )
        session.add_all([user_job, internal_job])
        await session.commit()
        user_id, internal_id = user_job.id, internal_job.id
    try:
        response = client.get(
            f"{API}/tasks/feed",
            params={"source": "image", "keyword": keyword, "pageSize": 100},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert [item["id"] for item in data["items"]] == [user_id]
        assert data["stats"]["all"] == 1
        assert data["total"] == 1

        light = client.get(
            f"{API}/tasks/feed",
            params={"source": "image", "keyword": keyword, "statsOnly": "true"},
            headers=headers,
        ).json()["data"]
        assert light["items"] == []
        assert light["total"] == 1
        assert light["stats"]["all"] == 1
    finally:
        async with get_session_factory()() as session:
            await session.execute(
                delete(ImageJob).where(ImageJob.id.in_([user_id, internal_id]))
            )
            await session.commit()


def test_merge_keeps_base_when_frame_has_no_amount() -> None:
    now = datetime.now(tz=UTC)
    base = TaskCost(500, "settled", "credits", True, 0, now)
    extras = [TaskCost(None, "unknown", None, False, 0, None)]
    assert merge_task_costs(base, extras) is base


def test_free_video_still_shows_paid_frame_cost() -> None:
    now = datetime.now(tz=UTC)
    base = TaskCost(None, "unknown", None, False, 0, None)
    extras = [TaskCost(600, "settled", "money", False, 0, now)]
    out = cost_out(merge_task_costs(base, extras), billing_mode="free")
    assert out.state == "settled"
    assert out.amount_fen == 600


async def test_claim_batch_costs_only_first_task_and_collects_all_attempts() -> None:
    batch_id = uuid.uuid4().hex
    inputs = json.dumps(
        {
            "frames": [
                {
                    "frameSlotKey": "f1",
                    "frameIndex": 0,
                    "timeSec": 0,
                    "targetSlotKey": "hero",
                    "prompt": "p",
                    "imageJobIds": ["job-old-attempt"],
                }
            ]
        }
    )
    async with get_session_factory()() as session:
        session.add(
            TemplateFrameBatch(
                id=batch_id,
                owner_id=ADMIN,
                spec_key="frame-cost-test",
                spec_version=1,
                status="succeeded",
                image_model="m",
                candidate_count=1,
                inputs_json=inputs,
                selections_json="{}",
                error="",
            )
        )
        session.add_all(
            [
                TemplateFrameCandidate(
                    id=uuid.uuid4().hex,
                    batch_id=batch_id,
                    frame_slot_key="f1",
                    frame_index=0,
                    candidate_index=0,
                    status="succeeded",
                    image_job_id="job-latest",
                    storage_key="images/c.png",
                    mime_type="image/png",
                    size_bytes=1,
                    width=1,
                    height=1,
                    error="",
                    attempts=1,
                )
            ]
        )
        await session.commit()

    resolver = SpecFrameReferenceResolver()
    try:
        async with get_session_factory()() as session:
            first = await resolver.claim_batch_costs(session, [batch_id], "task-first")
            await session.commit()
            second = await resolver.claim_batch_costs(session, [batch_id], "task-second")
            await session.commit()
            links = await resolver.cost_image_job_ids_by_task(
                session, ["task-first", "task-second"]
            )
        assert first == {batch_id}
        assert second == set()
        assert set(links) == {"task-first"}
        assert set(links["task-first"]) == {"job-latest", "job-old-attempt"}
    finally:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TemplateFrameCandidate).where(
                    TemplateFrameCandidate.batch_id == batch_id
                )
            )
            await session.execute(
                delete(TemplateFrameBatch).where(TemplateFrameBatch.id == batch_id)
            )
            await session.commit()


async def test_video_cost_includes_whole_batch_frame_cost_once(client: TestClient) -> None:
    headers = admin_headers(client)
    keyword = f"截帧费用合并{uuid.uuid4().hex[:8]}"
    now = datetime.now(tz=UTC)
    t1_id, t2_id = uuid.uuid4().hex, uuid.uuid4().hex
    batch_id, c1_id, c2_id = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    j1, j2, j_old = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    job_ids = [j1, j2, j_old]
    inputs = json.dumps(
        {
            "frames": [
                {
                    "frameSlotKey": "f1",
                    "frameIndex": 0,
                    "timeSec": 0,
                    "targetSlotKey": "hero",
                    "prompt": "p",
                    # 重试前的旧作业只记在这里，候选行只剩最新一次
                    "imageJobIds": [j_old, j1],
                }
            ]
        }
    )

    async def _task(task_id: str, index: int) -> VideoTask:
        return VideoTask(
            id=task_id,
            title=f"{keyword}-{index}",
            prompt="p",
            status="completed",
            model="m",
            author_id=ADMIN,
            author_name="老大",
            frame_refs_json=dumps_frame_refs(
                [
                    {
                        "id": c1_id,
                        "key": f"task-frames/{task_id}/0.jpg",
                        "kind": "image",
                        "name": "参考帧 1",
                        "mime": "image/jpeg",
                    }
                ]
            ),
        )

    async with get_session_factory()() as session:
        session.add(await _task(t1_id, 1))
        session.add(await _task(t2_id, 2))
        session.add(
            TemplateFrameBatch(
                id=batch_id,
                owner_id=ADMIN,
                spec_key="frame-cost-test",
                spec_version=1,
                status="succeeded",
                image_model="m",
                candidate_count=2,
                inputs_json=inputs,
                selections_json="{}",
                error="",
                cost_task_id=t1_id,
            )
        )
        session.add_all(
            [
                TemplateFrameCandidate(
                    id=cid,
                    batch_id=batch_id,
                    frame_slot_key="f1",
                    frame_index=0,
                    candidate_index=index,
                    status="succeeded",
                    image_job_id=job_id,
                    storage_key="images/c.png",
                    mime_type="image/png",
                    size_bytes=1,
                    width=1,
                    height=1,
                    error="",
                    attempts=0,
                )
                for index, (cid, job_id) in enumerate(((c1_id, j1), (c2_id, j2)))
            ]
        )
        await session.commit()

    async def _event(
        source: str, task_id: str, yuan: str, ext: str, *, purpose_video: str = "credits"
    ) -> None:
        await billing_store.append_event(
            source=source,
            task_id=task_id,
            owner_id=ADMIN,
            provider=f"testprov-{ext}",
            model="m",
            template_key=None,
            template_version=None,
            template_name=None,
            billing_mode=purpose_video,
            task_state="succeeded",
            sample=BillingSample(
                "money", Decimal(yuan), "cny_yuan", "settled", f"ext-{ext}"
            ),
            occurred_at=now,
        )

    # 视频 t1 = ¥10（1000 分）；t2 = ¥20（2000 分）
    await _event("video", t1_id, "10", f"v1-{t1_id}")
    await _event("video", t2_id, "20", f"v2-{t2_id}")
    # 整批截帧候选：j1 ¥2 + j2 ¥3 + 旧尝试 j_old ¥1 = 600 分
    await _event("image", j1, "2", f"i1-{j1}")
    await _event("image", j2, "3", f"i2-{j2}")
    await _event("image", j_old, "1", f"i0-{j_old}")

    try:
        first = client.get(f"{API}/tasks/{t1_id}", headers=headers)
        assert first.status_code == 200, first.text
        assert first.json()["data"]["cost"]["state"] == "settled"
        assert first.json()["data"]["cost"]["amountFen"] == 1600

        second = client.get(f"{API}/tasks/{t2_id}", headers=headers)
        assert second.status_code == 200, second.text
        assert second.json()["data"]["cost"]["amountFen"] == 2000

        feed = client.get(
            f"{API}/tasks/feed",
            params={"keyword": keyword, "pageSize": 100},
            headers=headers,
        )
        assert feed.status_code == 200, feed.text
        data = feed.json()["data"]
        by_id = {item["id"]: item for item in data["items"] if item["source"] == "video"}
        assert set(by_id) == {t1_id, t2_id}
        assert by_id[t1_id]["cost"]["amountFen"] == 1600
        assert by_id[t2_id]["cost"]["amountFen"] == 2000

        # 合并只是展示口径：用量看板按原始流水求和，仍是 1000+2000+200+300+100=3600
        aggregate = await billing_read.usage_cost(
            CostQuery(
                start_at=now - timedelta(hours=1),
                end_at=now + timedelta(hours=1),
                granularity="day",
                owner_id=ADMIN,
            )
        )
        assert aggregate.total_fen == 3600
    finally:
        async with get_session_factory()() as session:
            await session.execute(
                delete(GenerationChargeEvent).where(
                    GenerationChargeEvent.task_id.in_([t1_id, t2_id, *job_ids])
                )
            )
            await session.execute(delete(VideoTask).where(VideoTask.id.in_([t1_id, t2_id])))
            await session.execute(
                delete(TemplateFrameCandidate).where(
                    TemplateFrameCandidate.batch_id == batch_id
                )
            )
            await session.execute(
                delete(TemplateFrameBatch).where(TemplateFrameBatch.id == batch_id)
            )
            await session.commit()
