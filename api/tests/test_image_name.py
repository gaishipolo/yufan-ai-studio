"""生图任务名：模板库传模板名时用模板名，否则仍从提示词派生。

视频任务走 `POST /tasks`，有 `title` 字段，模板库传的是模板名；
生图以前没有名字字段，后端直接拿提示词前 120 字当名字，卡片被一长段话挤满，
同一个模板出的多条任务也看不出是同一个模板。现在有了可选 `name`。

这里读**数据库里的 ImageJob.name**，不是响应里的映射 —— 响应可能另有加工，
钉住真值才能确定「任务中心那张卡片显示什么」。
"""

from __future__ import annotations

import asyncio
from typing import Any

from auth_support import admin_headers
from fastapi.testclient import TestClient

from db.session import get_session_factory
from modules.image.models import ImageJob

API = "/api/v1"


def _stored_name(job_id: str) -> str:
    async def run() -> str:
        async with get_session_factory()() as session:
            row = await session.get(ImageJob, job_id)
            assert row is not None, f"生图记录不存在：{job_id}"
            return row.name

    return asyncio.run(run())


def _stored_template(job_id: str) -> tuple[str | None, int | None, str | None]:
    async def run() -> tuple[str | None, int | None, str | None]:
        async with get_session_factory()() as session:
            row = await session.get(ImageJob, job_id)
            assert row is not None, f"生图记录不存在：{job_id}"
            return row.template_key, row.template_version, row.template_name

    return asyncio.run(run())


def _cleanup(job_id: str) -> None:
    async def run() -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(delete(ImageJob).where(ImageJob.id == job_id))
            await session.commit()

    asyncio.run(run())


def test_same_idempotency_key_replays_the_same_image_job(
    client: TestClient,
) -> None:
    """双击/超时重试只创建一条生图；同键换参数必须 409。"""
    from uuid import uuid4

    headers = admin_headers(client)
    key = f"image-{uuid4().hex}"
    body = {"prompt": "幂等测试：一只白猫", "idempotencyKey": key}
    first = _submit(client, headers, body)
    second = _submit(client, headers, body)
    assert first == second

    changed = client.post(
        f"{API}/generations/image",
        json={**body, "prompt": "同键但换了提示词"},
        headers=headers,
    )
    assert changed.status_code == 409, changed.text
    _cleanup(first)


def _submit(client: TestClient, headers: dict[str, str], body: dict[str, Any]) -> str:
    resp = client.post(f"{API}/generations/image", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return str(resp.json()["data"]["id"])


def test_传了name就用它当任务名(client: TestClient) -> None:
    """模板库那条路：传模板名，卡片上显示的应该是模板名而不是整段提示词。"""
    headers = admin_headers(client)
    job_id = _submit(
        client,
        headers,
        {"prompt": "一段很长的提示词，本不该出现在任务名里", "name": "都在模仿我的版型"},
    )
    try:
        assert _stored_name(job_id) == "都在模仿我的版型"
    finally:
        _cleanup(job_id)


def _insert_template(key: str, name: str, *, current_version: int = 1) -> None:
    async def run() -> None:
        from modules.template_pack.models import TemplateSpec

        async with get_session_factory()() as session:
            session.add(
                TemplateSpec(
                    spec_key=key,
                    name=name,
                    owner_id="u_001",
                    status="published",
                    current_version=current_version,
                )
            )
            await session.commit()

    asyncio.run(run())


def _cleanup_template(key: str) -> None:
    async def run() -> None:
        from sqlalchemy import delete

        from modules.template_pack.models import TemplateSpec

        async with get_session_factory()() as session:
            await session.execute(delete(TemplateSpec).where(TemplateSpec.spec_key == key))
            await session.commit()

    asyncio.run(run())


def test_模板身份随生图记录落库(client: TestClient) -> None:
    """从模板库提交时由模板目录解析并冻结 key/version/name；直接生图三列都为空。"""
    from uuid import uuid4

    headers = admin_headers(client)
    key = f"tpl-usage-{uuid4().hex[:8]}"
    _insert_template(key, "用法模板", current_version=3)
    job_id = ""
    try:
        job_id = _submit(
            client,
            headers,
            {
                "prompt": "模板生成",
                "templateKey": key,
                "templateVersion": 2,
                "templateName": "客户端自报的名字",
            },
        )
        # 版本按请求且经目录确认；名字必须取目录里的真实模板名，不采信客户端自报
        assert _stored_template(job_id) == (key, 2, "用法模板")
    finally:
        if job_id:
            _cleanup(job_id)
        _cleanup_template(key)


def test_伪造或不存在的模板身份不落库(client: TestClient) -> None:
    """审查 P2-20：带假 templateKey 提交生图，不能原样写进模板用量统计。"""
    from uuid import uuid4

    headers = admin_headers(client)
    job_id = _submit(
        client,
        headers,
        {
            "prompt": "伪造模板身份",
            "templateKey": f"fake-{uuid4().hex[:8]}",
            "templateVersion": 99,
            "templateName": "被刷出来的模板",
        },
    )
    try:
        assert _stored_template(job_id) == (None, None, None)
    finally:
        _cleanup(job_id)


def test_不传name仍从提示词派生(client: TestClient) -> None:
    """直接生图（不经过模板库）没有模板名，保持老行为，别把任务名弄成空。"""
    headers = admin_headers(client)
    job_id = _submit(client, headers, {"prompt": "赛博朋克少女半身像"})
    try:
        assert _stored_name(job_id) == "赛博朋克少女半身像"
    finally:
        _cleanup(job_id)


def test_name超长被拒(client: TestClient) -> None:
    """和库列 200 字对齐：超长在入参就拦，别等写库被截。"""
    headers = admin_headers(client)
    resp = client.post(
        f"{API}/generations/image",
        json={"prompt": "正常提示词", "name": "长" * 201},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text


def test_模板名的长度能原样存下(client: TestClient) -> None:
    """模板名允许 160 字，模板库把它原样当任务名传 —— 卡片上要看到完整的名字。"""
    headers = admin_headers(client)
    title = "长模板名" * 40  # 160 字，正好是模板名的上限
    job_id = _submit(client, headers, {"prompt": "正常提示词", "name": title})
    try:
        assert _stored_name(job_id) == title
    finally:
        _cleanup(job_id)


def test_任务名上限与模板名和视频标题对齐() -> None:
    """三个上限必须是同一条线：模板名（160）≤ 生图任务名 ≤ 库列宽 = 视频标题。

    漂移的表现是「模板能发布、点生成才 422」：模板名上限 160，模板库把它原样
    当任务名传，生图接口的上限比它小就把提交挡掉了。列宽又比接口小，则写库时
    截断，同一模板的生图与视频卡片会显示成两个名字。
    """
    from annotated_types import MaxLen

    from modules.image.schema import GenerateImageIn
    from modules.task.schema import CreateTaskIn
    from modules.template_pack.spec_schema import TemplateSpecIn

    def _limit(model: Any, field: str) -> int:
        return [
            item.max_length
            for item in model.model_fields[field].metadata
            if isinstance(item, MaxLen)
        ][0]

    image_limit = _limit(GenerateImageIn, "name")
    assert image_limit >= _limit(TemplateSpecIn, "name")
    assert image_limit == _limit(CreateTaskIn, "title")
    assert image_limit == ImageJob.__table__.c.name.type.length


def test_占位模型不能从通用生图入口提交(client: TestClient) -> None:
    """echo 的模型只供离线联调：猜中 id 也不能在通用入口产出 example.com 假图。"""
    headers = admin_headers(client)
    resp = client.post(
        f"{API}/generations/image",
        headers=headers,
        json={"prompt": "占位模型", "model": "seedream-3"},
    )
    assert resp.status_code == 400, resp.text
    assert "不能用于通用生图入口" in resp.json()["message"]


def test_failed_job_replay_needs_a_new_idempotency_key(client: TestClient) -> None:
    """同键重放一条失败记录不能再回 201「已提交」：那张图永远不会出现。"""
    from uuid import uuid4

    async def mark_failed(job_id: str) -> None:
        async with get_session_factory()() as session:
            row = await session.get(ImageJob, job_id)
            assert row is not None
            row.status = "failed"
            row.error_message = "上游失败"
            await session.commit()

    headers = admin_headers(client)
    key = f"image-{uuid4().hex}"
    body = {"prompt": "幂等失败重放", "idempotencyKey": key}
    job_id = _submit(client, headers, body)
    try:
        asyncio.run(mark_failed(job_id))
        again = client.post(f"{API}/generations/image", json=body, headers=headers)
        assert again.status_code == 409, again.text
        assert "已失败" in again.json()["message"]
    finally:
        _cleanup(job_id)
