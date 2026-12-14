"""AI 分类单任务多 job 自动分批（T1 常量/超时 + T2 创建拆批/apply 50）。

口径（用户 2026-12-14 拍板）：
- 一次选择 1–50 条 → **一条**任务；后台按固定 10 条/批拆成 `ceil(N/10)` 个
  `mixcut.classify` job，job 幂等键带 `batchIndex`。
- 每个 job 的硬超时只按「本批最多 10 条」算；任务级超时 = 批数 × 单批超时。
- apply 同步放宽到一次 50 条；批内冲突逐条跳过，不整批失败。

回退 T2 的拆批/上限改动后，本文件的 50/11/51 与 payload 断言会重新变红。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, put_blob
from sqlalchemy import delete, func, select, update

from db.app_meta import AppMeta
from db.session import get_session_factory
from modules.mixcut import classification_config, classification_tasks
from modules.mixcut.classification_config import (
    CLASSIFY_BATCH_SIZE,
    CLASSIFY_JOB_NAME,
    MAX_CLASSIFY_SELECTION_SIZE,
    classify_job_timeout_sec,
    classify_task_timeout_sec,
)
from modules.mixcut.classification_settings import CLASSIFICATION_SETTINGS_KEY
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetTag,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
)

API = "/api/v1"
PROVIDER = "clsbatch"
VIDEO_MODEL = f"{PROVIDER}/vlm"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-classification"

#: 本文件创建的引用 id，用例结束后删掉（与 classification_tasks 用例同一理由：
#: 别把「未分类 / 未归属」的绝对计数留给其它文件）。
_CREATED_REFERENCES: list[str] = []


# --------------------------------------------------------------------------- #
# 夹具与助手
# --------------------------------------------------------------------------- #
def _admin(client: TestClient) -> tuple[dict[str, str], str]:
    response = client.post(
        f"{API}/identity/login",
        json={"username": "admin", "password": "admin@12345"},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    return {"Authorization": f"Bearer {body['accessToken']}"}, str(body["user"]["id"])


def _install_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
            [{"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text", "video"]}]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )


async def _clear_settings() -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(AppMeta).where(AppMeta.key == CLASSIFICATION_SETTINGS_KEY)
        )
        await session.commit()


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    asyncio.run(_clear_settings())
    yield
    asyncio.run(_clear_settings())


@pytest.fixture(autouse=True)
def _cleanup_references() -> Iterator[None]:
    yield
    reference_ids, _CREATED_REFERENCES[:] = list(_CREATED_REFERENCES), []
    if not reference_ids:
        return

    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(MixcutAssetTag).where(
                    MixcutAssetTag.mixcut_asset_id.in_(reference_ids)
                )
            )
            await session.execute(delete(MixcutAsset).where(MixcutAsset.id.in_(reference_ids)))
            await session.commit()

    asyncio.run(run())


def _save_settings(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    body = {
        "model": VIDEO_MODEL,
        "systemPrompt": "生产分类提示词",
        "temperature": 0.4,
        "maxTokens": 512,
        "timeoutSec": 60,
        "budgetSec": 90,
        "extraParams": {"top_p": 0.9},
    }
    response = client.put(
        f"{API}/mixcut/classification/settings", json=body, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _video_reference(client: TestClient, headers: dict[str, str], owner_id: str) -> str:
    key = put_blob(f"mixcut-classify-batch/{owner_id}/clip.mp4", VIDEO_BYTES, "video/mp4")
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind="video",
        mime_type="video/mp4",
        storage_key=key,
        duration=12.0,
        size_bytes=len(VIDEO_BYTES),
        name="批量分类素材.mp4",
    )
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [library_asset_id]},
        headers=headers,
    )
    assert added.status_code == 201, added.text
    items = client.get(
        f"{API}/mixcut/assets",
        params={"libraryAssetId": library_asset_id},
        headers=headers,
    ).json()["data"]["items"]
    assert len(items) == 1, items
    reference_id = str(items[0]["id"])
    _CREATED_REFERENCES.append(reference_id)
    return reference_id


def _references(
    client: TestClient, headers: dict[str, str], owner_id: str, count: int
) -> list[str]:
    return [_video_reference(client, headers, owner_id) for _ in range(count)]


def _create(client: TestClient, headers: dict[str, str], asset_ids: list[str]):
    return client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": asset_ids},
        headers=headers,
    )


def _task_count() -> int:
    async def run() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count()).select_from(MixcutClassificationTask)
                )
                or 0
            )

    return asyncio.run(run())


def _task_row(task_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            task = await session.get(MixcutClassificationTask, task_id)
            assert task is not None
            return {"status": task.status, "error": task.error, "total": task.total_count}

    return asyncio.run(run())


def _suggestion_rows(task_id: str) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion)
                    .where(MixcutClassificationSuggestion.task_id == task_id)
                    .order_by(MixcutClassificationSuggestion.position)
                )
            ).all()
            return [
                {
                    "id": row.id,
                    "position": row.position,
                    "status": row.status,
                    "asset_id": row.asset_id,
                }
                for row in rows
            ]

    return asyncio.run(run())


def _mark_suggestions_succeeded(task_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(MixcutClassificationSuggestion)
                .where(MixcutClassificationSuggestion.task_id == task_id)
                .values(status="succeeded")
                .execution_options(synchronize_session=False)
            )
            task = await session.get(MixcutClassificationTask, task_id)
            assert task is not None
            task.status = "completed"
            task.finished_at = task.created_at
            await session.commit()

    asyncio.run(run())


def _set_asset_category(reference_id: str, category_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutAsset, reference_id)
            assert row is not None
            row.category_id = category_id
            await session.commit()

    asyncio.run(run())


class _RecordingQueue:
    """记录 Job 对象；不消费、不重排。"""

    def __init__(self) -> None:
        self.jobs: list[Any] = []

    async def enqueue(self, job: Any, *, delay: float = 0) -> str:
        self.jobs.append(job)
        return job.idempotency_key


class _FailingQueue(_RecordingQueue):
    """第 fail_on 次（1 起）入队时抛错；其余照常记录。"""

    def __init__(self, fail_on: int) -> None:
        super().__init__()
        self.fail_on = fail_on
        self.calls = 0

    async def enqueue(self, job: Any, *, delay: float = 0) -> str:
        self.calls += 1
        if self.calls == self.fail_on:
            raise RuntimeError("队列不可用")
        return await super().enqueue(job, delay=delay)


# --------------------------------------------------------------------------- #
# T1：常量与超时纯函数
# --------------------------------------------------------------------------- #
def test_batch_and_selection_constants_are_separate() -> None:
    """10 = job 内批大小；50 = 一次选择/应用上限；两者不能混成一个常量。"""
    assert CLASSIFY_BATCH_SIZE == 10
    assert MAX_CLASSIFY_SELECTION_SIZE == 50


@pytest.mark.parametrize(
    ("item_count", "expected_batches"),
    [(0, 1), (1, 1), (10, 1), (11, 2), (50, 5), (51, 6)],
)
def test_task_timeout_scales_by_batch_count(
    item_count: int, expected_batches: int
) -> None:
    budget = 180.0
    per_job = classify_job_timeout_sec(budget, min(max(item_count, 1), CLASSIFY_BATCH_SIZE))
    assert classify_task_timeout_sec(budget, item_count) == pytest.approx(
        expected_batches * per_job
    )


def test_task_timeout_for_fifty_equals_five_jobs() -> None:
    """50 条最坏墙钟 = 5 × 单个 10 条 job 的超时（不是 budget×50+60）。"""
    budget = 180.0
    assert classify_task_timeout_sec(budget, 50) == pytest.approx(
        5 * classify_job_timeout_sec(budget, CLASSIFY_BATCH_SIZE)
    )
    assert classify_task_timeout_sec(budget, 50) == pytest.approx(5 * (180 * 10 + 60))


# --------------------------------------------------------------------------- #
# T2：创建拆批 / 上限 / 入队失败 / 幂等
# --------------------------------------------------------------------------- #
def test_fifty_assets_make_one_task_with_five_jobs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    settings = _save_settings(client, headers)
    budget = float(settings["budgetSec"])
    references = _references(client, headers, owner_id, 50)

    queue = _RecordingQueue()
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: queue)

    response = _create(client, headers, references)
    assert response.status_code == 201, response.text
    task_id = response.json()["data"]["id"]

    rows = _suggestion_rows(task_id)
    assert len(rows) == 50
    assert [row["position"] for row in rows] == list(range(50))
    assert {row["status"] for row in rows} == {"pending"}

    assert len(queue.jobs) == 5
    assert [job.payload for job in queue.jobs] == [
        {"taskId": task_id, "batchIndex": index} for index in range(5)
    ]
    assert [job.idempotency_key for job in queue.jobs] == [
        f"{CLASSIFY_JOB_NAME}:{task_id}:{index}" for index in range(5)
    ]
    assert all(job.name == CLASSIFY_JOB_NAME for job in queue.jobs)
    expected_timeout = budget * CLASSIFY_BATCH_SIZE + 60.0
    assert [job.timeout_sec for job in queue.jobs] == [expected_timeout] * 5
    assert _task_row(task_id)["total"] == 50


@pytest.mark.parametrize(("count", "job_count"), [(10, 1), (11, 2)])
def test_batch_boundaries_split_jobs(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    count: int,
    job_count: int,
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _references(client, headers, owner_id, count)

    queue = _RecordingQueue()
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: queue)
    response = _create(client, headers, references)
    assert response.status_code == 201, response.text

    assert len(queue.jobs) == job_count
    assert [job.payload["batchIndex"] for job in queue.jobs] == list(range(job_count))


def test_fifty_one_assets_rejected_without_creating_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, _ = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    before = _task_count()

    response = _create(client, headers, [f"ref{i}" for i in range(51)])
    assert response.status_code == 422, response.text
    assert "最多分类 50 条" in response.json()["message"]
    assert _task_count() == before


def test_enqueue_failure_in_later_batch_fails_task_and_pending_suggestions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _references(client, headers, owner_id, 11)

    queue = _FailingQueue(fail_on=2)
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: queue)
    response = _create(client, headers, references)
    assert response.status_code == 500, response.text

    assert len(queue.jobs) == 1  # 第 0 批已投，第 1 批失败
    async def latest() -> dict[str, Any]:
        async with get_session_factory()() as session:
            task = await session.scalar(
                select(MixcutClassificationTask)
                .where(MixcutClassificationTask.created_by == owner_id)
                .order_by(MixcutClassificationTask.created_at.desc())
                .limit(1)
            )
            assert task is not None
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id == task.id
                    )
                )
            ).all()
            return {
                "status": task.status,
                "error": task.error,
                "suggestions": [row.status for row in rows],
            }

    snapshot = asyncio.run(latest())
    assert snapshot["status"] == "failed"
    assert "排队失败" in snapshot["error"]
    assert snapshot["suggestions"] == ["failed"] * 11

    # 素材不再被 pending/running 建议占住，可以重新发起。
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: _RecordingQueue())
    again = _create(client, headers, references)
    assert again.status_code == 201, again.text


def test_duplicate_submission_does_not_create_second_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _references(client, headers, owner_id, 10)

    queue = _RecordingQueue()
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: queue)
    first = _create(client, headers, references)
    assert first.status_code == 201, first.text
    before = _task_count()

    duplicate = _create(client, headers, references)
    assert duplicate.status_code == 422, duplicate.text
    assert _task_count() == before


# --------------------------------------------------------------------------- #
# T2：apply 一次 50 / 51 拒绝 / 冲突逐条跳过
# --------------------------------------------------------------------------- #
def test_apply_fifty_suggestions_in_one_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _references(client, headers, owner_id, 50)
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: _RecordingQueue())

    created = _create(client, headers, references)
    assert created.status_code == 201, created.text
    task_id = created.json()["data"]["id"]
    _mark_suggestions_succeeded(task_id)
    rows = _suggestion_rows(task_id)

    response = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/apply",
        json={
            "items": [
                {"suggestionId": row["id"], "categoryId": "cat_front", "tagIds": []}
                for row in rows
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 50
    assert data["skipped"] == 0
    # 应用计入成功数（与 worker 的 succeeded 同一口径）；建议状态全部 applied。
    assert data["task"]["succeededCount"] == 50
    assert {row["status"] for row in data["task"]["suggestions"]} == {"applied"}

    async def categorized_count() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count())
                    .select_from(MixcutAsset)
                    .where(
                        MixcutAsset.id.in_([row["asset_id"] for row in rows]),
                        MixcutAsset.category_id == "cat_front",
                    )
                )
                or 0
            )

    assert asyncio.run(categorized_count()) == 50


def test_apply_fifty_one_items_rejected(client: TestClient) -> None:
    headers, _ = _admin(client)
    response = client.post(
        f"{API}/mixcut/classification/tasks/no-such-task/apply",
        json={
            "items": [
                {"suggestionId": f"s{i}", "categoryId": "cat_front", "tagIds": []}
                for i in range(51)
            ]
        },
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert "最多应用 50 条" in response.json()["message"]


def test_apply_conflict_skips_only_that_row(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _references(client, headers, owner_id, 3)
    monkeypatch.setattr(classification_tasks, "get_queue", lambda: _RecordingQueue())

    created = _create(client, headers, references)
    assert created.status_code == 201, created.text
    task_id = created.json()["data"]["id"]
    _mark_suggestions_succeeded(task_id)
    rows = _suggestion_rows(task_id)
    # 模拟审核前有人手工把第二条整理掉了：该条应被跳过，另外两条照常应用。
    _set_asset_category(rows[1]["asset_id"], "cat_mid")

    response = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/apply",
        json={
            "items": [
                {"suggestionId": row["id"], "categoryId": "cat_front", "tagIds": []}
                for row in rows
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 2
    assert data["skipped"] == 1
    by_suggestion = {item["suggestionId"]: item for item in data["results"]}
    skipped = by_suggestion[rows[1]["id"]]
    assert skipped["status"] == "skipped"
    assert "已经有类别" in skipped["reason"]
    assert by_suggestion[rows[0]["id"]]["status"] == "applied"
    assert by_suggestion[rows[2]["id"]]["status"] == "applied"
