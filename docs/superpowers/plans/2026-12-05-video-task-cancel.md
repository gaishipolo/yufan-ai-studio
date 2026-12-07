# 视频任务取消 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让视频生成任务在「系统内排队」和「供应商排队（PENDING）」两个阶段都能真正取消，已开始生成的任务明确拒绝取消。

**Architecture:** 不引入 Celery / BullMQ，复用现有 `queued_jobs` 队列与 `generation` 框架。取消拆成两层：本地未提交的排队任务用一条条件 UPDATE 置 `cancelled`（runner 的 `mark_submitting` CAS 会自动拦住提交）；已提交的任务先调驱动 `cancel()`，只有供应商确认成功才落本地 `cancelled`。供应商取消结果未知时本地保持 `running`，由下一跳轮询看到上游 `CANCELED` 后落 `cancelled`。只做视频任务，生图任务不开放取消。

**Tech Stack:** Python 3.11+、SQLAlchemy 2 async、FastAPI、pydantic（`core.schema.CamelModel`）、React 18 + Vite + React Query + Vitest。

**Spec:** 无独立 spec；需求与取舍来自 2026-12-05 对话，已记录在本文件「背景与已定口径」一节。

## 背景与已定口径

- 系统内排队：`video_tasks.status = queued`，且 `submit_attempts = 0`、`external_id IS NULL`。取消只改本地状态，**不调用供应商**，不会产生费用。
- 提交中：`submit_attempts > 0` 且还没有 `external_id`。供应商可能已受理，**拒绝取消**，让用户稍后重试。
- 供应商排队：已有 `external_id`，供应商仍是 PENDING。调用驱动 `cancel()`；百炼只允许取消 PENDING，生成中/已结束会拒绝。
- 供应商生成中：无法取消。驱动拒绝后返回 409，本地保持 `running`。
- 供应商取消失败或结果未知（超时/网络错误）：本地**保持 `running`**，返回 502；下一跳轮询看到上游 `CANCELED` 时落 `cancelled`。
- 已取消是终态：不再提交、不再轮询、不再被启动恢复捞起；任务中心显示「已取消」。
- 权限拆两个：`task:cancel`（取消自己的）与 `task:cancel:any`（取消他人的）。内置 `editor` 的 `task:*` 自动覆盖；不新增角色。
- 审计动作 `task.cancel`，记录 outcome：`local` / `provider` / `rejected` / `unsupported` / `unknown` / `provider_confirmed_local_missed`。
- **不引入 Celery / BullMQ**：现有 DB 队列已有租约、fencing token、延迟重投、幂等键、死信与停机 `release`；供应商取消是领域动作，不是队列能力。
- 只做视频。生图 `image_jobs` 不开放取消入口；框架层若收到供应商 `CANCELLED`，存储不支持时按失败收尾（本计划不扩生图 UI）。

## Global Constraints

- 不新增数据库迁移：`video_tasks.status` 是 `String(20)`，`cancelled` 可直接落库。
- 本地取消必须是**一条带谓词的 UPDATE**，禁止「先读后写」：并发提交窗口靠 `status IN (queued, running)`、`submit_attempts = 0`、`external_id IS NULL` 三个条件一起挡住。
- 供应商取消只有在驱动显式声明 `supports_cancel = True` 时才发起；未声明的驱动直接 501，本地不改。
- 只有供应商确认成功才把本地置 `cancelled`；任何异常/未知都保持 `running`（除非重读到已被并发取消）。
- 每次改接口跑 `cd api && PYTHONPATH=src .venv/Scripts/python -m cli export-openapi`（四份生成物同一提交）。
- 前端改契约或新增接口后跑 `cd studio && npm run gen:mock-coverage`。
- 权限码描述用平实语言，并点名相邻权限；取消他人任务不认 `task:read:all`。
- 后端验证：`pytest`、`ruff check src tests migrations`、`mypy --platform win32 src`；前端 `npm run verify`。
- 全量后端只在阶段边界跑，命令前加 `NO_PROXY=`。

---

### Task 1: 让 `cancelled` 进入视频任务域与任务中心

**Files:**
- Modify: `api/src/modules/task/enums.py`
- Modify: `api/src/modules/task/schema.py:29-52,129-146`
- Modify: `api/src/modules/task/repository.py:82-102`
- Modify: `api/src/modules/task/pipeline.py:82-84`
- Modify: `api/src/core/ports/generation_feed.py:26-28,89-97`
- Modify: `api/src/modules/task/feed_schema.py:48-53`
- Modify: `api/src/modules/task/feed_service.py:103-112,168-183`
- Modify: `api/src/modules/image/feed_provider.py:73-78`
- Test: `api/tests/test_task_api.py:92-100`
- Test: `api/tests/test_task_feed.py:125-150` + 新用例

**Interfaces:**
- Produces: `TaskStatus.CANCELLED = "cancelled"`、`TaskStatusFilter.CANCELLED`、`STATUS_LABEL[TaskStatus.CANCELLED] = "已取消"`、`TaskStats.cancelled`、`TaskFeedStats.cancelled`、`GenerationFeedStats.cancelled`、`FeedGroup` 新增 `"cancelled"`。
- Produces: `VideoTaskStore` 的终态集合变为 `completed / failed / cancelled`。
- Consumes: 无。

- [x] **Step 1: 写失败测试（统计与分组）**

在 `api/tests/test_task_api.py` 把统计求和改成包含 `cancelled`：

```python
def test_list_shape_and_stats(client: TestClient, api: str) -> None:
    data = client.get(f"{api}/tasks", params={"pageSize": 5}).json()["data"]
    assert data["pageSize"] == 5
    assert isinstance(data["items"], list)
    stats = data["stats"]
    assert stats["all"] == sum(
        stats[k] for k in ("queued", "running", "completed", "failed", "cancelled")
    )
    assert {"id", "status", "model", "durationSec", "aspectRatio", "createdAt"} <= set(
        data["items"][0]
    )
```

在 `api/tests/test_task_feed.py` 把现有混排用例里的统计求和**这一处**改成包含 `cancelled`（函数其余行不动）：

```python
    assert stats["all"] == sum(
        stats[key]
        for key in ("running", "completed", "failed", "attention", "cancelled")
    )
```

同文件的 `test_feed_stats_only_total_follows_status_tab` 参数化列表加入 `"cancelled"`：

```python
@pytest.mark.parametrize(
    "status",
    ["all", "queued", "running", "completed", "failed", "attention", "cancelled"],
)
```

同文件追加一个取消分组用例：

```python
async def test_feed_video_cancelled_group_and_tab(client: TestClient) -> None:
    """已取消是独立分组：不能被并进 failed，也不能在取消页签里消失。"""
    from sqlalchemy import delete

    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async with get_session_factory()() as session:
        task = VideoTask(
            title="聚合测试已取消",
            prompt="聚合测试",
            status="cancelled",
            model="Seedance 2.5",
            author_id=ADMIN,
            author_name="聚合测试",
            created_at=datetime(2030, 4, 1, tzinfo=UTC),
        )
        session.add(task)
        await session.flush()
        task_id = task.id
        await session.commit()

    try:
        data = client.get(
            f"{API}/tasks/feed",
            params={"source": "video", "status": "cancelled", "scope": "all"},
        ).json()["data"]
        item = next(entry for entry in data["items"] if entry["id"] == task_id)
        assert item["status"] == "cancelled"
        assert item["group"] == "cancelled"
        assert data["stats"]["cancelled"] >= 1
    finally:
        async with get_session_factory()() as session:
            await session.execute(delete(VideoTask).where(VideoTask.id == task_id))
            await session.commit()
```

- [x] **Step 2: 跑测试确认失败**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_task_api.py::test_list_shape_and_stats tests/test_task_feed.py::test_feed_video_cancelled_group_and_tab -q
```
Expected: FAIL —— `stats` 没有 `cancelled` 键，或 `FeedStatus` 不接受 `cancelled`。

- [x] **Step 3: 实现状态与统计**

`api/src/modules/task/enums.py`：

```python
class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskStatusFilter(StrEnum):
    """列表筛选值：`all` 与具体状态并列，避免路由层出现联合类型。"""

    ALL = "all"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
```

同文件的 `STATUS_LABEL` 增加：

```python
STATUS_LABEL: dict[TaskStatus, str] = {
    TaskStatus.QUEUED: "排队中",
    TaskStatus.RUNNING: "生成中",
    TaskStatus.COMPLETED: "已完成",
    TaskStatus.FAILED: "生成失败",
    TaskStatus.CANCELLED: "已取消",
}
```

`api/src/modules/task/schema.py` 的 `TaskStats` 增加字段；同时把 `TaskOut.status` 的描述补上 `cancelled`：

```python
class TaskStats(CamelModel):
    """各状态任务数：不受状态筛选影响，但受搜索/范围影响。"""

    all: int = Field(default=0, description="总数")
    queued: int = Field(default=0, description="排队中")
    running: int = Field(default=0, description="生成中")
    completed: int = Field(default=0, description="已完成")
    failed: int = Field(default=0, description="失败")
    cancelled: int = Field(default=0, description="已取消")
```

```python
    status: TaskStatus = Field(
        description="状态：queued 排队 / running 生成中 / completed 完成 / failed 失败 / cancelled 已取消"
    )
```

`api/src/modules/task/repository.py`：

```python
    async def count_by_status(self, stmt: Select[Any]) -> TaskStats:
        count_stmt = select(VideoTask.status, func.count())
        if stmt.whereclause is not None:
            count_stmt = count_stmt.where(stmt.whereclause)
        count_stmt = count_stmt.group_by(VideoTask.status)

        rows = (await self.session.execute(count_stmt)).all()

        counts = {str(status): int(total) for status, total in rows}
        return TaskStats(
            all=sum(counts.values()),
            queued=counts.get(TaskStatus.QUEUED.value, 0),
            running=counts.get(TaskStatus.RUNNING.value, 0),
            completed=counts.get(TaskStatus.COMPLETED.value, 0),
            failed=counts.get(TaskStatus.FAILED.value, 0),
            cancelled=counts.get(TaskStatus.CANCELLED.value, 0),
        )
```

`api/src/modules/task/pipeline.py` 的终态集合：

```python
_TERMINAL = (
    TaskStatus.COMPLETED.value,
    TaskStatus.FAILED.value,
    TaskStatus.CANCELLED.value,
)
```

- [x] **Step 4: 实现 feed 分组与统计**

`api/src/core/ports/generation_feed.py`：

```python
FeedGroup = Literal[
    "all", "queued", "running", "completed", "failed", "attention", "cancelled"
]
```

```python
class GenerationFeedStats(CamelModel):
    """筛选前（但受关键词 / 范围影响）的分组计数，与 `TaskFeedStats` 同口径。"""

    all: int = Field(default=0, description="总数")
    running: int = Field(default=0, description="进行中，含排队")
    completed: int = Field(default=0, description="已完成且有成图")
    failed: int = Field(default=0, description="失败")
    attention: int = Field(default=0, description="已完成但没有成图，或状态未知")
    cancelled: int = Field(default=0, description="已取消（当前只有视频任务会产生）")
```

`api/src/modules/task/feed_schema.py`：

```python
class TaskFeedStats(CamelModel):
    all: int = Field(default=0, description="总数")
    running: int = Field(default=0, description="正在执行，包含排队")
    completed: int = Field(default=0, description="生成完成，不代表人工验收通过")
    failed: int = Field(default=0, description="执行失败")
    attention: int = Field(default=0, description="等待核对、免费额度、登录或人工处理")
    cancelled: int = Field(default=0, description="已取消")
```

`api/src/modules/task/feed_service.py` 的统计循环与视频统计：

```python
    stats = TaskFeedStats()
    for name in ("all", "running", "completed", "failed", "attention", "cancelled"):
        setattr(stats, name, getattr(stats, name) + getattr(image_page.stats, name))
    base = service.repo.base_query(query, actor) if want_video else None
    if base is not None:
        video_stats = await service.repo.count_by_status(base)
        stats.all += video_stats.all
        stats.running += video_stats.running + video_stats.queued
        stats.completed += video_stats.completed
        stats.failed += video_stats.failed
        stats.cancelled += video_stats.cancelled
```

同一文件里视频条目的分组保持原样（`cancelled` 会原样落到 `group`）：

```python
                    group="running" if video.status == "queued" else video.status,
```

`api/src/modules/image/feed_provider.py` 的 `_status_condition` 增加取消页签：

```python
def _status_condition(status: str) -> Any:
    if status in _GROUPS:
        return literal(status) == _GROUP
    if status == "queued":
        return ImageJob.status == STATUS_QUEUED
    if status == "cancelled":
        # 生图没有取消状态：返回一个恒假条件，避免取消页签退化成「显示全部生图」。
        return ImageJob.status == "cancelled"
    return None
```

- [x] **Step 5: 跑测试确认通过**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_task_api.py::test_list_shape_and_stats tests/test_task_feed.py -q
```
Expected: PASS。

- [x] **Step 6: 重新导出契约并检查**

Run:
```bash
cd api
PYTHONPATH=src .venv/Scripts/python -m cli export-openapi
PYTHONPATH=src .venv/Scripts/python -m cli export-openapi --check
```
Expected: 生成 `docs/openapi.json`、`docs/API.md`、`studio/src/shared/api/schema.ts`、`studio/src/shared/api/permissions.ts`，检查通过。

- [x] **Step 7: 提交**

```bash
git add api/src/modules/task/enums.py api/src/modules/task/schema.py \
  api/src/modules/task/repository.py api/src/modules/task/pipeline.py \
  api/src/core/ports/generation_feed.py api/src/modules/task/feed_schema.py \
  api/src/modules/task/feed_service.py api/src/modules/image/feed_provider.py \
  api/tests/test_task_api.py api/tests/test_task_feed.py \
  api/docs/openapi.json api/docs/API.md \
  studio/src/shared/api/schema.ts studio/src/shared/api/permissions.ts
git commit -m "feat(task): 增加已取消状态与任务中心分组"
```

---

### Task 2: 取消接口（本地排队 + 供应商排队调用路径）

**Files:**
- Modify: `api/src/modules/task/permissions.py`
- Modify: `api/src/modules/task/dependencies.py`
- Modify: `api/src/modules/task/schema.py`（`TaskOut` 增加 `can_cancel`）
- Modify: `api/src/modules/task/service.py`（新增 `cancel_task` 及内部助手）
- Modify: `api/src/modules/task/router.py`
- Modify: `api/src/infra/ai/base.py`（新增 `CancelCapable` 可选协议）
- Test: `api/tests/test_task_api.py`（追加取消用例）

**Interfaces:**
- Produces: `TaskOut.can_cancel: bool`、`POST /api/v1/tasks/{task_id}/cancel -> ApiResponse[TaskOut]`。
- Produces: 权限码 `task:cancel`、`task:cancel:any`。
- Produces: `CancelCapable` 协议（`supports_cancel: bool`），供 Task 4 的百炼驱动声明。
- Consumes: Task 1 的 `TaskStatus.CANCELLED` 与终态集合。

- [x] **Step 1: 写失败测试**

在 `api/tests/test_task_api.py` 末尾追加：

```python
def _create_for(
    client: TestClient, api: str, headers: dict[str, str], **overrides: object
) -> dict:
    payload = {
        "prompt": "取消测试",
        "model": "Seedance 2.5",
        "durationSec": 5,
        "aspectRatio": "9:16",
    } | overrides
    resp = client.post(f"{api}/tasks", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def _set_task_fields(task_id: str, **values: object) -> None:
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async def run() -> None:
        async with get_session_factory()() as session:
            task = await session.get(VideoTask, task_id)
            assert task is not None
            for key, value in values.items():
                setattr(task, key, value)
            await session.commit()

    asyncio.run(run())


def _task_row(task_id: str) -> dict:
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async def run() -> dict:
        async with get_session_factory()() as session:
            task = await session.get(VideoTask, task_id)
            assert task is not None
            return {
                "status": task.status,
                "external_id": task.external_id,
                "submit_attempts": task.submit_attempts,
                "finished_at": task.finished_at,
                "error_message": task.error_message,
            }

    return asyncio.run(run())


def test_cancel_queued_task_is_idempotent_and_audited(client: TestClient, api: str) -> None:
    import json

    from sqlalchemy import select

    from db.audit import AuditEvent
    from db.session import get_session_factory

    owner = _bearer(
        client,
        "cancel-owner",
        "取消排队",
        ["task:read", "task:create", "task:update", "task:delete", "task:cancel"],
    )
    task = _create_for(client, api, owner)
    # 测试库可能被后台 worker 推进过：把「还没开始提交」的现场固定下来。
    _set_task_fields(
        task["id"], status="queued", external_id=None, submit_attempts=0
    )

    first = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["status"] == "cancelled"
    assert first.json()["data"]["canCancel"] is False

    second = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert second.status_code == 200, second.text
    assert second.json()["data"]["status"] == "cancelled"

    row = _task_row(task["id"])
    assert row["status"] == "cancelled"
    assert row["finished_at"] is not None
    assert row["error_message"] is None

    async def audit_detail() -> dict:
        async with get_session_factory()() as session:
            event = await session.scalar(
                select(AuditEvent).where(
                    AuditEvent.action == "task.cancel",
                    AuditEvent.target_id == task["id"],
                )
            )
            assert event is not None
            return json.loads(event.detail)

    detail = asyncio.run(audit_detail())
    assert detail["outcome"] == "local"


def test_cancel_during_submit_is_rejected(client: TestClient, api: str) -> None:
    owner = _bearer(
        client, "cancel-submitting", "提交中取消", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="queued", external_id=None, submit_attempts=1
    )

    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert resp.status_code == 409, resp.text
    assert "提交中" in resp.json()["message"]
    assert _task_row(task["id"])["status"] == "queued"


def test_cancel_finished_task_is_rejected(client: TestClient, api: str) -> None:
    owner = _bearer(
        client, "cancel-finished", "结束任务取消", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(task["id"], status="completed")

    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert resp.status_code == 409, resp.text
    assert "已结束" in resp.json()["message"]
    assert _task_row(task["id"])["status"] == "completed"


def test_cancel_other_users_task_requires_cancel_any(
    client: TestClient, api: str
) -> None:
    owner = _bearer(
        client, "cancel-owner-2", "被取消者", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="queued", external_id=None, submit_attempts=0
    )

    peer = _bearer(
        client, "cancel-peer", "只能取消自己", ["task:read", "task:cancel"]
    )
    denied = client.post(f"{api}/tasks/{task['id']}/cancel", headers=peer)
    assert denied.status_code == 403, denied.text

    operator = _bearer(
        client, "cancel-op", "客服取消", ["task:read", "task:cancel", "task:cancel:any"]
    )
    allowed = client.post(f"{api}/tasks/{task['id']}/cancel", headers=operator)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["data"]["status"] == "cancelled"


def test_cancel_running_task_calls_provider_and_marks_cancelled(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.ai.router import ModelRouter

    owner = _bearer(
        client, "cancel-provider", "供应商取消", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="running", external_id="run-1:task-1", submit_attempts=0
    )

    calls: list[str] = []

    class _Provider:
        supports_cancel = True

        async def cancel(self, external_id: str) -> None:
            calls.append(external_id)

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Provider(),
    )

    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert resp.status_code == 200, resp.text
    assert calls == ["run-1:task-1"]
    assert _task_row(task["id"])["status"] == "cancelled"


def test_cancel_provider_rejection_keeps_running(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.exceptions import Conflict
    from infra.ai.router import ModelRouter

    owner = _bearer(
        client, "cancel-reject", "供应商拒绝", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="running", external_id="run-1:task-2", submit_attempts=0
    )

    class _Provider:
        supports_cancel = True

        async def cancel(self, external_id: str) -> None:
            raise Conflict("上游已开始生成，无法取消")

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Provider(),
    )

    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert resp.status_code == 409, resp.text
    assert "无法取消" in resp.json()["message"]
    assert _task_row(task["id"])["status"] == "running"


def test_cancel_unsupported_provider_keeps_running(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.ai.router import ModelRouter

    owner = _bearer(
        client, "cancel-unsupported", "不支持取消", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="running", external_id="run-1:task-3", submit_attempts=0
    )

    class _Provider:
        pass

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Provider(),
    )

    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert resp.status_code == 501, resp.text
    assert _task_row(task["id"])["status"] == "running"


def test_can_cancel_projection_follows_state_and_provider(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.ai.router import ModelRouter

    owner = _bearer(
        client, "cancel-projection", "可见性", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="queued", external_id=None, submit_attempts=0
    )

    detail = client.get(f"{api}/tasks/{task['id']}", headers=owner).json()["data"]
    assert detail["canCancel"] is True, "未提交的排队任务可以直接取消"

    _set_task_fields(
        task["id"], status="running", external_id="run-1:task-4", submit_attempts=0
    )

    class _Supported:
        supports_cancel = True

        async def cancel(self, external_id: str) -> None:
            return None

    class _Unsupported:
        pass

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Supported(),
    )
    detail = client.get(f"{api}/tasks/{task['id']}", headers=owner).json()["data"]
    assert detail["canCancel"] is True

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Unsupported(),
    )
    detail = client.get(f"{api}/tasks/{task['id']}", headers=owner).json()["data"]
    assert detail["canCancel"] is False
```

- [x] **Step 2: 跑测试确认失败**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_task_api.py -q -k "cancel"
```
Expected: FAIL —— 接口 404 / `canCancel` 缺失。

- [x] **Step 3: 增加权限点与依赖**

`api/src/modules/task/permissions.py`：

```python
PERM_CANCEL = "task:cancel"
PERM_CANCEL_ANY = "task:cancel:any"
```

```python
    PermissionSpec(
        PERM_CANCEL,
        "取消自己的生成任务",
        group="内容生产",
        description="只能取消未开始的排队任务；已提交供应商的仅在上游仍排队时可取消",
        pages=("page:task-center",),
    ),
    PermissionSpec(
        PERM_CANCEL_ANY,
        "取消他人的生成任务",
        group="内容生产",
        description="影响别人正在或即将执行的生成；不认 task:read:all",
        pages=("page:task-center",),
    ),
```

`__all__` 增加 `"PERM_CANCEL"`、`"PERM_CANCEL_ANY"`。

`api/src/modules/task/dependencies.py`：

```python
from modules.task.permissions import (
    PERM_CANCEL,
    PERM_CREATE,
    PERM_DELETE,
    PERM_READ,
    PERM_UPDATE,
)
```

```python
TaskCancelDep = Annotated[CurrentUser, Depends(require(PERM_CANCEL))]
```

- [x] **Step 4: 增加驱动能力协议与出参字段**

`api/src/infra/ai/base.py`，在 `PollCapable` 附近追加：

```python
@runtime_checkable
class CancelCapable(Protocol):
    """供应商是否支持「取消上游任务」的显式声明。

    不声明 = 不支持。与 `supports_poll` 同一条约定：缺省按能力缺失处理，
    不要拿 `cancel()` 的空实现当作「已取消」。
    """

    supports_cancel: bool
```

`api/src/modules/task/schema.py` 的 `TaskOut` 增加：

```python
    can_cancel: bool = Field(
        default=False,
        description=(
            "任务当前是否可取消（不含权限判断）：未提交的排队任务可直接取消；"
            "已提交的只有供应商仍在排队且驱动声明支持取消时才为 true"
        ),
    )
```

- [x] **Step 5: 实现 service**

`api/src/modules/task/service.py` 顶部补充导入：

```python
from db.guarded_update import update_with_predicate
from infra.ai.base import (
    CancelCapable,
    Capability,
    ModelReferenceLimitsCapable,
    ModelSpec,
    ReferenceLimit,
    ReferenceLimitsCapable,
)
from modules.task.enums import STATUS_LABEL, AspectRatio, TaskScope, TaskStatus
from modules.task.permissions import (
    PERM_CANCEL_ANY,
    PERM_READ_ALL,
    PERM_RETRY_ANY,
)
```

在 `TaskService` 的「命令」区追加：

```python
    async def cancel_task(self, task_id: str, actor: CurrentUser) -> VideoTask:
        """取消一条视频任务。

        两层语义：
        - 未提交供应商：一条条件 UPDATE 就够。runner 的 `mark_submitting` 谓词是
          「状态不在终态」，写入成功后提交会自然被拦住；
        - 已提交供应商：先调驱动 `cancel()`，**只有供应商确认成功**才落本地取消。
          结果未知时保持 running，等轮询看到上游 CANCELED 再收口。
        """
        task = await self.repo.get_or_404(task_id, "任务不存在")
        if task.author_id != actor.id and not actor.has(PERM_CANCEL_ANY):
            raise Forbidden("无权取消他人的生成任务")

        if task.status == TaskStatus.CANCELLED.value:
            return task
        if task.status not in (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value):
            label = STATUS_LABEL[TaskStatus(task.status)]
            raise Conflict(f"任务已结束（{label}），不能取消")
        if not task.external_id and task.submit_attempts > 0:
            raise Conflict(
                "任务正在提交中（已发出请求、尚未拿到供应商任务号），"
                "此刻取消可能造成供应商侧继续计费却无法停止；请稍后重试"
            )

        if task.external_id:
            model = task.model_id or task.model
            if not self._provider_supports_cancel(model):
                raise NotImplementedFeature(
                    "该供应商不支持自动取消上游任务，请到供应商控制台核对"
                )
            provider = self.router.provider_for(model)
            try:
                await provider.cancel(task.external_id)
            except NotImplementedFeature:
                await self._audit_cancel(actor, task, outcome="unsupported")
                raise
            except Conflict as exc:
                await self._audit_cancel(
                    actor, task, outcome="rejected", error=str(exc)
                )
                fresh = await self._reload_task(task_id)
                if fresh.status == TaskStatus.CANCELLED.value:
                    return fresh
                raise
            except BadRequest as exc:
                await self._audit_cancel(
                    actor, task, outcome="rejected", error=str(exc)
                )
                raise
            except Exception as exc:  # noqa: BLE001 - 结果未知必须保持 running
                await self._audit_cancel(
                    actor, task, outcome="unknown", error=str(exc)
                )
                raise UpstreamError(
                    f"供应商取消结果未知：{exc}，请稍后重试"
                ) from exc

            if not await self._mark_cancelled(task_id, external_id=task.external_id):
                fresh = await self._reload_task(task_id)
                await self._audit_cancel(
                    actor, fresh, outcome="provider_confirmed_local_missed"
                )
                return fresh
            await self.session.commit()
            await self._audit_cancel(actor, task, outcome="provider")
            return await self._reload_task(task_id)

        if not await self._mark_cancelled(task_id, external_id=None):
            fresh = await self._reload_task(task_id)
            if fresh.status == TaskStatus.CANCELLED.value:
                return fresh
            if not fresh.external_id and fresh.submit_attempts > 0:
                raise Conflict(
                    "任务正在提交中（已发出请求、尚未拿到供应商任务号），请稍后重试"
                )
            raise Conflict("任务状态已变化，请刷新后重试")
        await self.session.commit()
        await self._audit_cancel(actor, task, outcome="local")
        return await self._reload_task(task_id)

    def _provider_supports_cancel(self, model: str) -> bool:
        try:
            provider = self.router.provider_for(model)
        except Exception:  # noqa: BLE001 - 模型下线/路由异常按不支持处理
            return False
        return isinstance(provider, CancelCapable) and bool(provider.supports_cancel)

    async def _mark_cancelled(
        self, task_id: str, *, external_id: str | None
    ) -> bool:
        """条件置取消。`external_id` 为空时同时要求「还没提交、没有提交意图」。"""
        conditions: list[Any] = [
            VideoTask.status.in_(
                (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value)
            )
        ]
        if external_id is None:
            conditions.extend(
                [
                    VideoTask.external_id.is_(None),
                    VideoTask.submit_attempts == 0,
                ]
            )
        else:
            conditions.append(VideoTask.external_id == external_id)
        return await update_with_predicate(
            self.session,
            VideoTask,
            task_id,
            {
                "status": TaskStatus.CANCELLED.value,
                "error_message": None,
                "finished_at": datetime.now(tz=UTC),
            },
            *conditions,
        )

    async def _reload_task(self, task_id: str) -> VideoTask:
        await self.session.rollback()
        return await self.repo.get_or_404(task_id, "任务不存在")

    async def _audit_cancel(
        self,
        actor: CurrentUser,
        task: VideoTask,
        *,
        outcome: str,
        error: str = "",
    ) -> None:
        await audit(
            "task.cancel",
            actor_id=actor.id,
            target_type="video_task",
            target_id=task.id,
            detail={
                "outcome": outcome,
                "status": task.status,
                "externalId": task.external_id or "",
                "submitAttempts": task.submit_attempts,
                **({"error": error[:200]} if error else {}),
            },
        )
```

`to_out` 增加投影：

```python
    def _can_cancel(self, task: VideoTask) -> bool:
        if task.status == TaskStatus.QUEUED.value:
            return task.submit_attempts == 0 and not task.external_id
        if task.status == TaskStatus.RUNNING.value and task.external_id:
            return self._provider_supports_cancel(task.model_id or task.model)
        return False

    def to_out(self, task: VideoTask, *, favorited: bool = False) -> TaskOut:
        out = TaskOut.model_validate(task)
        out.favorited = favorited
        out.can_cancel = self._can_cancel(task)
        if not out.model_id:
            spec = self.router.spec_for(task.model)
            out.model_id = spec.id if spec else None
        return out
```

`service.py` 顶部 `core.exceptions` 增加 `NotImplementedFeature`：

```python
from core.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    InvalidState,
    NotImplementedFeature,
    RateLimited,
    UpstreamError,
)
```

- [x] **Step 6: 增加路由**

`api/src/modules/task/router.py`：

```python
from modules.task.dependencies import (
    TaskCancelDep,
    TaskCreateDep,
    TaskDeleteDep,
    TaskReadDep,
    TaskServiceDep,
    TaskUpdateDep,
)
```

```python
@router.post("/{task_id}/cancel", summary="取消生成任务")
async def cancel_task(
    service: TaskServiceDep,
    actor: TaskCancelDep,
    task_id: TaskId,
    _: None = Depends(rate_limit("task.cancel", limit=settings.rate_limit_default_per_min)),
) -> ApiResponse[TaskOut]:
    task = await service.cancel_task(task_id, actor)
    return ApiResponse.ok(await service.present(task, actor), message="任务已取消")
```

- [x] **Step 7: 跑测试确认通过**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_task_api.py -q -k "cancel or list_shape_and_stats"
NO_PROXY= .venv/Scripts/python -m pytest tests/test_task_feed.py -q
```
Expected: PASS。

- [x] **Step 8: 重新导出契约并提交**

Run:
```bash
cd api
PYTHONPATH=src .venv/Scripts/python -m cli export-openapi
PYTHONPATH=src .venv/Scripts/python -m cli export-openapi --check
```
Expected: `API.md` 新增取消接口与两个权限码，`schema.ts` 的 `TaskOut` 出现 `canCancel`。

```bash
git add api/src/modules/task/permissions.py api/src/modules/task/dependencies.py \
  api/src/modules/task/schema.py api/src/modules/task/service.py \
  api/src/modules/task/router.py api/src/infra/ai/base.py \
  api/tests/test_task_api.py api/docs/openapi.json api/docs/API.md \
  studio/src/shared/api/schema.ts studio/src/shared/api/permissions.ts
git commit -m "feat(task): 支持取消排队任务并预留供应商取消能力"
```

---

### Task 3: 前端取消入口与已取消状态

**Files:**
- Modify: `studio/src/entities/task/model/types.ts`
- Modify: `studio/src/entities/task/model/feed.types.ts`
- Modify: `studio/src/entities/task/api/task.api.ts`
- Modify: `studio/src/entities/task/api/task.queries.ts`
- Modify: `studio/src/features/task-preview/TaskPreviewModal.tsx`
- Modify: `studio/src/entities/task/ui/TaskCard.tsx`
- Modify: `studio/src/pages/task-center/TaskCenterPage.tsx`
- Modify: `studio/src/pages/studio/StudioPage.tsx`
- Modify: `studio/src/mocks/routes/task.mock.ts`
- Test: `studio/src/features/task-preview/TaskPreviewModal.test.tsx`
- Test: `studio/src/pages/studio/StudioPage.test.tsx`
- Test: `studio/src/pages/task-center/TaskCenterPage.test.tsx`

**Interfaces:**
- Consumes: Task 2 的 `POST /tasks/{id}/cancel` 与 `TaskOut.canCancel`。
- Produces: `useCancelTask()`；`VideoTask.canCancel?: boolean`；`TaskStatus` 增加 `'cancelled'`。

- [x] **Step 1: 写失败测试**

`studio/src/features/task-preview/TaskPreviewModal.test.tsx` 的 hoisted mock 增加 `cancel`，并给 `useCancelTask` 提供 mock：

```tsx
const mocks = vi.hoisted(() => ({
  task: {} as VideoTask,
  retry: vi.fn(),
  create: vi.fn(),
  download: vi.fn(),
  cancel: vi.fn(),
}));
vi.mock('@/entities/task/api/task.queries', () => ({
  useTaskDetail: () => ({ data: mocks.task, isLoading: false }),
  useRetryTask: () => ({ mutate: mocks.retry, isPending: false }),
  useDesubtitle: () => ({ mutate: mocks.create, isPending: false }),
  useToggleFavorite: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelTask: () => ({ mutate: mocks.cancel, isPending: false }),
}));
```

追加用例：

```tsx
describe('取消任务', () => {
  it('可取消时二次点击才提交，成功后由 mutation 负责刷新', () => {
    mocks.task = {
      ...mocks.task,
      status: 'queued',
      progress: 0,
      downloadable: false,
      subtitleErase: null,
      canCancel: true,
    };
    render(<TaskPreviewModal taskId="parent-a" outputUrl={null} onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '取消任务' }));
    expect(mocks.cancel).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '确认取消任务' }));
    expect(mocks.cancel).toHaveBeenCalledWith('parent-a', expect.any(Object));
  });

  it('canCancel 为 false 时不显示取消入口', () => {
    mocks.task = { ...mocks.task, canCancel: false };
    render(<TaskPreviewModal taskId="parent-a" outputUrl={null} onClose={vi.fn()} />);
    expect(screen.queryByRole('button', { name: /取消任务/ })).not.toBeInTheDocument();
  });
});
```

`studio/src/pages/studio/StudioPage.test.tsx` 的「最近生成」用例增加一条已取消任务并断言：

```tsx
          {
            id: 't-cancelled',
            title: '已取消的任务',
            model: 'Seedance 2.5',
            modelId: 'seedance-2.5',
            aspectRatio: '9:16',
            durationSec: 10,
            status: 'cancelled',
            progress: 0,
            coverUrl: '',
            prompt: 'p',
            authorId: 'u_001',
            authorName: 'test',
            favorited: false,
            downloadable: false,
            createdAt: '2026-11-18T03:30:00Z',
            updatedAt: '2026-11-18T03:31:00Z',
          },
```

```tsx
    expect(screen.getByText('已取消')).toBeInTheDocument();
```

`studio/src/pages/task-center/TaskCenterPage.test.tsx` 的 `task.queries` mock 增加 `useCancelTask`（`TaskPreviewModal` 即使没打开也会执行 hooks）：

```tsx
  useCancelTask: () => ({mutate: vi.fn(), isPending: false}),
```

同文件 stats fixture 增加 `cancelled: 0`：

```tsx
    stats: {all: 1, running: 0, completed: 1, failed: 0, attention: 0, cancelled: 0},
```

并追加：

```tsx
  it('已取消页签在筛选条里可见', () => {
    render(<App />);
    expect(screen.getByRole('button', { name: /已取消/ })).toBeInTheDocument();
  });
```

- [x] **Step 2: 跑测试确认失败**

Run:
```bash
cd studio
npx vitest run src/features/task-preview/TaskPreviewModal.test.tsx src/pages/studio/StudioPage.test.tsx src/pages/task-center/TaskCenterPage.test.tsx
```
Expected: FAIL —— 按钮不存在 / 「已取消」不存在。

- [x] **Step 3: 实现类型、API 与 mutation**

`studio/src/entities/task/model/types.ts`：

```ts
/** 任务状态机：queued → running → completed | failed | cancelled */
export type TaskStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
```

```ts
  /** 当前状态是否允许取消（不含权限判断；权限由页面另行判断） */
  canCancel?: boolean;
  /** 本次生成的花费；没有计费数据时 `state` 为 unknown —— 别当 0 显示 */
  cost?: TaskCost;
```

```ts
export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  queued: '排队中',
  running: '生成中',
  completed: '已完成',
  failed: '生成失败',
  cancelled: '已取消',
};
```

```ts
export interface TaskStats {
  all: number;
  queued: number;
  running: number;
  completed: number;
  failed: number;
  cancelled: number;
}
```

`studio/src/entities/task/model/feed.types.ts`：

```ts
export type TaskFeedStatus =
  | 'all'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'attention'
  | 'cancelled';
```

```ts
export interface TaskFeedResult extends Paginated<TaskFeedItem> {
  stats: {
    all: number;
    running: number;
    completed: number;
    failed: number;
    attention: number;
    cancelled: number;
  };
  canReadAll: boolean;
  warnings: string[];
}
```

`studio/src/entities/task/api/task.api.ts`：

```ts
  /** 取消一条视频任务；已开始生成的任务会被后端 409 拒绝 */
  cancel: (id: string) => api.post<VideoTask>(`/tasks/${id}/cancel`),
```

`studio/src/entities/task/api/task.queries.ts`：

```ts
export function useCancelTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => taskApi.cancel(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}
```

- [x] **Step 4: 实现 UI**

`studio/src/features/task-preview/TaskPreviewModal.tsx`：

导入：

```tsx
import { Bookmark, Download, RotateCcw, Wand2, XCircle } from 'lucide-react';
```

```tsx
import {
  useCancelTask,
  useDesubtitle,
  useRetryTask,
  useTaskDetail,
  useToggleFavorite,
} from '@/entities/task/api/task.queries';
```

```tsx
const STATUS_TONE = {
  queued: 'primary',
  running: 'primary',
  completed: 'ok',
  failed: 'danger',
  cancelled: 'default',
} as const;
```

组件内：

```tsx
  const cancel = useCancelTask();
  const canCancelOwn = useCan('task:cancel');
  const canCancelAny = useCan('task:cancel:any');
  const [confirmCancelId, setConfirmCancelId] = useState<string | null>(null);
```

在 `currentUserId` 之后计算：

```tsx
  const canCancel =
    Boolean(task?.canCancel) &&
    (task?.authorId === currentUserId ? canCancelOwn : canCancelAny);
```

在操作按钮区（「下载成片」之后、「重新生成」之前）插入：

```tsx
              {canCancel ? (
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<XCircle size={13} />}
                  loading={cancel.isPending}
                  title="只有尚未开始生成的任务才能取消；已开始生成会被供应商拒绝"
                  onClick={() => {
                    if (confirmCancelId !== task.id) {
                      setConfirmCancelId(task.id);
                      return;
                    }
                    cancel.mutate(task.id, {
                      onSuccess: () => {
                        setConfirmCancelId(null);
                        toast('任务已取消', 'success');
                      },
                      onError: (e) => {
                        setConfirmCancelId(null);
                        toast(e.message, 'error');
                      },
                    });
                  }}
                >
                  {confirmCancelId === task.id ? '确认取消任务' : '取消任务'}
                </Button>
              ) : null}
```

`studio/src/entities/task/ui/TaskCard.tsx` 的状态样式：

```tsx
const STATUS_STYLE: Record<VideoTask['status'], string> = {
  queued: 'bg-scrim/[0.62]',
  running: 'bg-scrim/[0.62]',
  completed: 'bg-scrim/[0.62]',
  failed: 'bg-brand/[0.92]',
  cancelled: 'bg-scrim/[0.62]',
};
```

已取消没有成片，不再显示「预览」入口：

```tsx
          {task.status !== 'failed' && task.status !== 'cancelled' && (
            <span className="absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-xs border border-white/20 bg-scrim/50 px-1.5 py-px text-micro text-white opacity-0 backdrop-blur-[6px] transition-opacity group-hover:opacity-100 focus-within:opacity-100">
              <Play size={9} className="fill-current" />
              预览
            </span>
          )}
```

`studio/src/pages/task-center/TaskCenterPage.tsx`：

```tsx
  const status = (
    ['all', 'queued', 'running', 'completed', 'failed', 'attention', 'cancelled'].includes(
      statusParam,
    )
      ? statusParam
      : 'all'
  ) as StatusFilter;
```

```tsx
  const statusTabs: TabItem<StatusFilter>[] = [
    { value: 'all', label: '全部', count: stats?.all },
    { value: 'running', label: '进行中', count: stats?.running },
    { value: 'completed', label: '已完成', count: stats?.completed },
    { value: 'failed', label: '失败', count: stats?.failed },
    { value: 'cancelled', label: '已取消', count: stats?.cancelled },
    { value: 'attention', label: '待处理', count: stats?.attention },
  ];
```

`studio/src/pages/studio/StudioPage.tsx` 的「最近生成」状态芯片改成：

```tsx
                <Chip
                  tone={
                    task.status === 'completed'
                      ? 'ok'
                      : task.status === 'failed'
                        ? 'danger'
                        : task.status === 'cancelled'
                          ? 'default'
                          : 'brand'
                  }
                >
                  {task.status === 'completed'
                    ? '已完成'
                    : task.status === 'failed'
                      ? '失败'
                      : task.status === 'cancelled'
                        ? '已取消'
                        : `生成中 · ${shownProgress}%`}
                </Chip>
```

- [x] **Step 5: 实现 mock**

`studio/src/mocks/routes/task.mock.ts` 的 `listTasks` 统计增加：

```ts
  const stats = {
    all: list.length,
    queued: list.filter((t) => t.status === 'queued').length,
    running: list.filter((t) => t.status === 'running').length,
    completed: list.filter((t) => t.status === 'completed').length,
    failed: list.filter((t) => t.status === 'failed').length,
    cancelled: list.filter((t) => t.status === 'cancelled').length,
  };
```

feed 统计增加：

```ts
      const stats = {
        all: all.length,
        running: all.filter(item => item.group === 'running').length,
        completed: all.filter(item => item.group === 'completed').length,
        failed: all.filter(item => item.group === 'failed').length,
        attention: all.filter(item => item.group === 'attention').length,
        cancelled: all.filter(item => item.group === 'cancelled').length,
      };
```

新增路由（放在 `/tasks` 创建路由之后）：

```ts
  {
    method: 'POST',
    pattern: /^\/tasks\/([\w-]+)\/cancel$/,
    handler: (ctx) => {
      const id = ctx.path.split('/')[2];
      const task = db.tasks.find((t) => t.id === id);
      if (!task) throw new HttpError(404, '任务不存在');
      if (task.status === 'completed' || task.status === 'failed') {
        throw new HttpError(409, '任务已结束，不能取消');
      }
      task.status = 'cancelled';
      task.progress = 0;
      task.canCancel = false;
      task.updatedAt = new Date().toISOString();
      return task;
    },
  },
```

- [x] **Step 6: 跑前端测试**

Run:
```bash
cd studio
npx vitest run src/features/task-preview/TaskPreviewModal.test.tsx src/pages/studio/StudioPage.test.tsx src/pages/task-center/TaskCenterPage.test.tsx
```
Expected: PASS。

- [x] **Step 7: 重新生成 mock 覆盖并提交**

Run:
```bash
cd studio
npm run gen:mock-coverage
```
Expected: `docs/MOCK_COVERAGE.md` 端点数从 168 变为 169。

```bash
git add studio/src/entities/task/model/types.ts \
  studio/src/entities/task/model/feed.types.ts \
  studio/src/entities/task/api/task.api.ts \
  studio/src/entities/task/api/task.queries.ts \
  studio/src/features/task-preview/TaskPreviewModal.tsx \
  studio/src/entities/task/ui/TaskCard.tsx \
  studio/src/pages/task-center/TaskCenterPage.tsx \
  studio/src/pages/studio/StudioPage.tsx \
  studio/src/mocks/routes/task.mock.ts \
  studio/src/features/task-preview/TaskPreviewModal.test.tsx \
  studio/src/pages/studio/StudioPage.test.tsx \
  studio/src/pages/task-center/TaskCenterPage.test.tsx \
  docs/MOCK_COVERAGE.md
git commit -m "feat(task-center): 视频任务取消入口与已取消状态"
```

---

### Task 4: 框架取消终态 + 百炼供应商取消

**Files:**
- Modify: `api/src/infra/ai/base.py:28-36`
- Modify: `api/src/generation/spec.py:22-35`
- Modify: `api/src/generation/store.py`（新增可选协议）
- Modify: `api/src/modules/task/pipeline.py`（`VideoTaskStore.mark_cancelled`）
- Modify: `api/src/modules/model_driver/store.py`（`DriverJobStore.mark_cancelled`）
- Modify: `api/src/generation/events.py`
- Modify: `api/src/generation/__init__.py`
- Modify: `api/src/generation/runner.py`
- Modify: `api/src/modules/model_driver/drivers/bailian.py`
- Test: `api/tests/test_bailian_provider.py`
- Test: `api/tests/test_generation_cancel_settle.py`（新建）

**Interfaces:**
- Produces: `GenerationState.CANCELLED`（终态）、`STATUS_CANCELLED`、`EVT_GENERATION_CANCELLED`、`CancelSettleable.mark_cancelled(record_id, reason="") -> bool`。
- Produces: `BailianProvider.supports_cancel = True` 与 `BailianProvider.cancel(external_id)`。
- Consumes: Task 2 的 `CancelCapable` 与取消调用路径。

- [x] **Step 1: 写失败测试**

`api/tests/test_bailian_provider.py` 顶部导入补充：

```python
from core.exceptions import BadRequest, Conflict, NotFound, UpstreamError
```

把状态归一化参数改成：

```python
@pytest.mark.parametrize(
    "status, state",
    [
        ("PENDING", "queued"),
        ("RUNNING", "running"),
        ("FAILED", "failed"),
        ("CANCELED", "cancelled"),
    ],
)
async def test_poll_normalizes_statuses(workspace, status, state):
    p = provider(
        lambda _: httpx.Response(
            200,
            json={
                "output": {"task_status": status, "message": "test-secret https://signed.example"}
            },
        )
    )
    progress = await p.poll("run:task")
    assert progress.state == state
    assert "test-secret" not in (progress.error or "")
```

追加取消用例：

```python
async def test_cancel_posts_to_upstream_cancel_and_accepts_success(workspace):
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.method == "POST"
        assert request.url.path.endswith("/tasks/task-123/cancel")
        assert request.headers["Authorization"] == "Bearer test-secret"
        return httpx.Response(200, json={"request_id": "req-1"})

    await provider(handle).cancel("run:task-123")

    assert len(seen) == 1


async def test_cancel_rejects_non_pending_with_conflict(workspace):
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"code": "InvalidParameter", "message": "task status is not PENDING"},
        )

    with pytest.raises(Conflict, match="无法取消"):
        await provider(handle).cancel("run:task-123")


async def test_cancel_network_error_is_upstream_error(workspace):
    def handle(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(UpstreamError, match="结果未知"):
        await provider(handle).cancel("run:task-123")
```

新建 `api/tests/test_generation_cancel_settle.py`：

```python
"""取消终态：轮询看到上游 CANCELED 时落 cancelled，而不是 failed。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from generation.runner import GenerationRunner, JOB_POLL
from generation.store import CancelSettleable
from infra.ai.base import Capability, GenerationProgress, GenerationState
from infra.queue.memory import MemoryJobQueue
from infra.queue.base import Job


@pytest.fixture(autouse=True)
def _needs_db(client: TestClient) -> None:
    """触发建表；轮询收尾会写 outbox。"""


def test_generation_state_cancelled_is_terminal() -> None:
    assert GenerationState.CANCELLED.terminal is True


def test_poll_cancelled_settles_via_mark_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    import generation.runner as runner_module
    from generation.pipeline import register_pipeline
    from generation.spec import GenerationRecord

    marked: list[tuple[str, str]] = []

    class _Store:
        async def load(self, record_id: str) -> GenerationRecord:
            return GenerationRecord(
                id=record_id,
                kind="test-cancel-settle",
                model="seedance-2.5",
                prompt="p",
                status="running",
                owner_id="u_001",
                external_id="ext-1",
            )

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            return False

        async def mark_succeeded(self, record_id: str, **kwargs: Any) -> bool:
            return False

        async def mark_failed(self, record_id: str, error: str) -> bool:
            return False

        async def mark_cancelled(self, record_id: str, reason: str = "") -> bool:
            marked.append((record_id, reason))
            return True

    class _Provider:
        async def poll(
            self, external_id: str, model: str | None = None
        ) -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.CANCELLED,
                error="上游已取消",
            )

    class _Pipeline:
        kind = "test-cancel-settle"
        capability = Capability.VIDEO
        fail_on_model_gone = True

        def store(self, session: Any) -> _Store:
            return _Store()

        async def build_request(self, record: Any) -> Any:  # pragma: no cover
            return None

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return _Provider()

    register_pipeline(_Pipeline)
    monkeypatch.setattr(runner_module, "get_model_router", _Router)

    async def scenario() -> None:
        await GenerationRunner(MemoryJobQueue()).handle_poll(
            Job(
                name=JOB_POLL,
                payload={"kind": "test-cancel-settle", "record_id": "r1", "polls": 1},
                max_attempts=1,
            )
        )

    asyncio.run(scenario())

    assert isinstance(_Store(), CancelSettleable)
    assert marked and marked[0][0] == "r1"
    assert "取消" in marked[0][1]
```

- [x] **Step 2: 跑测试确认失败**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_bailian_provider.py -q -k "cancel or normalizes_statuses"
NO_PROXY= .venv/Scripts/python -m pytest tests/test_generation_cancel_settle.py -q
```
Expected: FAIL —— `GenerationState` 没有 `CANCELLED`，`cancel` 仍抛 `NotImplementedFeature`。

- [x] **Step 3: 扩展生成状态与事件**

`api/src/infra/ai/base.py`：

```python
class GenerationState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        return self in (
            GenerationState.SUCCEEDED,
            GenerationState.FAILED,
            GenerationState.CANCELLED,
        )
```

`api/src/generation/spec.py`：

```python
STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

TERMINAL_STATUSES = frozenset({STATUS_SUCCEEDED, STATUS_FAILED, STATUS_CANCELLED})
```

```python
STATE_TO_STATUS: Mapping[GenerationState, str] = {
    GenerationState.QUEUED: STATUS_QUEUED,
    GenerationState.RUNNING: STATUS_RUNNING,
    GenerationState.SUCCEEDED: STATUS_SUCCEEDED,
    GenerationState.FAILED: STATUS_FAILED,
    GenerationState.CANCELLED: STATUS_CANCELLED,
}
```

`api/src/generation/events.py`：

```python
EVT_GENERATION_CANCELLED = "generation.cancelled"
```

```python
ALL_GENERATION_EVENTS = (
    EVT_GENERATION_SUBMITTED,
    EVT_GENERATION_PROGRESS,
    EVT_GENERATION_SUCCEEDED,
    EVT_GENERATION_FAILED,
    EVT_GENERATION_CANCELLED,
    EVT_GENERATION_FINALIZE,
    EVT_GENERATION_REDISPATCH,
)
```

`api/src/generation/__init__.py` 的 import 与 `__all__` 同步加入 `EVT_GENERATION_CANCELLED`、`STATUS_CANCELLED`。

- [x] **Step 4: 可选取消收尾协议与视频存储实现**

`api/src/generation/store.py`，在 `GenerationStore` 之后追加：

```python
@runtime_checkable
class CancelSettleable(Protocol):
    """可选能力：把一条记录收口为「已取消」。

    与 `ResettableForResubmit` 同一思路 —— 不塞进 `GenerationStore` 主协议，
    避免脚手架模板和所有历史实现被迫补方法。runner 用 `isinstance` 探测；
    不支持的存储按失败收尾并留日志。
    """

    async def mark_cancelled(self, record_id: str, reason: str = "") -> bool:
        """True = 写进去了；False = 记录不存在或已终态。"""
        ...
```

`api/src/modules/task/pipeline.py` 的 `VideoTaskStore` 增加：

```python
    async def mark_cancelled(self, record_id: str, reason: str = "") -> bool:
        """只允许从 queued/running 进入 cancelled。

        不能用 `update_unless_terminal`：cancelled 本身就是终态，用它等于永远写不进去。
        """
        values: dict[str, object] = {
            "status": TaskStatus.CANCELLED.value,
            "error_message": None,
            "finished_at": datetime.now(tz=UTC),
        }
        return await update_with_predicate(
            self.session,
            VideoTask,
            record_id,
            values,
            VideoTask.status.in_(
                (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value)
            ),
        )
```

`api/src/modules/model_driver/store.py` 的 `DriverJobStore` 同样实现（它已有 `cancelled` 终态，只缺收口方法）：

```python
    async def mark_cancelled(self, record_id: str, reason: str = "") -> bool:
        return await update_with_predicate(
            self.session,
            DriverJob,
            record_id,
            {
                "status": "cancelled",
                "error_message": None,
                "finished_at": datetime.now(tz=UTC),
            },
            DriverJob.status.in_((STATUS_QUEUED, STATUS_RUNNING)),
        )
```

- [x] **Step 5: runner 收尾 cancelled**

`api/src/generation/runner.py` 的导入：

```python
from generation.events import (
    EVT_GENERATION_CANCELLED,
    EVT_GENERATION_FAILED,
    EVT_GENERATION_FINALIZE,
    EVT_GENERATION_PROGRESS,
    EVT_GENERATION_SUBMITTED,
    EVT_GENERATION_SUCCEEDED,
)
```

```python
from generation.store import CancelSettleable, GenerationStore
```

同文件顶部 `typing` 导入改为：

```python
from typing import Any, cast
```

`handle_poll` 的状态分支，在 `FAILED` 之后、`else` 之前插入：

```python
                        elif state == GenerationState.CANCELLED:
                            # 取消不是「成功/失败」的结算点：不补拉结算，避免把
                            # 上游还没结算的取消误记成一笔账。
                            if not await self._settle_cancelled(
                                store=store,
                                session=session,
                                kind=kind,
                                record_id=record_id,
                                owner_id=record.owner_id,
                                message=(result.error or "上游已取消该任务")[:_MAX_ERROR_LEN],
                            ):
                                return
                            await session.commit()
                            return
```

`_settle`（同步供应商）在 `SUCCEEDED` 分支之后、失败收尾之前插入：

```python
        if result.state == GenerationState.CANCELLED:
            message = (result.error or "上游已取消该任务")[:_MAX_ERROR_LEN]
            if not await self._settle_cancelled(
                store=store,
                session=session,
                kind=kind,
                record_id=record_id,
                owner_id=owner_id,
                message=message,
            ):
                return
            await session.commit()
            return
```

在 `_settle_failed` 之后新增：

```python
    async def _settle_cancelled(
        self,
        *,
        store: GenerationStore,
        session: AsyncSession,
        kind: str,
        record_id: str,
        owner_id: str,
        message: str,
    ) -> bool:
        """取消终态与事件同事务。

        存储没有实现可选协议时按失败收尾：宁可让用户看到「生成失败」，
        也不要把一条其实没有取消能力的记录标成 cancelled。
        """
        if not isinstance(store, CancelSettleable):
            logger.warning(
                "存储不支持取消终态，按失败收尾 kind=%s id=%s", kind, record_id
            )
            return await self._settle_failed(
                store=store,
                session=session,
                kind=kind,
                record_id=record_id,
                owner_id=owner_id,
                message=message,
            )
        settler = cast(CancelSettleable, store)
        if not await settler.mark_cancelled(record_id, message):
            logger.info("记录已终态，跳过取消收尾 kind=%s id=%s", kind, record_id)
            return False
        await record_event(
            session,
            EVT_GENERATION_CANCELLED,
            kind=kind,
            record_id=record_id,
            owner_id=owner_id,
            error=message,
        )
        SETTLED.inc(kind=kind, outcome="cancelled")
        return True
```

- [x] **Step 6: 百炼驱动实现取消**

`api/src/modules/model_driver/drivers/bailian.py`：

```python
from core.exceptions import BadRequest, Conflict, UpstreamError
```

```python
_STATUS_MAP: Mapping[str, GenerationState] = {
    "succeeded": GenerationState.SUCCEEDED,
    "failed": GenerationState.FAILED,
    "canceled": GenerationState.CANCELLED,
    "unknown": GenerationState.FAILED,
    "pending": GenerationState.QUEUED,
    "running": GenerationState.RUNNING,
}
```

`BailianProvider` 类声明：

```python
class BailianProvider:
    """异步视频驱动：`submit` 只拿到 task_id，结果靠 `poll` 收。"""

    name = "bailian"
    capabilities = frozenset({Capability.VIDEO})
    models = MODELS
    supports_poll = True
    supports_cancel = True
    # 不声明 `preferred_for`……
```

`poll` 的 `FAILED` 分支之后新增：

```python
        if state is GenerationState.CANCELLED:
            return GenerationProgress(
                external_id,
                GenerationState.CANCELLED,
                error="百炼任务已取消",
            )
```

把 `cancel` 改成：

```python
    async def cancel(self, external_id: str) -> None:
        """取消上游任务。百炼只允许取消 PENDING（尚未开始）的任务。"""
        run_id, _, task_id = external_id.partition(":")
        if not run_id or not re.fullmatch(r"[a-zA-Z0-9_-]+", task_id):
            raise BadRequest("百炼上游任务标识无效")
        async with self._client() as client:
            try:
                response = await client.post(
                    self._url(f"/tasks/{task_id}/cancel"),
                    headers=self._headers(),
                )
            except httpx.HTTPError as exc:
                raise UpstreamError("百炼取消结果未知，请稍后再试") from exc
        if response.status_code == 429:
            raise BadRequest("百炼请求过于频繁，请稍后重试")
        if response.status_code in (400, 404, 409):
            raise Conflict("百炼任务已开始生成或已结束，无法取消")
        if response.status_code >= 500:
            raise UpstreamError("百炼取消结果未知，请稍后再试")
        if response.status_code >= 400:
            raise BadRequest(f"百炼拒绝取消（HTTP {response.status_code}）")
        if not response.content:
            return
        try:
            body = response.json()
        except ValueError as exc:
            raise UpstreamError("百炼取消响应无法解析，结果未知，请稍后再试") from exc
        if isinstance(body, dict) and body.get("code"):
            raise Conflict(f"百炼未取消：{body.get('message') or body.get('code')}")
```

- [x] **Step 7: 跑测试确认通过**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_bailian_provider.py tests/test_generation_cancel_settle.py -q
NO_PROXY= .venv/Scripts/python -m pytest tests/test_generation.py tests/test_generation_state_machine.py -q
```
Expected: PASS。

- [x] **Step 8: 提交**

```bash
git add api/src/infra/ai/base.py api/src/generation/spec.py \
  api/src/generation/store.py api/src/modules/task/pipeline.py \
  api/src/modules/model_driver/store.py \
  api/src/generation/events.py api/src/generation/__init__.py \
  api/src/generation/runner.py \
  api/src/modules/model_driver/drivers/bailian.py \
  api/tests/test_bailian_provider.py api/tests/test_generation_cancel_settle.py
git commit -m "feat(bailian): 支持取消 PENDING 任务并落取消终态"
```

---

### Task 5: 端到端核对与全量门禁

**Files:**
- Test: `api/tests/test_task_api.py`（补充「提交作业被取消后不再调用供应商」）
- Test: `studio/src/modules/task-center/taskCompletion.test.ts`（取消不弹「已完成」提醒）

**Interfaces:**
- Consumes: Task 1–4 的全部产出。
- Produces: 无新接口。

- [x] **Step 1: 写失败测试**

`api/tests/test_task_api.py` 追加：

```python
def test_cancelled_queued_task_is_not_submitted(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """取消后 worker 再取到提交作业也不能调供应商。"""
    from generation.runner import GenerationRunner, JOB_SUBMIT
    from infra.ai.router import ModelRouter
    from infra.queue.base import Job
    from infra.queue.memory import MemoryJobQueue

    owner = _bearer(
        client, "cancel-no-submit", "取消不提交", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="queued", external_id=None, submit_attempts=0
    )

    submitted: list[str] = []

    class _Provider:
        supports_cancel = False

        async def submit(self, request: object) -> str:
            submitted.append("called")
            return "should-not-happen"

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Provider(),
    )

    cancelled = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert cancelled.status_code == 200, cancelled.text

    async def run() -> None:
        await GenerationRunner(MemoryJobQueue()).handle_submit(
            Job(
                name=JOB_SUBMIT,
                payload={"kind": "video", "record_id": task["id"]},
                max_attempts=1,
            )
        )

    asyncio.run(run())
    assert submitted == []
    assert _task_row(task["id"])["status"] == "cancelled"
```

`studio/src/modules/task-center/taskCompletion.test.ts` 追加：

```ts
  it('取消不是「生成完成」提醒', () => {
    const previous = toSnapshotMap([{ key: 'video:1', group: 'running', title: '一条任务' }]);
    const done = completedSince(previous, [
      { key: 'video:1', group: 'cancelled', title: '一条任务' },
    ]);
    expect(done).toEqual([]);
  });
```

- [x] **Step 2: 跑测试确认通过（这是回归用例，若失败按报错修）**

Run:
```bash
cd api
NO_PROXY= .venv/Scripts/python -m pytest tests/test_task_api.py::test_cancelled_queued_task_is_not_submitted -q
cd ../studio
npx vitest run src/modules/task-center/taskCompletion.test.ts
```
Expected: PASS。若提交作业仍调用了供应商，说明 `_TERMINAL` 没包含 `cancelled` 或 `handle_submit` 的终态早退被破坏，按报错回到 Task 1/2 修。

- [x] **Step 3: 后端静态检查与全量测试**

Run:
```bash
cd api
.venv/Scripts/python -m ruff check src tests migrations
.venv/Scripts/python -m mypy --platform win32 src
NO_PROXY= .venv/Scripts/python -m pytest -q --durations=20
```
Expected: ruff / mypy 通过；pytest 全绿（已知 `NO_PROXY` 环境问题在命令前已规避）。

- [x] **Step 4: 前端全量验证**

Run:
```bash
cd studio
npm run verify
```
Expected: typecheck / lint / visual tokens / vitest / build 全部通过。

- [x] **Step 5: 提交**

```bash
git add api/tests/test_task_api.py studio/src/modules/task-center/taskCompletion.test.ts
git commit -m "test(task): 钉住取消后不再提交与完成提醒边界"
```

---

## 验收清单

- [x] 未提交的排队任务：任务中心详情出现「取消任务」，二次确认后状态变「已取消」，花费不产生。
- [x] 提交中的任务：点取消返回 409「提交中」，任务保持排队。
- [x] 百炼已提交且上游 PENDING：点取消调用百炼 `POST /tasks/{task_id}/cancel`，成功后本地「已取消」。
- [x] 百炼上游已开始生成：点取消返回 409，任务保持「生成中」，页面给出原因。
- [x] LibTV / GRSAI / Agnes：排队中仍可本地取消；已提交的运行中任务不声明 `supports_cancel`，取消按钮不出现，直接调接口返回 501，任务保持原状态。
- [x] 百炼取消请求超时：返回 502「结果未知」，任务保持 running；下一跳轮询看到 `CANCELED` 后落「已取消」。
- [x] 取消他人任务：没有 `task:cancel:any` 返回 403；有则可取消，审计 `task.cancel` 记录 outcome。
- [x] 已取消任务不再提交、不再轮询、不再出现在「进行中」；任务中心「已取消」页签能筛到。