"""任务模块接口契约测试。"""

from __future__ import annotations

import asyncio

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from identity_support import with_pages
from library_support import LIB_RW, make_user, upload_image

TEST_PASSWORD = "test-pass-123"

# 参考素材用例必须用「声明了能收参考素材」的模型：纯文生视频模型
# `maxReferences=0`，受理期就会把带素材的请求挡掉，测不到后面的
# 落库 / 不存在 / 越权判据。
_REF_MODEL = "libtv-wan3-replacement"


def _provision(sub: str, name: str, permissions: tuple[str, ...]) -> None:
    """给测试主体造一个真实的「用户 + 专属角色 + 权限」组合。

    接入主体解析器之后，权限以数据库为准，自签令牌只会拿到 401，
    所以这里必须走真实数据；顺带让这些用例真的覆盖「角色 → 权限」展开。
    固定 id（`u_002` 之类）是为了让 `authorId` 断言有意义。
    """
    from core.security import hash_password
    from db.session import get_session_factory
    from modules.identity.models import Role, User
    from modules.identity.service import IdentityService

    async def run() -> None:
        async with get_session_factory()() as session:
            service = IdentityService(session)
            code = f"test-{sub}"
            role = await service.roles.get_by_code(code)
            if role is None:
                role = Role(code=code, name=code, is_builtin=False, sort_order=999)
                session.add(role)
                await session.flush()
            await service.roles.set_permissions(role.id, with_pages(permissions))

            user = await service.users.get(sub)
            if user is None:
                user = User(
                    id=sub,
                    username=sub,
                    password_hash=hash_password(TEST_PASSWORD),
                    display_name=name or sub,
                    is_active=True,
                )
                session.add(user)
                await session.flush()
            else:  # 同名主体被多个用例复用时复位状态
                user.display_name = name or sub
                user.is_active = True
                user.password_hash = hash_password(TEST_PASSWORD)
            await service.users.set_roles(user.id, [role.id])
            await session.commit()

    asyncio.run(run())


def _bearer(
    client: TestClient,
    sub: str,
    name: str = "",
    permissions: tuple[str, ...] | list[str] = ("*",),
) -> dict[str, str]:
    """造账号并登录，返回 Authorization 头。"""
    _provision(sub, name, tuple(permissions))
    resp = client.post(
        "/api/v1/identity/login",
        json={"username": sub, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['accessToken']}"}


def _create(client: TestClient, api: str, **overrides) -> dict:
    payload = {
        "prompt": "测试用画面描述：雪山日出",
        "model": "Seedance 2.5",
        "durationSec": 12,
        "aspectRatio": "9:16",
    } | overrides
    resp = client.post(f"{api}/tasks", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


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


def test_create_and_detail(client: TestClient, api: str) -> None:
    task = _create(client, api, title="自定义标题")
    assert task["status"] == "queued"
    assert task["title"] == "自定义标题"
    assert task["progress"] == 0
    # 建任务时没有封面：以前塞一张第三方占位图（picsum），生成完又没人改它，
    # 任务中心一直显示那张假风景 —— 用户以为「生成结果没出来」。
    assert task["coverUrl"] == "", "空封面由前端渐变兜底，不能塞占位图"

    detail = client.get(f"{api}/tasks/{task['id']}").json()["data"]
    assert detail["id"] == task["id"]


def test_create_persists_template_identity(client: TestClient, api: str) -> None:
    """模板身份来自服务端目录：客户端自报的名称被替换，假 key 整组丢弃。"""
    from db.session import get_session_factory
    from modules.task.models import VideoTask
    from modules.template_pack.models import TemplateSpec

    key = "tpl-usage-real"

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TemplateSpec(
                    spec_key=key,
                    name="真实模板名",
                    owner_id="u_001",
                    status="draft",
                    current_version=2,
                )
            )
            await session.commit()

    async def cleanup(ids: list[str]) -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(delete(VideoTask).where(VideoTask.id.in_(ids)))
            await session.execute(
                delete(TemplateSpec).where(TemplateSpec.spec_key == key)
            )
            await session.commit()

    async def read(task_id: str) -> tuple[str | None, int | None, str | None]:
        async with get_session_factory()() as session:
            row = await session.get(VideoTask, task_id)
            assert row is not None
            return row.template_key, row.template_version, row.template_name

    asyncio.run(seed())
    try:
        task = _create(
            client,
            api,
            templateKey=key,
            templateVersion=2,
            templateName="伪造名",
        )
        assert asyncio.run(read(task["id"])) == (key, 2, "真实模板名")

        fake = _create(
            client,
            api,
            templateKey="tpl-does-not-exist",
            templateVersion=99,
            templateName="幽灵模板",
        )
        assert asyncio.run(read(fake["id"])) == (None, None, None)
    finally:
        asyncio.run(cleanup([task["id"], fake["id"]]))


def test_create_without_title_uses_prompt(client: TestClient, api: str) -> None:
    task = _create(client, api, prompt="没有标题的任务")
    assert task["title"].startswith("没有标题的任务")


def test_same_idempotency_key_replays_the_same_task(client: TestClient, api: str) -> None:
    """双击/超时重试只创建一条；同键换参数必须 409。"""
    from uuid import uuid4

    key = f"task-{uuid4().hex}"
    payload = {
        "prompt": "幂等测试：雪山日出",
        "model": "Seedance 2.5",
        "durationSec": 12,
        "aspectRatio": "9:16",
        "idempotencyKey": key,
    }
    first = client.post(f"{api}/tasks", json=payload)
    second = client.post(f"{api}/tasks", json=payload)
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["data"]["id"] == second.json()["data"]["id"]

    changed = client.post(
        f"{api}/tasks", json={**payload, "prompt": "换了内容的同键请求"}
    )
    assert changed.status_code == 409, changed.text


def test_validation_error_shape(client: TestClient, api: str) -> None:
    resp = client.post(f"{api}/tasks", json={"prompt": ""})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == 40001
    assert body["details"][0]["field"] == "prompt"


def test_not_found(client: TestClient, api: str) -> None:
    resp = client.get(f"{api}/tasks/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["code"] == 40400


def test_filter_and_search(client: TestClient, api: str) -> None:
    running = client.get(f"{api}/tasks", params={"status": "running"}).json()["data"]
    assert all(item["status"] == "running" for item in running["items"])

    found = client.get(f"{api}/tasks", params={"keyword": "冰川"}).json()["data"]
    assert found["total"] >= 1


def test_sort(client: TestClient, api: str) -> None:
    asc = client.get(f"{api}/tasks", params={"sort": "createdAt_asc", "pageSize": 3}).json()["data"]
    dates = [item["createdAt"] for item in asc["items"]]
    assert dates == sorted(dates)


def test_favorite_toggle(client: TestClient, api: str) -> None:
    task = _create(client, api)
    first = client.post(f"{api}/tasks/{task['id']}/favorite").json()["data"]["favorited"]
    second = client.post(f"{api}/tasks/{task['id']}/favorite").json()["data"]["favorited"]
    assert first != second


def test_retry_only_failed(client: TestClient, api: str) -> None:
    task = _create(client, api)
    resp = client.post(f"{api}/tasks/{task['id']}/retry")
    assert resp.status_code == 409
    assert resp.json()["code"] // 100 == 409


def test_batch_delete(client: TestClient, api: str) -> None:
    a = _create(client, api)
    b = _create(client, api)
    body = client.request("DELETE", f"{api}/tasks", json={"ids": [a["id"], b["id"]]}).json()
    assert body["data"]["deleted"] == 2


def test_scope_mine_isolates_authors(client: TestClient, api: str) -> None:
    """回归：`scope=mine` 必须只返回本人的任务。

    曾经的写法是 `query.scope is TaskScope.MINE`，而当时 `CamelModel` 开着
    `use_enum_values=True`，显式传入的枚举会被转成 str，身份判断恒为 False，
    导致作者过滤完全失效（跨用户看到全站任务）。该配置已删，但这条回归用例
    保留：归一逻辑（`TaskScope(query.scope)`）不该被「现在都是枚举了」说服掉。
    """
    bob = _bearer(client, "u_030", "bob")

    created = client.post(
        f"{api}/tasks",
        json={"prompt": "bob 的私有任务", "model": "Seedance 2.5"},
        headers=bob,
    )
    assert created.status_code == 201, created.text

    mine = client.get(f"{api}/tasks", params={"scope": "mine"}, headers=bob).json()["data"]
    assert mine["total"] >= 1
    assert {item["authorId"] for item in mine["items"]} == {"u_030"}
    assert mine["stats"]["all"] == mine["total"]


def test_scope_all_degrades_without_cross_user_permission(client: TestClient, api: str) -> None:
    """`scope=all` 不是「谁都能看全站」：缺 `task:read:all` 时按本人过滤。

    旧实现里 ALL 分支什么都不加，等价于对全部用户开放；同一个用户列表能看到
    别人的任务，点进详情却 403，这种不一致最难排查。
    """
    reader = _bearer(client, "u_010", "reader", permissions=["task:read", "task:create"])
    assert (
        client.post(f"{api}/tasks", json={"prompt": "reader 自己的"}, headers=reader).status_code
        == 201
    )

    mine = client.get(f"{api}/tasks", params={"scope": "mine"}, headers=reader).json()["data"]
    everyone = client.get(f"{api}/tasks", params={"scope": "all"}, headers=reader).json()["data"]

    assert everyone["total"] == mine["total"]
    assert {item["authorId"] for item in everyone["items"]} == {"u_010"}


def test_scope_all_with_permission_sees_others(client: TestClient, api: str) -> None:
    """带 `task:read:all` 的运营角色，才真的能看到别人的任务。"""
    ops = _bearer(client, "u_011", "ops", permissions=["task:read", "task:read:all"])
    everyone = client.get(f"{api}/tasks", params={"scope": "all"}, headers=ops).json()["data"]
    assert "u_001" in {item["authorId"] for item in everyone["items"]}


def test_detail_and_delete_use_the_same_permission(client: TestClient, api: str) -> None:
    """跨用户可见性只有一个开关：列表、详情、删除必须一致。"""
    owner_task = _create(client, api, title="属于 u_001 的任务")
    reader = _bearer(client, "u_012", "reader2", permissions=["task:read", "task:delete"])
    ops = _bearer(client, "u_013", "ops2", permissions=["task:read", "task:read:all"])

    assert client.get(f"{api}/tasks/{owner_task['id']}", headers=reader).status_code == 403
    assert client.get(f"{api}/tasks/{owner_task['id']}", headers=ops).status_code == 200

    # 没有跨用户权限时，删除别人的任务等于「没删掉」，不会真的动手
    body = client.request(
        "DELETE", f"{api}/tasks", json={"ids": [owner_task["id"]]}, headers=reader
    ).json()
    assert body["data"]["deleted"] == 0
    # 必须回报「跳过了哪条」：只回 deleted=0 的话，前端分不清
    # 「本来就不存在」和「没权限」，用户会以为自己少选了（R4-05）
    assert body["data"]["skipped"] == [owner_task["id"]]
    assert client.get(f"{api}/tasks/{owner_task['id']}").status_code == 200


def test_scope_mine_invisible_to_other_user(client: TestClient, api: str) -> None:
    """反向验证：别人的 scope=mine 里不能出现 bob 的任务。"""
    bob = _bearer(client, "u_030", "bob")
    alice = _bearer(client, "u_031", "alice")

    client.post(f"{api}/tasks", json={"prompt": "bob 的另一条"}, headers=bob)
    seen = client.get(f"{api}/tasks", params={"scope": "mine"}, headers=alice).json()["data"]
    assert seen["total"] == 0
    assert all(item["authorId"] == "u_031" for item in seen["items"])


def test_dispatch_failure_marks_task_failed(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """入队失败不能让任务停在 queued：必须显式失败并可重试。"""
    from modules.task import service as task_service

    class _BoomRunner:
        async def dispatch(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("队列不可用")

    monkeypatch.setattr(task_service, "get_runner", lambda queue: _BoomRunner())

    marker = "入队失败回归用例"
    resp = client.post(f"{api}/tasks", json={"prompt": marker})
    assert resp.status_code == 502
    assert resp.json()["code"] == 50200

    monkeypatch.undo()
    found = client.get(f"{api}/tasks", params={"keyword": marker}).json()["data"]
    assert found["total"] == 1
    task = found["items"][0]
    assert task["status"] == "failed"
    assert "调度失败" in task["errorMessage"]


def test_empty_title_falls_back_to_placeholder(client: TestClient, api: str) -> None:
    """PATCH 传空标题是合法意图（清空），不能被静默忽略。"""
    task = _create(client, api, title="先有标题")
    patched = client.patch(f"{api}/tasks/{task['id']}", json={"title": "   "}).json()["data"]
    assert patched["title"] == "未命名任务"


# --------------------------------------------------------------------------- #
# 创建入口的模型目录校验（错误必须在同步接口暴露，而不是等 worker 里失败）
# --------------------------------------------------------------------------- #
def test_create_rejects_unknown_model(client: TestClient, api: str) -> None:
    resp = client.post(f"{api}/tasks", json={"prompt": "未知模型", "model": "不存在的模型"})
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == 40000
    assert "可用模型" in body["message"]
    assert body["details"]["availableModels"]


def test_create_rejects_duration_out_of_range(client: TestClient, api: str) -> None:
    """目录里 seedance 的上限是 12s，30s 必须当场被挡住。"""
    resp = client.post(
        f"{api}/tasks",
        json={"prompt": "超时长", "model": "seedance-2.5", "durationSec": 30},
    )
    assert resp.status_code == 400
    assert resp.json()["details"]["field"] == "durationSec"


def test_create_rejects_wrong_capability(client: TestClient, api: str) -> None:
    """图片模型不能拿来建视频任务。"""
    resp = client.post(f"{api}/tasks", json={"prompt": "用错模型", "model": "seedream-3"})
    assert resp.status_code == 400
    assert "能力" in resp.json()["message"]


def test_create_defaults_come_from_catalog(client: TestClient, api: str) -> None:
    """不传模型/时长时取目录默认值，而不是代码里写死的 15s（超上限）。

    默认值必须是**公开且真实**的模型：占位模型（echo 的 `seedance-2.5`）
    实现是假的；替换模型虽已公开，却要收参考素材、还要跑长耗时的上传准备，
    也不该被默认选中。两者当默认都会让用户「不传 model」拿到跑不通的结果。
    """
    task = _create(client, api, prompt="默认值任务", model=None, durationSec=None)
    assert task["modelId"] == "agnes-video-2.5-flash"
    assert task["durationSec"] == 5

    # 默认值必须落在用户能选到的公开模型上
    catalog = client.get(f"{api}/models", params={"capability": "video"}).json()["data"]
    public_ids = {item["id"] for item in catalog["items"]}
    assert task["modelId"] in public_ids
    defaults = [item["id"] for item in catalog["items"] if item["isDefault"]]
    assert defaults == [task["modelId"]]


def test_create_normalizes_model_id_and_label(client: TestClient, api: str) -> None:
    """入参接受 id 或 label，出参与库里都归一成「id + 可读名」成对出现。"""
    by_id = _create(client, api, prompt="按 id 提交", model="kling-2.1")
    assert by_id["modelId"] == "kling-2.1"
    assert by_id["model"] == "可灵 2.1"

    by_label = _create(client, api, prompt="按名称提交", model="可灵 2.1")
    assert by_label["modelId"] == "kling-2.1"


def test_create_echoes_reference_images(client: TestClient, api: str) -> None:
    """契约里声明的字段必须真的落库并回显，不能「收了就丢」。

    参考图存的是**资产库 v2 的 id**（前端先上传拿 id 再下发），受理时就要过一遍
    可见性，所以这里必须造真资产：随手编两个 id 会被 400 挡在门口（下一条用例）。

    `stylePreset` 不在这条用例里：它现在要求**模型声明该参数**才收（见
    `test_style_preset_must_be_declared_by_the_model`），而目录里暂时没有模型声明
    风格预设 —— 这正是「字段在、能力没有」的诚实状态，不再假装收了就生效。
    """
    first = upload_image(client, api, {}, name="front.png", color="seagreen")
    second = upload_image(client, api, {}, name="back.png", color="navy")
    task = _create(
        client,
        api,
        prompt="带参考图",
        model=_REF_MODEL,
        referenceLibraryIds=[first["id"], second["id"]],
    )
    assert task["referenceLibraryIds"] == [first["id"], second["id"]]

    detail = client.get(f"{api}/tasks/{task['id']}").json()["data"]
    assert detail["referenceLibraryIds"] == [first["id"], second["id"]]


def test_create_rejects_reference_image_that_does_not_exist(
    client: TestClient, api: str
) -> None:
    """不存在的 id 当场 400，而不是「落库成功、详情页裂图」。"""
    response = client.post(
        f"{api}/tasks",
        json={
            "prompt": "参考图不存在",
            "model": _REF_MODEL,
            "referenceLibraryIds": ["0" * 32],
        },
    )
    assert response.status_code == 400, response.text
    assert "不存在或已被删除" in response.json()["message"]


def test_create_rejects_someone_elses_private_reference_image(
    client: TestClient, api: str
) -> None:
    """id 不是所有权凭证：拿别人的私有图当参考图必须 403。

    这条链路以前直接落库，等于「猜中一个 id 就能让任务详情页把别人的图显示出来」，
    共享审批整条被绕过。
    """
    admin = admin_headers(client)
    _, other_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, other_h, name="private.png", color="orangered")

    response = client.post(
        f"{api}/tasks",
        json={
            "prompt": "用别人的图",
            "model": _REF_MODEL,
            "referenceLibraryIds": [asset["id"]],
        },
    )
    assert response.status_code == 403, response.text
    assert "无权限" in response.json()["message"]


def test_create_rejects_references_for_text_only_model(
    client: TestClient, api: str
) -> None:
    """`maxReferences=0` 的模型收了参考素材要当场 400，不能收下再静默丢掉。"""
    asset = upload_image(client, api, {}, name="unused.png")

    response = client.post(
        f"{api}/tasks",
        json={
            "prompt": "纯文生视频别带图",
            "model": "Seedance 2.5",
            "referenceLibraryIds": [asset["id"]],
        },
    )
    assert response.status_code == 400, response.text
    assert "不支持参考素材" in response.json()["message"]


# --------------------------------------------------------------------------- #
# 重试 × 提交状态机（R3-01 回归）
# --------------------------------------------------------------------------- #
def test_retry_after_real_failure_resubmits(client: TestClient, api: str) -> None:
    """提交成功之后的自然失败（轮询超时 / 供应商报错）→ 重试必须真的重新提交。

    `retry_task` 清了 `external_id`，若不同时复位 `submit_attempts`，
    记录会命中 `submit_unknown`（attempts>0 且无 external_id），
    被防重复计费的防线误杀成「提交结果未知」，重试按钮变成摆设。
    """
    import asyncio

    from db.session import get_session_factory
    from generation.runner import JOB_SUBMIT, GenerationRunner
    from infra.queue.base import Job
    from infra.queue.memory import MemoryJobQueue
    from modules.task.enums import TaskStatus
    from modules.task.models import VideoTask

    async def scenario() -> tuple[VideoTask, list[dict]]:
        factory = get_session_factory()
        async with factory() as session:
            task = VideoTask(
                title="提交成功后失败的",
                prompt="雨夜霓虹",
                status=TaskStatus.FAILED.value,
                model="Seedance 2.5",
                model_id="seedance-2.5",
                external_id="echo-video-abcd-1700000000",
                submit_attempts=1,  # 提交成功后残留的意图标记
                error_message="生成超时，请重试",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            task_id = task.id

        # 用户点「重试」。这条任务带供应商任务号（可能已计费），必须先确认
        resp = client.post(f"{api}/tasks/{task_id}/retry?confirmCharged=true")
        assert resp.status_code == 200
        assert resp.json()["data"]["status"] == "queued"

        # worker 消费这条 submit job（echo 供应商会立即受理）
        queue = MemoryJobQueue()
        await GenerationRunner(queue).handle_submit(
            Job(name=JOB_SUBMIT, payload={"kind": "video", "record_id": task_id})
        )

        async with factory() as session:
            after = await session.get(VideoTask, task_id)
            assert after is not None
            return after, queue.snapshot()

    after, jobs = asyncio.run(scenario())

    assert after.status == TaskStatus.RUNNING.value, after.error_message
    assert after.external_id
    assert after.error_message is None
    assert any(job["key"] == f"poll:video:{after.id}" for job in jobs)



def test_retry_restarts_the_wall_clock_budget(client: TestClient, api: str) -> None:
    """重试要能拿到**完整**的墙钟预算，不能沿用建单时间。

    现场（LibTV 免费队列）：任务跑满 1800 秒被判「生成超时，请重试」，
    用户点重试，第一跳轮询又立刻是同一句 —— 因为 `VideoTaskStore` 构造
    `GenerationRecord` 时没传 `timeout_started_at`，框架回落到 `created_at`，
    而它永远不会变。`mark_submitted` 明明把 `started_at` 写成了本轮时间，
    却没被任何人读到，重试按钮等于摆设。
    """
    import asyncio
    from datetime import UTC, datetime, timedelta

    from db.session import get_session_factory
    from generation.runner import JOB_SUBMIT, GenerationRunner
    from infra.queue.base import Job
    from infra.queue.memory import MemoryJobQueue
    from modules.task.enums import TaskStatus
    from modules.task.models import VideoTask
    from modules.task.pipeline import VideoTaskStore

    async def scenario() -> tuple[str, bool, object]:
        factory = get_session_factory()
        async with factory() as session:
            task = VideoTask(
                title="跑满预算被判超时",
                prompt="机场跑道",
                status=TaskStatus.FAILED.value,
                model="Seedance 2.5",
                model_id="seedance-2.5",
                error_message="生成超时，请重试",
                author_id="u_001",
                author_name="老大",
                # 三小时前建的单：回落到 created_at 就必然「已超时」
                created_at=datetime.now(tz=UTC) - timedelta(hours=3),
            )
            session.add(task)
            await session.commit()
            task_id = task.id

        assert client.post(f"{api}/tasks/{task_id}/retry").status_code == 200

        queue = MemoryJobQueue()
        await GenerationRunner(queue).handle_submit(
            Job(name=JOB_SUBMIT, payload={"kind": "video", "record_id": task_id})
        )

        async with factory() as session:
            record = await VideoTaskStore(session).load(task_id)
        assert record is not None
        return (
            task_id,
            GenerationRunner._timed_out(record, datetime.now(tz=UTC)),
            record.timeout_started_at,
        )

    _, timed_out, started_at = asyncio.run(scenario())

    assert started_at is not None, "重试后必须带本轮起点，否则框架只能回落到 created_at"
    assert timed_out is False, "重试后仍是「已超时」，第一跳轮询就会再判一次失败"


def test_retry_abandons_the_ledger_receipt(client: TestClient, api: str, monkeypatch) -> None:
    """人工重提必须通知台账作废旧凭证，否则百炼会把上一轮任务号捡回来。

    业务表清 `external_id` 是必要不充分：台账键就是任务 id，不清台账的话
    下一跳 submit 的只读恢复会返回旧号，用户点了重提却一次新 POST 都没发。
    """
    import asyncio

    import modules.task.service as task_service
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    seen: list[str] = []

    async def fake_abandon(record_id: str) -> int:
        seen.append(record_id)
        return 1

    monkeypatch.setattr(task_service, "abandon_submission", fake_abandon)

    async def make() -> str:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="待重提",
                prompt="雨夜霓虹",
                status="failed",
                model="Seedance 2.5",
                model_id="seedance-2.5",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    task_id = asyncio.run(make())
    resp = client.post(f"{api}/tasks/{task_id}/retry")
    assert resp.status_code == 200, resp.text
    assert seen == [task_id], "台账没有被通知作废 —— 百炼重提会拿回旧任务号"

    # 自己造的行自己清（feed 用例按「一页取全」断言，共享库里多一条就可能越界）
    async def cleanup() -> None:
        from sqlalchemy import delete

        from modules.task.models import VideoTask

        async with get_session_factory()() as session:
            await session.execute(delete(VideoTask).where(VideoTask.id == task_id))
            await session.commit()

    asyncio.run(cleanup())


def test_retry_with_supplier_task_id_requires_confirmation(client: TestClient, api: str) -> None:
    """带任务号的失败默认不许重试：那是「可能已经扣过费」的唯一凭证。

    没有这道闸门时，重试会直接清号再提交一次 —— 供应商扣第二次费，而我们连
    上一次的任务号都查不到（审计里有、但记录上已经没了）。
    """
    import asyncio
    from datetime import timedelta

    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async def make() -> str:
        factory = get_session_factory()
        async with factory() as session:
            task = VideoTask(
                title="已提交后失败",
                prompt="雨夜霓虹",
                status="failed",
                model="Seedance 2.5",
                model_id="seedance-2.5",
                external_id="echo-video-keepme-1700000000",
                submit_attempts=1,
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    task_id = asyncio.run(make())

    denied = client.post(f"{api}/tasks/{task_id}/retry")
    assert denied.status_code == 409, denied.text
    assert "confirmCharged" in denied.text
    assert denied.json()["details"]["confirmChargedRequired"] is True

    async def after_denied() -> VideoTask:
        factory = get_session_factory()
        async with factory() as session:
            row = await session.get(VideoTask, task_id)
            assert row is not None
            return row

    untouched = asyncio.run(after_denied())
    assert untouched.external_id == "echo-video-keepme-1700000000"
    assert untouched.status == "failed"

    confirmed = client.post(f"{api}/tasks/{task_id}/retry?confirmCharged=true")
    assert confirmed.status_code == 200

    async def after_confirm() -> VideoTask:
        factory = get_session_factory()
        async with factory() as session:
            row = await session.get(VideoTask, task_id)
            assert row is not None
            return row

    moved = asyncio.run(after_confirm())
    assert moved.previous_external_id == "echo-video-keepme-1700000000"
    assert "echo-video-keepme-1700000000" in (moved.external_id_history or "")
    # 新一轮从现在起算，否则重试一条刚超时的任务会立刻再超时。
    # 起点由**数据库时钟**写（sqlite 只到秒），建单时刻是应用时钟写的（微秒），
    # 所以同一秒内起点可能比建单时刻早不到 1 秒 —— 判据给 1 秒容差。
    assert moved.started_at is not None
    assert moved.started_at >= moved.created_at - timedelta(seconds=1)


# --------------------------------------------------------------------------- #
# canReadAll 透传 + stats 口径（R3-03）
# --------------------------------------------------------------------------- #
def test_list_reports_can_read_all_flag(client: TestClient, api: str) -> None:
    """前端要靠 canReadAll 决定是否展示「全部」范围，后端必须如实透传。

    降级是静默的（不 403），如果连「我被降级了」都不告诉前端，
    「全部任务」下拉就是在说谎。
    """
    admin_list = client.get(f"{api}/tasks").json()["data"]
    assert admin_list["canReadAll"] is True

    reader = _bearer(client, "u_020", "reader3", permissions=["task:read", "task:create"])
    client.post(f"{api}/tasks", json={"prompt": "reader3 自己的"}, headers=reader)
    reader_list = client.get(f"{api}/tasks", headers=reader).json()["data"]
    assert reader_list["canReadAll"] is False


def test_stats_scope_follows_request_and_degrades(client: TestClient, api: str) -> None:
    """`/tasks/stats` 接受 scope，与列表共用同一套降级规则。"""
    # 管理员：默认 mine 只算自己的，scope=all 才是全站
    mine_stats = client.get(f"{api}/tasks/stats").json()["data"]
    all_stats = client.get(f"{api}/tasks/stats", params={"scope": "all"}).json()["data"]
    assert all_stats["all"] >= mine_stats["all"]

    # 无 read:all 的账号：scope=all 静默降级为本人，不报错也不多算
    reader = _bearer(client, "u_021", "reader4", permissions=["task:read", "task:create"])
    client.post(f"{api}/tasks", json={"prompt": "reader4 的任务"}, headers=reader)

    degraded = client.get(
        f"{api}/tasks/stats", params={"scope": "all"}, headers=reader
    ).json()["data"]
    own = client.get(f"{api}/tasks/stats", params={"scope": "mine"}, headers=reader).json()["data"]

    assert degraded["all"] == own["all"]
    assert degraded["all"] >= 1
    assert all_stats["all"] > degraded["all"], "全站总数必须大于单个用户的可见数"


def test_retry_others_task_needs_its_own_permission(
    client: TestClient, api: str
) -> None:
    """`task:read:all` 只解决「看得见」，替别人重试是再花一次钱（R4-06）。

    这条边界靠一个独立权限点表达，而不是让「能看全部」顺带解锁计费动作。
    """
    from db.session import get_session_factory
    from modules.task.enums import TaskStatus
    from modules.task.models import VideoTask

    async def _make_failed_task() -> str:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="别人的失败任务",
                prompt="沙漠公路",
                status=TaskStatus.FAILED.value,
                model="Seedance 2.5",
                model_id="seedance-2.5",
                error_message="生成超时，请重试",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    task_id = asyncio.run(_make_failed_task())

    reader = _bearer(
        client,
        "u_040",
        "ops_reader",
        permissions=["task:read", "task:read:all", "task:update"],
    )
    denied = client.post(f"{api}/tasks/{task_id}/retry", headers=reader)
    assert denied.status_code == 403
    assert "重试他人" in denied.json()["message"]

    allowed = _bearer(
        client,
        "u_041",
        "ops_retry",
        permissions=["task:read", "task:read:all", "task:update", "task:retry:any"],
    )
    assert client.post(f"{api}/tasks/{task_id}/retry", headers=allowed).status_code == 200

    # 关键：**只有** retry:any、没有 read:all 的人也必须能重试（R5-05）。
    # 「能重试但看不见列表」是合理组合（客服按链接代跑），
    # 如果先过可见性检查，这个权限点就是「勾了没反应」。
    task_id_2 = asyncio.run(_make_failed_task())
    responder = _bearer(
        client,
        "u_042",
        "ops_responder",
        permissions=["task:read", "task:update", "task:retry:any"],
    )
    assert client.post(f"{api}/tasks/{task_id_2}/retry", headers=responder).status_code == 200


def test_retry_returns_only_the_action_result(client: TestClient, api: str) -> None:
    """`retry` 只返回动作结果，不返回整份任务（R6-05）。

    `task:retry:any` 与 `task:read:all` 是两个开关：客服只需要「帮别人重跑」，
    不该顺带获得「按 id 读任意失败任务的 prompt 与作者」这条读通道。
    """
    from db.session import get_session_factory
    from modules.task.enums import TaskStatus
    from modules.task.models import VideoTask

    async def _make_failed_task() -> str:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="机密项目A",
                prompt="客户的保密画面描述",
                status=TaskStatus.FAILED.value,
                model="Seedance 2.5",
                model_id="seedance-2.5",
                error_message="生成超时，请重试",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    task_id = asyncio.run(_make_failed_task())
    responder = _bearer(
        client,
        "u_043",
        "ops_link",
        permissions=["task:read", "task:update", "task:retry:any"],
    )

    resp = client.post(f"{api}/tasks/{task_id}/retry", headers=responder)
    assert resp.status_code == 200, resp.text

    data = resp.json()["data"]
    assert set(data) == {"id", "status", "updatedAt"}
    assert data["id"] == task_id
    assert data["status"] == "queued"
    # 「看不见」和「拿不到」必须是同一件事
    assert client.get(f"{api}/tasks/{task_id}", headers=responder).status_code == 403


# --------------------------------------------------------------------------- #
# 收藏按账号：同一行数据，两个人各有一份收藏状态
# --------------------------------------------------------------------------- #
def test_favorites_are_per_account_not_on_the_task_row(
    client: TestClient, api: str
) -> None:
    """A 收藏后 B 不该看到已收藏，B 取消收藏更不该把 A 的收藏清掉。

    旧实现是 `video_tasks.favorited` 一个布尔，出参文案却写「当前账号是否已收藏」：
    有 `task:read:all` 的人互相看得见对方的任务，于是 B 点一次「取消收藏」
    （`PATCH {"favorited": false}`）就把 A 的收藏一起清掉。
    """
    owner = _bearer(
        client,
        "fav-owner",
        "收藏的人",
        ["task:read", "task:create", "task:update"],
    )
    colleague = _bearer(
        client,
        "fav-colleague",
        "同事",
        ["task:read", "task:read:all", "task:update"],
    )

    resp = client.post(
        f"{api}/tasks",
        headers=owner,
        json={
            "prompt": "收藏归属用例",
            "model": "Seedance 2.5",
            "durationSec": 5,
            "aspectRatio": "9:16",
        },
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["data"]["id"]

    def favorited(headers: dict[str, str]) -> bool:
        body = client.get(f"{api}/tasks/{task_id}", headers=headers).json()["data"]
        return bool(body["favorited"])

    assert favorited(owner) is False
    assert client.post(f"{api}/tasks/{task_id}/favorite", headers=owner).status_code == 200
    assert favorited(owner) is True

    # 同事看得到这条（read:all），但「自己的收藏」是空的
    assert favorited(colleague) is False

    # 同事显式置位 false：只清自己的（本来就没有），不能动别人的
    client.patch(f"{api}/tasks/{task_id}", headers=colleague, json={"favorited": False})
    assert favorited(owner) is True, "同事的取消收藏把别人的收藏清掉了"

    # 两人各自收藏，互不覆盖
    client.post(f"{api}/tasks/{task_id}/favorite", headers=colleague)
    assert favorited(colleague) is True
    assert favorited(owner) is True
    client.post(f"{api}/tasks/{task_id}/favorite", headers=owner)  # owner 取消
    assert favorited(owner) is False
    assert favorited(colleague) is True


def test_deleting_a_task_clears_its_favorite_rows(client: TestClient, api: str) -> None:
    """删任务要顺手清收藏行：没有外键级联，留着就是一堆指向空任务的孤儿。"""
    from db.session import get_session_factory
    from modules.task.models import TaskFavorite

    owner = _bearer(
        client,
        "fav-purge",
        "删除的人",
        ["task:read", "task:create", "task:update", "task:delete"],
    )
    resp = client.post(
        f"{api}/tasks",
        headers=owner,
        json={"prompt": "删了就清收藏", "model": "Seedance 2.5", "durationSec": 5},
    )
    task_id = resp.json()["data"]["id"]
    client.post(f"{api}/tasks/{task_id}/favorite", headers=owner)

    async def rows() -> int:
        from sqlalchemy import func, select

        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count()).select_from(TaskFavorite).where(
                        TaskFavorite.task_id == task_id
                    )
                )
                or 0
            )

    assert asyncio.run(rows()) == 1
    removed = client.request(
        "DELETE", f"{api}/tasks", headers=owner, json={"ids": [task_id]}
    )
    assert removed.status_code == 200
    assert asyncio.run(rows()) == 0


def test_style_preset_must_be_declared_by_the_model(client: TestClient, api: str) -> None:
    """风格预设不能是「第三条路」：模型没声明就明确拒绝。

    以前 `stylePreset` 契约里有、库里落、`params` 里原样发给供应商 ——
    既不问模型支不支持，也不校验取值。模型没声明这个参数时，等于把一个自己编的
    键塞进请求体：上游要么忽略（用户以为生效了）、要么 400（在异步阶段才炸）。
    """
    resp = client.post(
        f"{api}/tasks",
        json={
            "prompt": "带风格的请求",
            "model": "Seedance 2.5",
            "durationSec": 5,
            "aspectRatio": "9:16",
            "stylePreset": "film",
        },
    )

    assert resp.status_code == 400, resp.text
    assert "风格" in resp.json()["message"]


def test_libtv_progress_only_queries_visible_task_ids(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """持 `task:read` 只能查自己的上游任务号。

    上游账号全团队共用，以前把客户端给的 task_id 直接转发，任何人拿别人的
    id 就能读到排队位次与失败原因。这里钉住「先与 video_tasks 取交集」。
    """
    from uuid import uuid4

    import modules.model_driver.libtv.routes as routes
    from db.session import get_session_factory
    from modules.task.enums import TaskStatus
    from modules.task.models import VideoTask

    headers = _bearer(client, "libtv-viewer", "只读", ("task:read",))
    own = f"up-own-{uuid4().hex}"
    other = f"up-other-{uuid4().hex}"

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add_all(
                [
                    VideoTask(
                        title="自己的任务",
                        prompt="p",
                        status=TaskStatus.RUNNING.value,
                        model="x",
                        external_id=own,
                        author_id="libtv-viewer",
                    ),
                    VideoTask(
                        title="别人的任务",
                        prompt="p",
                        status=TaskStatus.RUNNING.value,
                        model="x",
                        external_id=other,
                        author_id="someone-else",
                    ),
                ]
            )
            await session.commit()

    sent: list[str] = []

    async def fake_progress(task_ids: list[str], account: str = "") -> list[object]:
        sent.extend(task_ids)
        return []

    asyncio.run(seed())
    monkeypatch.setattr(routes.libtv_api, "progress", fake_progress)
    resp = client.post(
        f"{api}/model-driver/libtv/progress",
        json={"taskIds": [own, other, "not-a-task"], "account": ""},
        headers=headers,
    )

    assert resp.status_code == 200, resp.text
    assert sent == [own]


def test_load_tolerates_reference_slots_when_model_has_no_references(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """参考素材存在、但模型声明 max_references=0 时，load 不能引用未定义的 found。"""
    from db.session import get_session_factory
    from modules.task.models import VideoTask
    from modules.task.pipeline import VideoTaskStore

    class _Spec:
        max_references = 0

    class _Router:
        def spec_for(self, model: str) -> _Spec:
            return _Spec()

    async def scenario() -> tuple[object, tuple[str, ...]]:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="参考槽位为空",
                prompt="机场跑道",
                status="queued",
                model="seedance-2.5",
                model_id="seedance-2.5",
                author_id="u_001",
                author_name="老大",
                reference_library_ids=["asset-ref-1"],
            )
            session.add(task)
            await session.commit()
            task_id = task.id

        monkeypatch.setattr(
            "modules.task.pipeline.get_model_router", lambda: _Router()
        )
        async with get_session_factory()() as session:
            record = await VideoTaskStore(session).load(task_id)
        assert record is not None
        return record, record.reference_urls

    record, reference_urls = asyncio.run(scenario())
    assert reference_urls == ()  # type: ignore[attr-defined]


def test_retry_submit_unknown_requires_confirmation_and_keeps_evidence(
    client: TestClient, api: str
) -> None:
    """提交意图已落库但结果未知，同样是「可能已计费」，不能免确认重提。"""
    import json

    from sqlalchemy import select

    from db.audit import AuditEvent
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async def make() -> str:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="提交结果未知",
                prompt="雨夜霓虹",
                status="failed",
                model="Seedance 2.5",
                model_id="seedance-2.5",
                external_id=None,
                submit_attempts=1,
                error_message="提交结果未知：可能已产生费用，请核对",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    task_id = asyncio.run(make())

    denied = client.post(f"{api}/tasks/{task_id}/retry")
    assert denied.status_code == 409, denied.text
    assert denied.json()["details"]["confirmChargedRequired"] is True
    assert denied.json()["details"]["submitAttempts"] == 1

    async def row() -> VideoTask:
        async with get_session_factory()() as session:
            item = await session.get(VideoTask, task_id)
            assert item is not None
            return item

    untouched = asyncio.run(row())
    assert untouched.submit_attempts == 1
    assert "提交结果未知" in (untouched.error_message or "")
    assert untouched.status == "failed"

    confirmed = client.post(f"{api}/tasks/{task_id}/retry?confirmCharged=true")
    assert confirmed.status_code == 200, confirmed.text

    async def audit_detail() -> dict:
        async with get_session_factory()() as session:
            event = await session.scalar(
                select(AuditEvent).where(
                    AuditEvent.action == "task.retry",
                    AuditEvent.target_id == task_id,
                )
            )
            assert event is not None
            return json.loads(event.detail)

    detail = asyncio.run(audit_detail())
    assert detail["previousSubmitAttempts"] == 1
    assert "提交结果未知" in detail["previousError"]


def test_delete_running_task_cancels_upstream_and_audits(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """删除在途任务前要留任务号、尽力取消并作废台账，不能行与凭证一起消失。"""
    import json

    from db.audit import AuditEvent
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    owner = _bearer(
        client,
        "del-running",
        "删除在途",
        ["task:read", "task:create", "task:update", "task:delete"],
    )
    resp = client.post(
        f"{api}/tasks",
        headers=owner,
        json={"prompt": "删在途任务", "model": "Seedance 2.5", "durationSec": 5},
    )
    task_id = resp.json()["data"]["id"]

    async def mark_running() -> None:
        async with get_session_factory()() as session:
            task = await session.get(VideoTask, task_id)
            assert task is not None
            task.status = "running"
            task.external_id = "ext-running-1"
            task.submit_attempts = 1
            await session.commit()

    asyncio.run(mark_running())

    cancelled: list[str] = []
    abandoned: list[str] = []

    class _Provider:
        async def cancel(self, external_id: str) -> None:
            cancelled.append(external_id)

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return _Provider()

    import modules.task.service as task_service
    from infra.ai.router import ModelRouter

    async def fake_abandon(task_id: str) -> None:
        abandoned.append(task_id)

    monkeypatch.setattr(
        ModelRouter, "provider_for", lambda self, model, *, allow_fallback=True: _Provider()
    )
    monkeypatch.setattr(task_service, "abandon_submission", fake_abandon)

    removed = client.request(
        "DELETE", f"{api}/tasks", headers=owner, json={"ids": [task_id]}
    )
    assert removed.status_code == 200, removed.text
    assert cancelled == ["ext-running-1"]
    assert abandoned == [task_id]

    async def gone_and_audited() -> tuple[bool, dict]:
        from sqlalchemy import select

        async with get_session_factory()() as session:
            task = await session.get(VideoTask, task_id)
            event = await session.scalar(
                select(AuditEvent).where(
                    AuditEvent.action == "task.delete",
                    AuditEvent.target_id == task_id,
                )
            )
            assert event is not None
            return task is None, json.loads(event.detail)

    gone, detail = asyncio.run(gone_and_audited())
    assert gone is True
    assert detail["externalId"] == "ext-running-1"
    assert detail["submitAttempts"] == 1


def test_retry_abandons_ledger_before_commit(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """台账作废失败不能留下「已 queued 但没有 job」的半死任务。"""
    import modules.task.service as task_service
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async def make() -> str:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="台账坏掉",
                prompt="雨夜霓虹",
                status="failed",
                model="Seedance 2.5",
                model_id="seedance-2.5",
                external_id="ext-ledger",
                submit_attempts=1,
                error_message="上一轮失败",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    task_id = asyncio.run(make())

    async def boom(task_id: str) -> None:
        raise RuntimeError("ledger down")

    monkeypatch.setattr(task_service, "abandon_submission", boom)

    resp = client.post(f"{api}/tasks/{task_id}/retry?confirmCharged=true")
    assert resp.status_code == 502, resp.text

    async def after() -> VideoTask:
        async with get_session_factory()() as session:
            item = await session.get(VideoTask, task_id)
            assert item is not None
            return item

    row = asyncio.run(after())
    assert row.status == "failed"
    assert row.external_id == "ext-ledger"
    assert row.error_message == "上一轮失败"


def test_retry_clears_the_previous_submit_mode(
    client: TestClient, api: str
) -> None:
    """上一轮的 sync/async 快照不能带进新一轮：否则恢复器会按旧形态分类。"""
    from db.session import get_session_factory
    from modules.task.enums import TaskStatus
    from modules.task.models import VideoTask

    async def seed() -> str:
        async with get_session_factory()() as session:
            task = VideoTask(
                title="旧快照",
                prompt="雨夜",
                status=TaskStatus.FAILED.value,
                model="Seedance 2.5",
                model_id="seedance-2.5",
                external_id="echo-video-old",
                submit_attempts=1,
                submit_mode="sync",
                author_id="u_001",
                author_name="老大",
            )
            session.add(task)
            await session.commit()
            return task.id

    async def read_mode(task_id: str) -> str | None:
        async with get_session_factory()() as session:
            row = await session.get(VideoTask, task_id)
            assert row is not None
            return row.submit_mode

    async def cleanup(task_id: str) -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(delete(VideoTask).where(VideoTask.id == task_id))
            await session.commit()

    task_id = asyncio.run(seed())
    try:
        resp = client.post(f"{api}/tasks/{task_id}/retry?confirmCharged=true")
        assert resp.status_code == 200, resp.text
        assert asyncio.run(read_mode(task_id)) is None
    finally:
        asyncio.run(cleanup(task_id))


def test_provider_resolution_failure_with_references_fails_closed(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """拿不到供应商声明时不能跳过参考素材校验：宁可 502，也不放行到上游。"""
    from infra.ai.router import ModelRouter

    asset = upload_image(client, api, {}, name="ref.png", color="gold")

    calls: list[tuple[object, object]] = []

    def explode(self: object, model: str, *, allow_fallback: bool = True) -> None:
        # **必须带 `self`**：打在类上的替身，经实例访问时会被绑定
        #（`router.provider_for(model)` 实际传的是 `explode(router, model, …)`）。
        # 少写一个 `self` 会抛 arity 不匹配的 `TypeError`，而服务层 `except Exception`
        # 够宽 → 用例仍绿，但它验证的已经不是「供应商解析失败」这件事。
        calls.append((self, model))
        raise RuntimeError("assembly half-initialized")

    # 打在**类**上，不是 `get_model_router()` 那个共享实例上。
    #
    # `monkeypatch` 还原实例属性时是把**旧值写回实例**（`setattr`），而 `provider_for`
    # 原本在类上 —— 于是还原之后实例 `__dict__` 里多出一条同名属性，**盖住**后面
    # 用例打在类上的桩：那些用例的桩静默失效，走真实 provider → 501。
    # 症状是「单跑绿、整文件跑红」，而失败信息指向完全无关的用例。
    monkeypatch.setattr(ModelRouter, "provider_for", explode)
    resp = client.post(
        f"{api}/tasks",
        json={
            "prompt": "带参考图但供应商解析失败",
            "model": _REF_MODEL,
            "referenceLibraryIds": [asset["id"]],
        },
    )
    assert resp.status_code == 502, resp.text
    assert "无法校验参考素材" in resp.json()["message"]
    # 桩**确实被调到了**、且参数绑对了：只看 502 分不清「解析失败」与
    # 「替身签名写错（arity 的 TypeError）」—— 服务层的 `except Exception`
    # 两者都接，用例会因错误的原因变绿。
    assert calls, "替身没被调用：桩没生效或签名绑错了"
    assert isinstance(calls[0][1], str), f"第一个位置参数不是 model：{calls[0]!r}"


def test_blank_prompt_is_rejected_and_blank_title_falls_back(
    client: TestClient, api: str
) -> None:
    """空白字符不能变成「空提示词」提交，也不能让标题兜底失效。"""
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    blank = client.post(f"{api}/tasks", json={"prompt": "   "})
    assert blank.status_code == 422, blank.text

    created = client.post(
        f"{api}/tasks", json={"prompt": "雨夜霓虹", "title": "   "}
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["title"].startswith("雨夜霓虹")

    async def cleanup() -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(delete(VideoTask).where(VideoTask.id == data["id"]))
            await session.commit()

    asyncio.run(cleanup())


def test_only_the_author_can_rename_a_task(client: TestClient, api: str) -> None:
    """`task:update` 是「编辑自己的任务」：read:all 不能顺带改别人的标题。"""
    owner = _bearer(client, "rename-owner", "作者", ["task:read", "task:create", "task:update"])
    colleague = _bearer(
        client,
        "rename-colleague",
        "运营",
        ["task:read", "task:read:all", "task:update"],
    )
    created = client.post(
        f"{api}/tasks", headers=owner, json={"prompt": "标题归属用例"}
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["data"]["id"]

    denied = client.patch(
        f"{api}/tasks/{task_id}", headers=colleague, json={"title": "被同事改名"}
    )
    assert denied.status_code == 403, denied.text

    # 收藏是当前账号自己的状态，read:all 的人仍然可以操作
    assert (
        client.patch(
            f"{api}/tasks/{task_id}", headers=colleague, json={"favorited": True}
        ).status_code
        == 200
    )

    assert (
        client.patch(
            f"{api}/tasks/{task_id}", headers=owner, json={"title": "作者自己改名"}
        ).status_code
        == 200
    )


def test_deleted_task_leaves_an_idempotency_tombstone(client: TestClient, api: str) -> None:
    """删掉带幂等键的任务后，同键重放不能再新建/再提交一次。"""
    from uuid import uuid4

    from db.session import get_session_factory
    from modules.task.models import TaskIdempotencyTombstone

    key = f"tomb-{uuid4().hex}"
    body = {"prompt": "墓碑用例", "idempotencyKey": key}
    created = client.post(f"{api}/tasks", json=body)
    assert created.status_code == 201, created.text
    task_id = created.json()["data"]["id"]

    async def cleanup() -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(
                delete(TaskIdempotencyTombstone).where(TaskIdempotencyTombstone.key == key)
            )
            await session.commit()

    try:
        assert (
            client.request("DELETE", f"{api}/tasks", json={"ids": [task_id]}).status_code
            == 200
        )
        replay = client.post(f"{api}/tasks", json=body)
        assert replay.status_code == 409, replay.text
        assert "已被删除" in replay.json()["message"]
    finally:
        asyncio.run(cleanup())


def test_concurrent_in_flight_bypass_is_rejected_after_commit(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """并发下两次都读到「未满」时，提交后按顺序复核，后到的那条自己撤掉。"""
    from core.config import get_settings
    from db.session import get_session_factory
    from modules.task.models import VideoTask
    from modules.task.repository import TaskRepository

    monkeypatch.setattr(get_settings(), "task_max_in_flight_per_user", 1)

    async def always_room(self, owner_id: str) -> int:  # noqa: ARG001
        return 0

    monkeypatch.setattr(TaskRepository, "count_in_flight", always_room)

    # 新账号：库里没有别人的在途任务干扰提交后的排名复核。
    headers = _bearer(client, "cap-owner", "并发账号", ["task:create", "task:read"])
    first = client.post(f"{api}/tasks", headers=headers, json={"prompt": "并发一"})
    assert first.status_code == 201, first.text
    try:
        second = client.post(f"{api}/tasks", headers=headers, json={"prompt": "并发二"})
        assert second.status_code == 429, second.text

        async def count() -> int:
            from sqlalchemy import func, select

            async with get_session_factory()() as session:
                return int(
                    await session.scalar(
                        select(func.count()).select_from(VideoTask).where(
                            VideoTask.author_id == "cap-owner",
                            VideoTask.status.in_(("queued", "running")),
                        )
                    )
                    or 0
                )

        assert asyncio.run(count()) == 1
    finally:
        async def cleanup() -> None:
            from sqlalchemy import delete

            async with get_session_factory()() as session:
                await session.execute(
                delete(VideoTask).where(VideoTask.author_id == "cap-owner")
            )
                await session.commit()

        asyncio.run(cleanup())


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


def test_cancelled_queued_task_is_not_submitted(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """取消后 worker 再取到提交作业也不能调供应商。"""
    from generation.runner import JOB_SUBMIT, GenerationRunner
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


def test_cancel_upstream_failure_is_reported_as_unknown_and_keeps_running(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """传输层失败 = 结果未知：502，任务保持 running，等轮询收口。"""
    from core.exceptions import UpstreamError
    from infra.ai.router import ModelRouter

    owner = _bearer(
        client, "cancel-unknown", "取消结果未知", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="running", external_id="run-1:task-5", submit_attempts=0
    )

    class _Provider:
        supports_cancel = True

        async def cancel(self, external_id: str) -> None:
            raise UpstreamError("网关超时")

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Provider(),
    )

    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)
    assert resp.status_code == 502, resp.text
    assert "结果未知" in resp.json()["message"]
    assert _task_row(task["id"])["status"] == "running"


def test_cancel_driver_programming_error_surfaces_instead_of_unknown(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """驱动里的编程错误不能被包装成「供应商结果未知」。

    2026-12-05 真实事故：百炼 `cancel()` 引用了没导入的名字，兜底的
    `except Exception` 把它改写成 502「供应商取消结果未知」，用户被引导去查
    上游，真实原因（我们自己的代码坏了）只留在审计 detail 里。
    编程错误必须冒出来变成 500 并进日志。
    """
    from infra.ai.router import ModelRouter

    owner = _bearer(
        client, "cancel-bug", "取消编程错误", ["task:read", "task:create", "task:cancel"]
    )
    task = _create_for(client, api, owner)
    _set_task_fields(
        task["id"], status="running", external_id="run-1:task-6", submit_attempts=0
    )

    class _Provider:
        supports_cancel = True

        async def cancel(self, external_id: str) -> None:
            raise NameError("name 'NotImplementedFeature' is not defined")

    monkeypatch.setattr(
        ModelRouter,
        "provider_for",
        lambda self, model, *, allow_fallback=True: _Provider(),
    )

    # 编程错误要**响亮地失败**：500 + 标准封套 + 错误日志里带原始 traceback。
    #
    # 这里不再断言「异常从 TestClient 原样抛出」：`UnhandledErrorMiddleware`
    # （批次 8 / P2-17）**有意**把未捕获异常收敛成 500 响应，好让跨域头与
    # `X-Request-Id` 一起带上 —— 直接抛出去时前端既读不到封套、也没有 request id
    # 可对账。用例要钉的是「别被包装成 502 供应商结果未知」，这条与中间件不冲突。
    resp = client.post(f"{api}/tasks/{task['id']}/cancel", headers=owner)

    assert resp.status_code == 500, resp.text
    body = resp.json()
    assert body["code"] == 50000
    assert "结果未知" not in body["message"], "编程错误被包装成了供应商问题"
    # 原始异常必须进日志（用户看不到 traceback，运维必须看得到）。
    captured = [
        record
        for record in caplog.records
        if record.exc_info and "未捕获异常" in record.message
    ]
    assert captured, "编程错误的 traceback 没进日志"
    assert any(
        record.exc_info is not None and record.exc_info[0].__name__ == "NameError"
        for record in captured
    ), "日志里的异常不是原始的那个"

    assert _task_row(task["id"])["status"] == "running", "仍是未知结果，不能擅自落终态"
