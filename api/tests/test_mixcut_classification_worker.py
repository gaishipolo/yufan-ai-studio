"""AI 分类后台执行：串行、逐条落库、失败隔离、取消与手动重试。

这一层才真的花钱，所以用例只验三件事：

1. **发了什么**：一次一条、原始字节（不是 base64）、发起时冻结的参数与预算；
2. **落成了什么**：每条建议自己的状态、类别/标签、用量、耗时、原始回复与错误；
3. **什么时候不发**：连不上时自动重试一次，其余失败不自动重试；取消后未开始的
   素材不再发送；已发出的请求跑完但**不写素材**。

模型调用全部替换成记录请求的假函数（`classification_worker.llm_complete`）；
网关级错误直接抛 httpx 异常，用真实的错误分类路径断言「哪些会重试」。
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, make_user, put_blob
from sqlalchemy import delete, select, update

from core import audit
from core.context import CurrentUser
from core.exceptions import UpstreamError
from db.app_meta import AppMeta
from db.base import utcnow
from db.session import get_session_factory
from infra import get_queue
from infra.llm import LlmResponse, LlmUsage
from infra.queue.base import Job
from modules.library.models import LibraryAsset
from modules.mixcut import classification_config, classification_tasks, classification_worker
from modules.mixcut.classification_settings import CLASSIFICATION_SETTINGS_KEY
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetTag,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
)

API = "/api/v1"
PROVIDER = "clsrun"
VIDEO_MODEL = f"{PROVIDER}/vlm"
TEXT_MODEL = f"{PROVIDER}/text"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-classification"

#: 本文件造的剪辑素材引用：用例结束删掉，别把「未分类 / 未归属」计数留给素材用例。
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
            [
                {
                    "id": VIDEO_MODEL,
                    "upstream": "vlm",
                    "capabilities": ["text", "video"],
                },
                {"id": TEXT_MODEL, "upstream": "text-small", "capabilities": ["text"]},
            ]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )


def _drop_video_capability(monkeypatch: pytest.MonkeyPatch) -> None:
    """把生产模型的「视频」能力摘掉：模拟「发起之后配置页改了配置 / 模型下线」。"""
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(
            values=lambda: {
                f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
                f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
                f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
                    [{"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text"]}]
                ),
            }
        ),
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
    """用例结束后删掉本文件造的剪辑素材引用（原片行不计数，留着）。"""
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
            await session.execute(
                delete(MixcutAsset).where(MixcutAsset.id.in_(reference_ids))
            )
            await session.commit()

    asyncio.run(run())


@pytest.fixture
def captured_audit() -> Iterator[list[audit.AuditEntry]]:
    from db.audit_sink import write

    entries: list[audit.AuditEntry] = []

    async def sink(entry: audit.AuditEntry) -> None:
        entries.append(entry)

    audit.set_audit_sink(sink)
    yield entries
    audit.set_audit_sink(write)


def _save_settings(client: TestClient, headers: dict[str, str], **overrides: Any) -> None:
    body: dict[str, Any] = {
        "model": VIDEO_MODEL,
        "systemPrompt": "生产分类提示词",
        "temperature": 0.4,
        "maxTokens": 512,
        "timeoutSec": 60,
        "budgetSec": 90,
        "extraParams": {"top_p": 0.9},
    }
    body.update(overrides)
    response = client.put(
        f"{API}/mixcut/classification/settings", json=body, headers=headers
    )
    assert response.status_code == 200, response.text


def _video_reference(
    client: TestClient,
    headers: dict[str, str],
    owner_id: str,
    *,
    duration: float = 12.0,
    size_bytes: int | None = None,
    kind: str = "video",
    mime_type: str = "video/mp4",
) -> str:
    key = put_blob(f"mixcut-classify-run/{uuid.uuid4().hex}.mp4", VIDEO_BYTES, mime_type)
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind=kind,
        mime_type=mime_type,
        storage_key=key,
        duration=duration,
        size_bytes=len(VIDEO_BYTES) if size_bytes is None else size_bytes,
        name=f"待分类-{uuid.uuid4().hex[:6]}.mp4",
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


def _create(client: TestClient, headers: dict[str, str], asset_ids: list[str]) -> dict[str, Any]:
    response = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": asset_ids},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _task(client: TestClient, headers: dict[str, str], task_id: str) -> dict[str, Any]:
    response = client.get(
        f"{API}/mixcut/classification/tasks/{task_id}",
        params={"includeRaw": True},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _answer(category_id: str, tag_ids: list[str], confidence: float = 0.82) -> str:
    return "```json\n" + json.dumps(
        {
            "categoryId": category_id,
            "tagIds": tag_ids,
            "confidence": confidence,
            "reason": "画面与类别描述一致",
        },
        ensure_ascii=False,
    ) + "\n```"


class _Call:
    def __init__(self, request: Any, timeout_sec: float | None, deadline: float | None):
        self.request = request
        self.timeout_sec = timeout_sec
        self.deadline = deadline


#: 假模型的单个返回值：文本、要抛的异常，或一个自己处理请求的协程。
_Result = str | BaseException | Callable[..., Awaitable[LlmResponse]]


class FakeModel:
    """按顺序吐出结果的假模型；记录每次调用与它的请求。"""

    def __init__(self, results: list[_Result], *, usage: tuple[int, int, int] = (11, 7, 18)):
        self._results = list(results)
        self._usage = usage
        self.calls: list[_Call] = []

    async def __call__(
        self, request: Any, *, timeout_sec: float | None = None, deadline: float | None = None
    ) -> LlmResponse:
        self.calls.append(_Call(request, timeout_sec, deadline))
        if not self._results:
            raise AssertionError("没有预料到的额外模型调用")
        item = self._results.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item(request, timeout_sec, deadline)
        prompt, completion, total = self._usage
        return LlmResponse(
            text=item,
            model="vlm",
            finish_reason="stop",
            usage=LlmUsage(prompt, completion, total),
            platform_model=VIDEO_MODEL,
        )


def _install_model(monkeypatch: pytest.MonkeyPatch, model: FakeModel) -> FakeModel:
    monkeypatch.setattr(classification_worker, "llm_complete", model)
    return model


class _CountingStorage:
    """记录读过哪些 key：用来断言一条素材只读一次盘（重试不重读）。"""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.keys: list[str] = []

    async def get(self, key: str, *args: Any, **kwargs: Any) -> Any:
        self.keys.append(key)
        return await self._inner.get(key, *args, **kwargs)


def _wrap_storage(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    from infra import get_storage as real_storage

    proxy = _CountingStorage(real_storage())
    monkeypatch.setattr(classification_worker, "get_storage", lambda: proxy)
    return proxy.keys


def _run_task(task_id: str, suggestion_id: str | None = None) -> None:
    payload: dict[str, Any] = {"taskId": task_id}
    if suggestion_id:
        payload["suggestionId"] = suggestion_id
    asyncio.run(classification_worker.classify_task(Job(name="mixcut.classify", payload=payload)))


def _run_batch(task_id: str, batch_index: int) -> None:
    """按 T2 的真实 payload 跑一个批次 job。"""
    payload: dict[str, Any] = {"taskId": task_id, "batchIndex": batch_index}
    asyncio.run(classification_worker.classify_task(Job(name="mixcut.classify", payload=payload)))


def _set_suggestion_status(task_id: str, status: str) -> list[str]:
    """把任务里的建议直接改成指定状态（模拟执行方已经跑过一轮）。"""

    async def run() -> list[str]:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion)
                    .where(MixcutClassificationSuggestion.task_id == task_id)
                    .order_by(MixcutClassificationSuggestion.position)
                )
            ).all()
            for row in rows:
                row.status = status
                row.error = "上一轮失败原因"
            await session.commit()
            return [row.id for row in rows]

    return asyncio.run(run())


def _set_task_status(task_id: str, status: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutClassificationTask, task_id)
            assert row is not None
            row.status = status
            await session.commit()

    asyncio.run(run())


def _set_suggestion(
    task_id: str, position: int, status: str, *, age_sec: int = 0
) -> str:
    """把任务里第 `position` 条建议改成指定状态；`age_sec` 把 updated_at 拨旧。"""
    suggestion_id = ""

    async def run() -> None:
        nonlocal suggestion_id
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(MixcutClassificationSuggestion)
                .where(
                    MixcutClassificationSuggestion.task_id == task_id,
                    MixcutClassificationSuggestion.position == position,
                )
                .limit(1)
            )
            assert row is not None
            row.status = status
            if age_sec:
                row.updated_at = utcnow() - timedelta(seconds=age_sec)
            await session.commit()
            suggestion_id = row.id

    asyncio.run(run())
    return suggestion_id


def _seed_active_suggestion(
    asset_id: str, library_asset_id: str, status: str = "pending"
) -> str:
    """另造一条任务占用同一素材（模拟「失败建议之外，素材已被新任务接管」）。"""

    async def run() -> str:
        async with get_session_factory()() as session:
            task = MixcutClassificationTask(
                created_by="someone",
                status="queued",
                model=VIDEO_MODEL,
                prompt_version="test",
                settings={"model": VIDEO_MODEL},
                total_count=1,
            )
            session.add(task)
            await session.flush()
            session.add(
                MixcutClassificationSuggestion(
                    task_id=task.id,
                    asset_id=asset_id,
                    library_asset_id=library_asset_id,
                    status=status,
                )
            )
            await session.commit()
            return task.id

    return asyncio.run(run())


def _set_library_duration(reference_id: str, duration: float) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            asset = await session.get(MixcutAsset, reference_id)
            assert asset is not None
            row = await session.get(LibraryAsset, asset.library_asset_id)
            assert row is not None
            row.duration = duration
            await session.commit()

    asyncio.run(run())


def _asset_category(reference_id: str) -> str | None:
    async def run() -> str | None:
        async with get_session_factory()() as session:
            asset = await session.get(MixcutAsset, reference_id)
            assert asset is not None
            return asset.category_id

    return asyncio.run(run())


def _queued_task_keys() -> set[str]:
    return {
        str(job["key"])
        for job in get_queue().snapshot()  # type: ignore[attr-defined]
        if job.get("key")
    }


# --------------------------------------------------------------------------- #
# 装配：job 名与 handler 注册名、ModuleSpec 声明必须一致
# --------------------------------------------------------------------------- #
def test_job_name_is_registered_and_declared() -> None:
    """`CLASSIFY_JOB_NAME` 是入队用的，注册处写成字面量（AST 守卫只认字面量）。"""
    from api.discovery import discover_modules
    from workers import handler_names

    assert classification_config.CLASSIFY_JOB_NAME in handler_names()
    mixcut = next(spec for spec in discover_modules() if spec.name == "mixcut")
    assert classification_config.CLASSIFY_JOB_NAME in mixcut.jobs


# --------------------------------------------------------------------------- #
# 整批执行
# --------------------------------------------------------------------------- #
def test_worker_runs_items_serially_and_writes_every_result(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    created = _create(client, headers, [first, second])
    model = _install_model(
        monkeypatch,
        FakeModel([_answer("cat_front", []), _answer("", [], confidence=0.1)]),
    )

    assert created["status"] == "queued"
    assert f"mixcut.classify:{created['id']}:0" in _queued_task_keys()

    started = time.monotonic()
    _run_task(created["id"])

    task = _task(client, headers, created["id"])
    assert task["status"] == "completed"
    assert task["totalCount"] == 2
    assert task["succeededCount"] == 2
    assert task["failedCount"] == 0
    assert task["error"] == ""
    assert task["startedAt"] is not None and task["finishedAt"] is not None

    first_row, second_row = task["suggestions"]
    assert first_row["assetId"] == first and second_row["assetId"] == second
    assert [row["status"] for row in task["suggestions"]] == ["succeeded", "succeeded"]
    assert first_row["categoryId"] == "cat_front"
    assert first_row["tagIds"] == []
    assert first_row["confidence"] == 0.82
    assert first_row["reason"] == "画面与类别描述一致"
    # 判不出也照实落库：类别为空、标签为空，状态仍是「已完成」（调用已经成功）。
    assert second_row["categoryId"] is None
    assert second_row["tagIds"] == []
    assert second_row["confidence"] == 0.1
    for row in task["suggestions"]:
        assert row["totalTokens"] == 18
        assert row["promptTokens"] == 11
        assert row["completionTokens"] == 7
        assert row["elapsedMs"] >= 0
        assert row["error"] == ""
    assert first_row["rawResponse"].startswith("```json")

    # 一次一条、按勾选顺序、只带一个视频段，且交的是原始字节。
    assert len(model.calls) == 2
    for call in model.calls:
        assert call.request.model == VIDEO_MODEL
        assert call.request.params == {
            "temperature": 0.4,
            "max_tokens": 512,
            "top_p": 0.9,
        }
        assert call.timeout_sec == 60
        assert call.deadline is not None
        assert started < call.deadline <= started + 90.5
        system, user = call.request.messages
        assert system.content == "生产分类提示词"
        text_part, video_part = user.content
        assert "素材时长：12.0 秒" in text_part.text
        assert video_part.data == VIDEO_BYTES
        assert not isinstance(video_part.data, str)
        assert video_part.media_type == "video/mp4"

    # 建议永不自动应用：素材仍然是未分类。
    assert _asset_category(first) is None
    assert _asset_category(second) is None


def test_worker_audits_start_and_completion_without_prompt_or_video(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)

    start = [e for e in captured_audit if e.action == "mixcut.classification.task.start"]
    done = [e for e in captured_audit if e.action == "mixcut.classification.task.complete"]
    assert len(start) == 1 and len(done) == 1
    assert start[0].target_id == task_id
    assert start[0].actor_id == owner_id
    assert start[0].detail["model"] == VIDEO_MODEL
    assert start[0].detail["prompt_version"] == "2026-12-04.1"
    assert done[0].detail["status"] == "completed"
    assert done[0].detail["succeeded"] == 1
    assert done[0].detail["failed"] == 0
    # 只记「谁、什么模型、几条、成没成」：提示词与视频正文都不进审计。
    for entry in (*start, *done):
        rendered = json.dumps(entry.detail, ensure_ascii=False)
        assert "生产分类提示词" not in rendered
        assert "待分类-" not in rendered


def test_second_job_for_a_finished_task_does_not_call_the_model_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """幂等：同一条任务被重复投递时，第二次不能再花一遍钱。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)
    _run_task(task_id)

    assert len(model.calls) == 1
    assert _task(client, headers, task_id)["status"] == "completed"


def test_execution_aborts_the_whole_batch_when_the_model_loses_video_capability(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """保存之后模型被摘掉「视频」能力：整批判失败，一条请求都不发。

    这是「整批中止」与「单条失败」的唯一分界：十条都会以同一种方式失败，各打一次
    只会浪费十分钟和十次连接，所以执行前发现就整批收口，让用户改完配置后逐条重试。
    """
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]

    _drop_video_capability(monkeypatch)
    model = _install_model(monkeypatch, FakeModel([]))

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert "视频" in task["error"]
    # 还没开始的建议一并判失败：任务与建议状态始终一致，不留 pending 挡下一批。
    assert [row["status"] for row in task["suggestions"]] == ["failed", "failed"]
    assert all("视频" in row["error"] for row in task["suggestions"])
    assert task["failedCount"] == 2
    assert task["finishedAt"] is not None
    assert model.calls == []


def test_unexpected_batch_failure_fails_the_task_instead_of_leaving_it_running(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """整批兜底：异常发生在第一条之前，任务必须收口成 failed（绝不能停在 running）。

    「停在 running」不只是难看：它会让 `retry_suggestion` 一直 422（活动态不许重试），
    这一批素材也被自己的 pending 建议挡着，只有重启恢复才能解开。
    """
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(monkeypatch, FakeModel([]))

    async def boom(session: Any) -> Any:
        raise RuntimeError("类别词表读取失败")

    monkeypatch.setattr(classification_worker, "load_taxonomy", boom)

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert "执行异常中断" in task["error"]
    assert task["suggestions"][0]["status"] == "failed"
    assert task["failedCount"] == 1
    assert task["finishedAt"] is not None
    assert model.calls == []


# --------------------------------------------------------------------------- #
# 失败隔离与重试口径
# --------------------------------------------------------------------------- #
def test_one_failure_does_not_block_the_remaining_items(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    model = _install_model(
        monkeypatch,
        FakeModel([UpstreamError("上游返回 HTTP 502：bad gateway"), _answer("", [])]),
    )

    _run_task(task_id)

    task = _task(client, headers, task_id)
    # 整批跑完 => 完成；失败计数与逐条错误说明哪一条没成。
    assert task["status"] == "completed"
    assert task["succeededCount"] == 1
    assert task["failedCount"] == 1
    failed_row, ok_row = task["suggestions"]
    assert failed_row["status"] == "failed"
    assert "502" in failed_row["error"]
    assert failed_row["categoryId"] is None
    assert ok_row["status"] == "succeeded"
    assert len(model.calls) == 2


def test_connect_failure_is_retried_exactly_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """连接没建立 = 请求没送出去、不会计费：允许自动再试一次。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    reads = _wrap_storage(monkeypatch)
    model = _install_model(
        monkeypatch,
        FakeModel([httpx.ConnectError("connection refused"), _answer("cat_front", [])]),
    )

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["suggestions"][0]["status"] == "succeeded"
    assert task["suggestions"][0]["categoryId"] == "cat_front"
    assert len(model.calls) == 2
    # 原片只读一次：第二次尝试复用的是同一份字节，不是重新读盘（更不是先 base64
    # 再传一遍）。编码只发生在供应商适配层，这里能保证的是「只交了一次原始字节」。
    assert len(reads) == 1
    assert (
        model.calls[0].request.messages[1].content[1].data
        is model.calls[1].request.messages[1].content[1].data
    )


def test_two_connect_failures_stop_after_the_single_retry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(
        monkeypatch,
        FakeModel(
            [
                httpx.ConnectTimeout("connect timeout"),
                httpx.ConnectError("still refused"),
            ]
        ),
    )

    _run_task(task_id)

    row = _task(client, headers, task_id)["suggestions"][0]
    assert row["status"] == "failed"
    assert "未发出" in row["error"] and "手动重试" in row["error"]
    assert len(model.calls) == 2


@pytest.mark.parametrize(
    "error",
    [
        # 请求已发出：可能已被受理并计费，不能自动重发。
        httpx.ReadTimeout("read timeout"),
        # 上游明确拒绝但请求已送达。
        UpstreamError("上游返回 HTTP 503：busy"),
    ],
)
def test_paid_failures_are_not_retried_automatically(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(monkeypatch, FakeModel([error]))

    _run_task(task_id)

    row = _task(client, headers, task_id)["suggestions"][0]
    assert row["status"] == "failed"
    assert row["error"]
    assert len(model.calls) == 1


def test_parse_failure_keeps_raw_response_usage_and_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    raw = "我觉得这是前段，但我不太确定。"
    model = _install_model(monkeypatch, FakeModel([raw]))

    _run_task(task_id)

    task = _task(client, headers, task_id)
    row = task["suggestions"][0]
    assert task["status"] == "completed"
    assert task["failedCount"] == 1
    assert row["status"] == "failed"
    # 调用成功且已计费：用量、耗时与原始回复都要留下，只是解析判失败。
    assert row["totalTokens"] == 18
    assert row["elapsedMs"] >= 0
    assert row["rawResponse"] == raw
    assert "JSON" in row["error"]
    assert len(model.calls) == 1


def test_execution_revalidates_the_asset_before_spending(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """发起之后素材被改到超限：执行方在发请求之前拒绝，一条都不花钱。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id, duration=12.0)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(monkeypatch, FakeModel([]))

    _set_library_duration(reference_id, 31.0)
    _run_task(task_id)

    row = _task(client, headers, task_id)["suggestions"][0]
    assert row["status"] == "failed"
    assert "30 秒上限" in row["error"]
    assert model.calls == []


def test_already_classified_asset_is_not_sent_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(monkeypatch, FakeModel([]))

    patched = client.patch(
        f"{API}/mixcut/assets/{reference_id}",
        json={"categoryId": "cat_front"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text

    _run_task(task_id)

    row = _task(client, headers, task_id)["suggestions"][0]
    assert row["status"] == "failed"
    assert "已经有类别" in row["error"]
    assert model.calls == []


# --------------------------------------------------------------------------- #
# 取消
# --------------------------------------------------------------------------- #
def _cancel_from_inside(
    *,
    task_id: str,
    actor_id: str,
    during: Callable[[], Awaitable[LlmResponse]],
) -> Callable[..., Awaitable[LlmResponse]]:
    """假模型：先模拟「用户点了取消」，再按 `during` 返回结果。"""

    async def run(request: Any, timeout_sec: float | None, deadline: float | None):
        async with get_session_factory()() as session:
            actor = CurrentUser(id=actor_id, name="admin", permissions=frozenset({"*"}))
            await classification_tasks.cancel_task(session, actor, task_id)
        return await during()

    return run


def test_cancel_stops_before_sending_the_remaining_items(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    third = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second, third])["id"]

    async def answer() -> LlmResponse:
        return LlmResponse(
            text=_answer("cat_front", []),
            model="vlm",
            finish_reason="stop",
            usage=LlmUsage(11, 7, 18),
            platform_model=VIDEO_MODEL,
        )

    model = _install_model(
        monkeypatch,
        FakeModel([_cancel_from_inside(task_id=task_id, actor_id=owner_id, during=answer)]),
    )

    _run_task(task_id)

    # 只有第一条被发出：取消发生在第一条的调用期间，后面两条一条都不再发送。
    assert len(model.calls) == 1
    task = _task(client, headers, task_id)
    assert task["status"] == "cancelled"
    assert task["finishedAt"] is not None
    # 在途那条跑完了：结论保留（钱已经花了），但**没有**写进素材。
    assert task["suggestions"][0]["status"] == "succeeded"
    assert task["suggestions"][0]["categoryId"] == "cat_front"
    assert _asset_category(first) is None
    # 未开始的两条被取消置为「已跳过」，不是「待处理」。
    assert [row["status"] for row in task["suggestions"][1:]] == ["skipped", "skipped"]
    assert all("取消" in row["error"] for row in task["suggestions"][1:])
    # 计数跟着真实状态走：成功 1 条，没有失败。
    assert task["succeededCount"] == 1
    assert task["failedCount"] == 0


def test_cancel_between_items_stops_before_the_next_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """第一条失败之后取消：第二条不再发送，任务与建议状态一致。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]

    async def fail() -> LlmResponse:
        raise UpstreamError("上游返回 HTTP 500：boom")

    model = _install_model(
        monkeypatch,
        FakeModel([_cancel_from_inside(task_id=task_id, actor_id=owner_id, during=fail)]),
    )

    _run_task(task_id)

    assert len(model.calls) == 1
    task = _task(client, headers, task_id)
    assert task["status"] == "cancelled"
    assert [row["status"] for row in task["suggestions"]] == ["failed", "skipped"]
    assert task["failedCount"] == 1


def test_cancelled_task_is_not_executed_by_a_late_job(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    cancelled = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    model = _install_model(monkeypatch, FakeModel([]))

    _run_task(task_id)

    assert model.calls == []
    assert _task(client, headers, task_id)["status"] == "cancelled"


# --------------------------------------------------------------------------- #
# 手动重试（单条）
# --------------------------------------------------------------------------- #
def _retry(client: TestClient, headers: dict[str, str], task_id: str, suggestion_id: str):
    return client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/suggestions/{suggestion_id}/retry",
        headers=headers,
    )


def test_manual_retry_reruns_only_the_failed_suggestion(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, captured_audit: list[audit.AuditEntry]
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    # 第一条解析失败（已计费 18 token），第二条正常。
    model = _install_model(
        monkeypatch, FakeModel(["我觉得是前段。", _answer("", [])])
    )
    _run_task(task_id)

    failed_row = _task(client, headers, task_id)["suggestions"][0]
    assert failed_row["status"] == "failed"
    assert failed_row["totalTokens"] == 18

    retried = _retry(client, headers, task_id, failed_row["id"])
    assert retried.status_code == 200, retried.text
    data = retried.json()["data"]
    assert data["status"] == "running"
    assert data["finishedAt"] is None
    assert data["failedCount"] == 0
    assert data["suggestions"][0]["status"] == "pending"
    assert data["suggestions"][0]["error"] == ""
    # 另一条不受影响。
    assert data["suggestions"][1]["status"] == "succeeded"
    # 单条重试有自己的幂等键，不会和整批那条互相顶掉。
    assert f"mixcut.classify:{task_id}:{failed_row['id']}" in _queued_task_keys()

    entries = [
        e for e in captured_audit if e.action == "mixcut.classification.suggestion.retry"
    ]
    assert len(entries) == 1
    assert entries[0].target_id == failed_row["id"]
    assert entries[0].detail["task_id"] == task_id
    assert "JSON" in entries[0].detail["previous_error"]
    assert entries[0].detail["previous_total_tokens"] == 18

    # 只重跑这一条：第二条不会再调用一次。
    model._results.append(_answer("cat_front", []))
    _run_task(task_id, failed_row["id"])

    assert len(model.calls) == 3
    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["succeededCount"] == 2
    assert task["failedCount"] == 0
    retried_row = task["suggestions"][0]
    assert retried_row["status"] == "succeeded"
    assert retried_row["categoryId"] == "cat_front"
    # 用量累计：失败那次的 18 个 token 仍然算在这条素材的花费上。
    assert retried_row["totalTokens"] == 36


def test_retry_rejects_a_suggestion_that_did_not_fail(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    _install_model(monkeypatch, FakeModel([_answer("", [])]))
    _run_task(task_id)
    row = _task(client, headers, task_id)["suggestions"][0]
    assert row["status"] == "succeeded"

    response = _retry(client, headers, task_id, row["id"])
    assert response.status_code == 422, response.text
    assert "只有失败的素材可以重试" in response.json()["message"]


def test_retry_is_rejected_while_the_task_is_running(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "running")

    response = _retry(client, headers, task_id, suggestion_id)
    assert response.status_code == 422, response.text
    assert "请等这一批结束后" in response.json()["message"]


def test_retry_is_rejected_on_a_cancelled_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "cancelled")

    response = _retry(client, headers, task_id, suggestion_id)
    assert response.status_code == 422, response.text
    assert "已取消" in response.json()["message"]


def test_retry_rejects_an_already_classified_asset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "completed")
    patched = client.patch(
        f"{API}/mixcut/assets/{reference_id}",
        json={"categoryId": "cat_front"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text

    response = _retry(client, headers, task_id, suggestion_id)
    assert response.status_code == 422, response.text
    assert "已经有类别" in response.json()["message"]


def test_retry_rejects_unknown_task_and_foreign_suggestion(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "completed")

    missing_task = _retry(client, headers, "no-such-task", suggestion_id)
    assert missing_task.status_code == 404, missing_task.text

    foreign = _retry(client, headers, task_id, "no-such-suggestion")
    assert foreign.status_code == 422, foreign.text
    assert "不属于该分类任务" in foreign.json()["message"]


def test_retry_requires_the_classify_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    reference_id = _video_reference(client, admin, owner_id)
    task_id = _create(client, admin, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "completed")

    _, reader = make_user(client, admin, ["mixcut:asset:read"])
    response = _retry(client, reader, task_id, suggestion_id)
    assert response.status_code == 403, response.text
    assert "mixcut:asset:classify" in response.json()["message"]


def test_retry_aborts_when_the_model_is_no_longer_a_video_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """单条重试也走同一套执行前校验：模型没了视频能力，这一条判失败、任务收口。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    model = _install_model(monkeypatch, FakeModel(["我觉得是前段。"]))
    _run_task(task_id)
    failed_row = _task(client, headers, task_id)["suggestions"][0]
    assert failed_row["status"] == "failed"

    # 重试排进队列之后，配置页把模型的「视频」能力摘掉。
    _drop_video_capability(monkeypatch)
    retried = _retry(client, headers, task_id, failed_row["id"])
    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["status"] == "running"

    _run_task(task_id, failed_row["id"])

    task = _task(client, headers, task_id)
    # 收口成 failed，而不是把任务留在 running 让整条任务卡死。
    assert task["status"] == "failed"
    assert "视频" in task["error"]
    assert task["suggestions"][0]["status"] == "failed"
    assert "视频" in task["suggestions"][0]["error"]
    # 重试没有真的发出请求：只有第一次那一次付费调用。
    assert len(model.calls) == 1


# --------------------------------------------------------------------------- #
# 中断恢复
# --------------------------------------------------------------------------- #
def test_enqueue_failure_leaves_no_queued_task_blocking_the_assets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """队列不可用时任务不能停在 queued：否则这批素材会永远被自己的 pending 建议挡住。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    class _BrokenQueue:
        async def enqueue(self, job: Any, *, delay: float = 0) -> str:
            raise RuntimeError("队列不可用")

    monkeypatch.setattr(classification_tasks, "get_queue", lambda: _BrokenQueue())
    # 未处理异常由全局中间件兜成 500（不再向 TestClient 原样抛出），这里断言的
    # 是「返回 500 的同时，库里必须已经收尾」。
    response = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": [reference_id]},
        headers=headers,
    )
    assert response.status_code == 500, response.text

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
                "finished_at": task.finished_at,
                "suggestions": [row.status for row in rows],
            }

    failed = asyncio.run(latest())
    assert failed["status"] == "failed"
    assert "排队失败" in failed["error"]
    assert failed["finished_at"] is not None
    assert failed["suggestions"] == ["failed"]

    # 素材已经不被占用：同一条素材可以重新发起（这才是判失败的意义）。
    monkeypatch.undo()
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    again = _create(client, headers, [reference_id])
    assert again["status"] == "queued"


def test_restart_recovery_fails_interrupted_items_without_resending(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """停在 running 的那条可能已经计费：判失败、等手动重试，绝不自动重发。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion_status(task_id, "pending")

    async def mark_running() -> None:
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(MixcutClassificationSuggestion)
                .where(MixcutClassificationSuggestion.task_id == task_id)
                .order_by(MixcutClassificationSuggestion.position)
                .limit(1)
            )
            assert row is not None
            row.status = "running"
            await session.commit()

    asyncio.run(mark_running())
    model = _install_model(monkeypatch, FakeModel([]))

    asyncio.run(classification_worker.recover_interrupted_classifications())

    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert "服务重启" in task["error"]
    assert [row["status"] for row in task["suggestions"]] == ["failed", "failed"]
    assert all("手动重试" in row["error"] for row in task["suggestions"])
    assert model.calls == []

    # 恢复之后重投那条 job 也不会再花钱（任务已不是活动态）。
    _run_task(task_id)
    assert model.calls == []


# --------------------------------------------------------------------------- #
# 回归：重试占用冲突、收尾谓词、启动恢复、快照保真、陈旧判定、逐条审计
# --------------------------------------------------------------------------- #
def test_retry_rejects_when_the_asset_is_already_held_by_another_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """失败建议不占素材：重试前必须再看一次，否则会把素材推进双任务冲突。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "completed")
    # 另一个任务已经接管这条素材（pending 是活动态）。
    _seed_active_suggestion(reference_id, f"lib-{reference_id}", status="pending")

    response = _retry(client, headers, task_id, suggestion_id)

    assert response.status_code == 422, response.text
    assert "已经在另一次分类任务里" in response.json()["message"]
    # 失败建议保持原状：不能先被改成 pending 再撞索引。
    assert _task(client, headers, task_id)["suggestions"][0]["status"] == "failed"


def test_retry_collision_on_commit_is_reported_as_422(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """预检之后的并发窗口：部分唯一索引拒绝时转 422，不能冒成 500。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    suggestion_id = _set_suggestion_status(task_id, "failed")[0]
    _set_task_status(task_id, "completed")
    _seed_active_suggestion(reference_id, f"lib-{reference_id}", status="pending")

    async def skip_precheck(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(
        classification_tasks, "_require_no_other_active_suggestion", skip_precheck
    )

    response = _retry(client, headers, task_id, suggestion_id)

    assert response.status_code == 422, response.text
    assert "刚刚被另一次分类任务占用" in response.json()["message"]
    # 整笔回滚：失败建议仍是 failed，任务没有停在 running。
    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["suggestions"][0]["status"] == "failed"


def test_finalize_does_not_overwrite_a_cancelled_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """收尾 UPDATE 必须带「仍是活动态」谓词：并发取消不能被回写成完成。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    _set_task_status(task_id, "cancelled")

    async def finalize() -> None:
        async with get_session_factory()() as session:
            await classification_worker._finalize(
                session, task_id, desired_status="completed"
            )

    asyncio.run(finalize())

    task = _task(client, headers, task_id)
    assert task["status"] == "cancelled"
    # 取消方没写结束时间，收尾也不许补：证明这次 UPDATE 一行都没改。
    assert task["finishedAt"] is None


def test_restart_recovery_releases_a_running_suggestion_on_a_cancelled_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """已取消任务里停在 running 的建议也要清理，否则该素材永远无法再分类。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    _set_suggestion_status(task_id, "running")
    _set_task_status(task_id, "cancelled")

    asyncio.run(classification_worker.recover_interrupted_classifications())

    task = _task(client, headers, task_id)
    assert task["status"] == "cancelled"
    assert task["suggestions"][0]["status"] == "failed"
    assert "服务重启" in task["suggestions"][0]["error"]

    # 素材不再被活动建议占用：可以重新发起。
    again = _create(client, headers, [reference_id])
    assert again["status"] == "queued"


def test_zero_temperature_snapshot_is_sent_verbatim(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """temperature=0 是合法采样温度，不能被数值解析回落到 0.2。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers, temperature=0)
    reference_id = _video_reference(client, headers, owner_id)
    created = _create(client, headers, [reference_id])
    assert created["settings"]["temperature"] == 0
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(created["id"])

    assert model.calls[0].request.params["temperature"] == 0
    assert model.calls[0].request.params["temperature"] != 0.2


def test_user_prompt_template_snapshot_is_rendered_in_worker(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """生产任务按发起时冻结的用户指令模板渲染占位符。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    template = "自定义模板：{{asset_name}} / {{duration_sec}} 秒"
    _save_settings(client, headers, userPromptTemplate=template)
    reference_id = _video_reference(client, headers, owner_id)
    created = _create(client, headers, [reference_id])
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(created["id"])

    _, user = model.calls[0].request.messages
    text_part = user.content[0]
    assert text_part.text.startswith("自定义模板：")
    assert "待分类-" in text_part.text
    assert text_part.text.endswith("/ 12.0 秒")


def test_a_fresh_running_item_from_another_executor_is_left_alone(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """另一个执行者刚认领、还在途的 running 条目不是「陈旧」，不许被误判失败。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion(task_id, 0, "running")
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["suggestions"][0]["status"] == "running"
    assert task["suggestions"][0]["error"] == ""
    assert task["suggestions"][1]["status"] == "succeeded"
    assert len(model.calls) == 1


def test_running_item_from_another_executor_keeps_task_running(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """另一个执行者还在跑一条时，本执行者跑完 pending 也不能把任务收口。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion(task_id, 0, "running")
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert task["suggestions"][0]["status"] == "running"
    assert task["suggestions"][1]["status"] == "succeeded"
    assert len(model.calls) == 1


def test_a_stale_running_item_is_failed_before_continuing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真正陈旧的 running（超过单条 job 超时）仍要判失败，避免任务卡住。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion(task_id, 0, "running", age_sec=1000)
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["suggestions"][0]["status"] == "failed"
    assert "上一次执行中断" in task["suggestions"][0]["error"]
    assert task["suggestions"][1]["status"] == "succeeded"
    assert len(model.calls) == 1


def test_retry_job_that_cannot_claim_an_in_flight_suggestion_leaves_the_task_running(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """这一条还在别人手里（running）：收尾交给它，不能把任务提前标完成。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    _set_task_status(task_id, "running")
    suggestion_id = _set_suggestion(task_id, 0, "running")
    model = _install_model(monkeypatch, FakeModel([]))

    _run_task(task_id, suggestion_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert task["suggestions"][0]["status"] == "running"
    assert model.calls == []


def test_retry_job_closes_the_task_when_the_held_suggestion_already_finished(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """认领失败但这一条已是终态：没有人会替它收尾，任务不能永久卡在 running。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])["id"]
    _set_task_status(task_id, "running")
    suggestion_id = _set_suggestion(task_id, 0, "succeeded")
    model = _install_model(monkeypatch, FakeModel([]))

    _run_task(task_id, suggestion_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["finishedAt"] is not None
    # 结论是那条建议自己的事实，收口不改写它。
    assert task["suggestions"][0]["status"] == "succeeded"
    assert model.calls == []


def test_retry_job_leaves_the_task_running_while_another_item_is_pending(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一任务还有 pending 条目：这次 job 只认领失败一条，整批收口轮不到它。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    suggestion_id = _set_suggestion(task_id, 0, "succeeded")
    model = _install_model(monkeypatch, FakeModel([]))

    _run_task(task_id, suggestion_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert task["suggestions"][0]["status"] == "succeeded"
    assert task["suggestions"][1]["status"] == "pending"
    assert model.calls == []


def test_retry_job_keeps_the_task_running_while_another_item_is_in_flight(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """另一条还在别人手里（running）：这次重试只落定自己那条，不能写终态。

    与整批同一个口径：还有 `pending` / `running` 的条目时只刷新计数，终态留给
    最后一个收尾的人。否则在途那条的结论会被一条「已完成」的任务挡住。
    """
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion(task_id, 0, "running")
    pending_id = _set_suggestion(task_id, 1, "pending")
    model = _install_model(monkeypatch, FakeModel([_answer("cat_front", [])]))

    _run_task(task_id, pending_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert task["finishedAt"] is None
    # 计数照刷：落定的那条计入成功，在途的那条仍是 running。
    assert task["succeededCount"] == 1
    assert task["suggestions"][0]["status"] == "running"
    assert task["suggestions"][1]["status"] == "succeeded"
    assert len(model.calls) == 1


def test_each_suggestion_outcome_is_audited_without_body_text(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """逐条 suggestion.finish：素材、状态、错误与用量；不记提示词/素材正文。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _install_model(
        monkeypatch,
        FakeModel([UpstreamError("上游返回 HTTP 502：bad gateway"), _answer("cat_front", [])]),
    )

    _run_task(task_id)

    finishes = [
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.suggestion.finish"
    ]
    assert len(finishes) == 2
    by_asset = {entry.detail["asset_id"]: entry for entry in finishes}
    assert by_asset[first].detail["status"] == "failed"
    assert "502" in by_asset[first].detail["error"]
    assert by_asset[second].detail["status"] == "succeeded"
    assert by_asset[second].detail["total_tokens"] == 18
    for entry in finishes:
        assert entry.detail["task_id"] == task_id
        assert entry.detail["asset_id"] in (first, second)
        assert entry.detail["library_asset_id"]
        rendered = json.dumps(entry.detail, ensure_ascii=False)
        assert "生产分类提示词" not in rendered
        assert "待分类-" not in rendered


def test_cancel_audits_every_skipped_suggestion(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]

    cancelled = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text

    finishes = [
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.suggestion.finish"
    ]
    assert len(finishes) == 2
    assert {entry.detail["asset_id"] for entry in finishes} == {first, second}
    assert {entry.detail["status"] for entry in finishes} == {"skipped"}
    assert all("取消" in entry.detail["error"] for entry in finishes)


# --------------------------------------------------------------------------- #
# 审计与建议行对齐：UPDATE 没命中的那条不许被报成「跳过 / 失败」
# --------------------------------------------------------------------------- #
def _is_suggestion_update(statement: Any) -> bool:
    table = getattr(statement, "table", None)
    return getattr(table, "name", "") == MixcutClassificationSuggestion.__tablename__


class _RaceOnSuggestionUpdate:
    """在「判定这一行该变」与「真正 UPDATE」之间插一次并发改写。

    代理会话在第一次对建议表发 UPDATE 之前先执行 `race`（同一事务内），模拟
    另一个执行者刚好在这一刻改掉了某一行：这一行不会被被测语句命中，所以它
    既不该被改写，也不该出现在逐条审计里（审计跟着命中集合走，不是先读到的集合）。
    """

    def __init__(self, session: Any, race: Callable[[Any], Awaitable[None]]) -> None:
        self._session = session
        self._race = race
        self._fired = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if not self._fired and _is_suggestion_update(statement):
            self._fired = True
            await self._race(self._session)
        return await self._session.execute(statement, *args, **kwargs)


async def _move_row(session: Any, suggestion_id: str, status: str) -> None:
    await session.execute(
        update(MixcutClassificationSuggestion)
        .where(MixcutClassificationSuggestion.id == suggestion_id)
        .values(status=status)
    )


def _settle(task_id: str) -> None:
    """收尾：把还挂着的活动建议置为失败，别留给别的用例的恢复扫描。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(MixcutClassificationSuggestion)
                .where(
                    MixcutClassificationSuggestion.task_id == task_id,
                    MixcutClassificationSuggestion.status.in_(["pending", "running"]),
                )
                .values(status="failed", error="用例收尾")
            )
            await session.commit()

    asyncio.run(run())


def _finishes(captured: list[audit.AuditEntry]) -> list[audit.AuditEntry]:
    return [
        entry
        for entry in captured
        if entry.action == "mixcut.classification.suggestion.finish"
    ]


def test_cancel_audits_only_the_rows_it_actually_skipped(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """取消时被 worker 抢先认领成 running 的那条不会被跳过，也不许报成「已跳过」。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    victim = _set_suggestion(task_id, 0, "pending")
    _set_suggestion(task_id, 1, "pending")

    async def run() -> None:
        async with get_session_factory()() as session:
            proxy = _RaceOnSuggestionUpdate(
                session, lambda target: _move_row(target, victim, "running")
            )
            actor = CurrentUser(
                id=owner_id,
                name="admin",
                permissions=frozenset({"mixcut:asset:classify"}),
            )
            await classification_tasks.cancel_task(proxy, actor, task_id)

    asyncio.run(run())

    task = _task(client, headers, task_id)
    by_asset = {item["assetId"]: item for item in task["suggestions"]}
    # 抢先被认领的那条照旧跑（在途），另一条才是真正被跳过的。
    assert by_asset[first]["status"] == "running"
    assert by_asset[second]["status"] == "skipped"
    finishes = _finishes(captured_audit)
    assert [entry.detail["asset_id"] for entry in finishes] == [second]
    cancel_entry = next(
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.task.cancel"
    )
    assert cancel_entry.detail["skipped"] == 1
    _settle(task_id)


def test_enqueue_failure_audits_only_the_rows_it_actually_failed(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """入队失败收尾时，中间被认领成 running 的那条不会被判失败，也不进审计。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    victim = _set_suggestion(task_id, 0, "pending")
    _set_suggestion(task_id, 1, "pending")

    async def run() -> None:
        async with get_session_factory()() as session:
            proxy = _RaceOnSuggestionUpdate(
                session, lambda target: _move_row(target, victim, "running")
            )
            await classification_tasks._fail_enqueue(
                proxy, task_id, "分类任务排队失败，请重新发起", actor_id=owner_id
            )

    asyncio.run(run())

    task = _task(client, headers, task_id)
    by_asset = {item["assetId"]: item for item in task["suggestions"]}
    assert task["status"] == "failed"
    assert by_asset[first]["status"] == "running"
    assert by_asset[first]["error"] == ""
    assert by_asset[second]["status"] == "failed"
    assert "排队失败" in by_asset[second]["error"]
    finishes = _finishes(captured_audit)
    assert [entry.detail["asset_id"] for entry in finishes] == [second]
    _settle(task_id)


def test_batch_abort_audits_only_the_rows_it_actually_failed(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """整批中止时，刚好被别处判成功的那条不会被判失败，也不进审计。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    victim = _set_suggestion(task_id, 0, "pending")
    _set_suggestion(task_id, 1, "pending")

    async def run() -> None:
        async with get_session_factory()() as session:
            proxy = _RaceOnSuggestionUpdate(
                session, lambda target: _move_row(target, victim, "succeeded")
            )
            await classification_worker._fail_remaining(
                proxy, task_id, "整批中止：模型不可用", actor_id=owner_id
            )

    asyncio.run(run())

    task = _task(client, headers, task_id)
    by_asset = {item["assetId"]: item for item in task["suggestions"]}
    assert by_asset[first]["status"] == "succeeded"
    assert by_asset[second]["status"] == "failed"
    assert "整批中止" in by_asset[second]["error"]
    finishes = _finishes(captured_audit)
    assert [entry.detail["asset_id"] for entry in finishes] == [second]


def test_stale_running_item_is_audited_without_body_text(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """上一次执行中断的 running 条目判失败时，也要留下逐条审计。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion(task_id, 0, "running", age_sec=1000)
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)

    finishes = [
        entry
        for entry in _finishes(captured_audit)
        if entry.detail["asset_id"] == first
    ]
    assert len(finishes) == 1
    detail = finishes[0].detail
    assert detail["status"] == "failed"
    assert "上一次执行中断" in detail["error"]
    assert detail["task_id"] == task_id
    assert detail["library_asset_id"]
    assert detail["total_tokens"] == 0
    assert detail["elapsed_ms"] == 0
    rendered = json.dumps(detail, ensure_ascii=False)
    assert "生产分类提示词" not in rendered
    assert "待分类-" not in rendered
    assert len(model.calls) == 1


# --------------------------------------------------------------------------- #
# T3 · 分批执行：每个 job 只处理自己的 position 区间
# --------------------------------------------------------------------------- #
def _many_references(
    client: TestClient, headers: dict[str, str], owner_id: str, count: int
) -> list[str]:
    return [_video_reference(client, headers, owner_id) for _ in range(count)]


def test_batch_jobs_only_process_their_own_position_window(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """6 条 + 批大小 2：三个 job 分别只处理 0–1 / 2–3 / 4–5，调用总数 6 不重复。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 6)
    task_id = _create(client, headers, references)["id"]
    monkeypatch.setattr(classification_worker, "CLASSIFY_BATCH_SIZE", 2)
    model = _install_model(
        monkeypatch, FakeModel([_answer("cat_front", []) for _ in range(6)])
    )

    _run_batch(task_id, 0)
    assert len(model.calls) == 2
    task = _task(client, headers, task_id)
    assert [row["status"] for row in task["suggestions"]] == [
        "succeeded",
        "succeeded",
        "pending",
        "pending",
        "pending",
        "pending",
    ]
    assert task["status"] == "running", "其他批次未跑完时不能提前收口"

    _run_batch(task_id, 1)
    assert len(model.calls) == 4
    statuses = [row["status"] for row in _task(client, headers, task_id)["suggestions"]]
    assert statuses[:4] == ["succeeded"] * 4
    assert statuses[4:] == ["pending", "pending"]

    _run_batch(task_id, 2)
    assert len(model.calls) == 6
    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert [row["status"] for row in task["suggestions"]] == ["succeeded"] * 6
    assert task["succeededCount"] == 6


def test_duplicate_batch_delivery_does_not_call_the_model_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一 batchIndex 被重复投递：区间内已没有 pending，第二次不产生调用。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 6)
    task_id = _create(client, headers, references)["id"]
    monkeypatch.setattr(classification_worker, "CLASSIFY_BATCH_SIZE", 2)
    model = _install_model(
        monkeypatch, FakeModel([_answer("cat_front", []) for _ in range(6)])
    )

    _run_batch(task_id, 0)
    _run_batch(task_id, 0)

    assert len(model.calls) == 2
    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert [row["status"] for row in task["suggestions"]] == [
        "succeeded",
        "succeeded",
        "pending",
        "pending",
        "pending",
        "pending",
    ]


def test_batch_exception_fails_only_its_window_and_task_still_completes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """batch 1 抛普通异常：只把 2–3 判失败；0/2 结果保留，最终 completed（失败计数）。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 6)
    task_id = _create(client, headers, references)["id"]
    monkeypatch.setattr(classification_worker, "CLASSIFY_BATCH_SIZE", 2)
    model = _install_model(
        monkeypatch, FakeModel([_answer("cat_front", []) for _ in range(4)])
    )

    real_run_pending = classification_worker._run_pending

    async def failing_run_pending(
        session: Any,
        task: Any,
        snapshot: Any,
        taxonomy: Any,
        *,
        position_start: int | None = None,
        position_end: int | None = None,
    ) -> None:
        if position_start == 2:
            raise RuntimeError("batch boom")
        await real_run_pending(
            session,
            task,
            snapshot,
            taxonomy,
            position_start=position_start,
            position_end=position_end,
        )

    monkeypatch.setattr(classification_worker, "_run_pending", failing_run_pending)

    _run_batch(task_id, 0)
    assert len(model.calls) == 2
    _run_batch(task_id, 1)  # 区间异常 → 只失败 [2,4)
    task = _task(client, headers, task_id)
    assert [row["status"] for row in task["suggestions"]] == [
        "succeeded",
        "succeeded",
        "failed",
        "failed",
        "pending",
        "pending",
    ]
    assert task["status"] == "running", "还有别的批次没跑，不能整单收口"
    assert len(model.calls) == 2, "异常批次一条都没发出去，且不自动重试"

    _run_batch(task_id, 2)
    assert len(model.calls) == 4
    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["succeededCount"] == 4
    assert task["failedCount"] == 2
    assert [row["status"] for row in task["suggestions"]] == [
        "succeeded",
        "succeeded",
        "failed",
        "failed",
        "succeeded",
        "succeeded",
    ]


def test_batch_mode_per_item_parse_failure_continues_without_retry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """单条解析失败只影响这一条；同批与后续批次继续，调用次数不增。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 4)
    task_id = _create(client, headers, references)["id"]
    monkeypatch.setattr(classification_worker, "CLASSIFY_BATCH_SIZE", 2)
    model = _install_model(
        monkeypatch,
        FakeModel(
            [
                _answer("cat_front", []),
                "我觉得是前段。",  # 解析失败：该条 failed，不自动重试
                _answer("cat_front", []),
                _answer("cat_front", []),
            ]
        ),
    )

    _run_batch(task_id, 0)
    _run_batch(task_id, 1)

    assert len(model.calls) == 4
    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["failedCount"] == 1
    assert [row["status"] for row in task["suggestions"]] == [
        "succeeded",
        "failed",
        "succeeded",
        "succeeded",
    ]


def test_batch_mode_task_abort_still_fails_the_whole_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模型失去视频能力是任务级配置错误：多批次也整单失败、一条请求都不发。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 4)
    task_id = _create(client, headers, references)["id"]
    monkeypatch.setattr(classification_worker, "CLASSIFY_BATCH_SIZE", 2)
    _drop_video_capability(monkeypatch)
    model = _install_model(monkeypatch, FakeModel([]))

    _run_batch(task_id, 0)

    assert len(model.calls) == 0
    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert [row["status"] for row in task["suggestions"]] == ["failed"] * 4


def test_cancelled_multi_job_task_skips_all_and_never_calls_the_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """取消之后剩下的批次 job 只读任务状态：全部 skipped，不产生任何付费调用。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 6)
    task_id = _create(client, headers, references)["id"]
    monkeypatch.setattr(classification_worker, "CLASSIFY_BATCH_SIZE", 2)
    model = _install_model(monkeypatch, FakeModel([]))

    cancelled = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "cancelled"

    _run_batch(task_id, 0)
    _run_batch(task_id, 1)
    _run_batch(task_id, 2)

    assert len(model.calls) == 0
    task = _task(client, headers, task_id)
    assert task["status"] == "cancelled"
    assert [row["status"] for row in task["suggestions"]] == ["skipped"] * 6


def test_fifty_items_run_across_five_batches_and_finish_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """50 条 = 5 个 10 条批次：每批 10 次调用，最后一次才收口；总计恰好 50 次。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    references = _many_references(client, headers, owner_id, 50)
    task_id = _create(client, headers, references)["id"]
    model = _install_model(
        monkeypatch, FakeModel([_answer("cat_front", []) for _ in range(50)])
    )

    for batch_index in range(5):
        _run_batch(task_id, batch_index)
        assert len(model.calls) == (batch_index + 1) * 10
        task = _task(client, headers, task_id)
        expected_status = "completed" if batch_index == 4 else "running"
        assert task["status"] == expected_status

    task = _task(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["succeededCount"] == 50
    assert [row["status"] for row in task["suggestions"]] == ["succeeded"] * 50


def test_worker_falls_back_to_backup_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    backup_model = f"{PROVIDER}/vlm2"
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
            [
                {"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text", "video"]},
                {"id": backup_model, "upstream": "vlm2", "capabilities": ["text", "video"]},
                {"id": TEXT_MODEL, "upstream": "text-small", "capabilities": ["text"]},
            ]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )
    _save_settings(client, headers, fallbackModel=backup_model)
    reference_id = _video_reference(client, headers, owner_id)
    created = _create(client, headers, [reference_id])
    model = _install_model(monkeypatch, FakeModel(["不是 JSON", _answer("cat_front", [])]))

    _run_task(created["id"])

    task = _task(client, headers, created["id"])
    assert task["status"] == "completed"
    assert task["settings"]["fallbackModel"] == backup_model
    row = task["suggestions"][0]
    assert row["status"] == "succeeded"
    assert row["categoryId"] == "cat_front"
    assert [call.request.model for call in model.calls] == [VIDEO_MODEL, backup_model]
    # 两次调用都已计费：用量按尝试累加
    assert row["totalTokens"] == 36
    assert row["rawResponse"].startswith("```json")
