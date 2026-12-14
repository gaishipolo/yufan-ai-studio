"""渲染错误详情：受控 stderr 落库、权限边界、30 天清理与契约字段。

用户拍板：stderr 只存最后 4KB、脱敏、30 天、不存完整命令；管理员不获得
retry:any（重试仍 owner-only，由既有审片用例覆盖）。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from types import SimpleNamespace

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user, upload_mixcut_video

from db.base import utcnow
from db.session import get_session_factory
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender
from modules.mixcut.render_errors import (
    MAX_STDERR_TAIL,
    build_error_detail,
    purge_expired_render_errors,
)

API = "/api/v1"


def _insert_render(
    *,
    owner_id: str,
    reviewer_id: str,
    order_status: str = "failed",
    cut_status: str = "failed",
    render_status: str = "failed",
    error: str = "渲染失败，请重试",
    error_code: str = "RENDER_FAILED",
    error_detail: dict | None = None,
    updated_at=None,
    picks: list[dict] | None = None,
) -> tuple[str, str, str]:
    order_id = uuid.uuid4().hex
    cut_id = uuid.uuid4().hex
    render_id = uuid.uuid4().hex

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutOrder(
                    id=order_id,
                    title=f"错误详情-{order_id[:6]}",
                    owner_id=owner_id,
                    reviewer_id=reviewer_id,
                    framework_id="",
                    product_id="",
                    config={
                        "schemaVersion": 2,
                        "segments": [
                            {"key": "s1", "categoryId": "cat_front", "tagIds": []}
                        ],
                        "limits": {"assetMaxUsesPerOrder": 1},
                    },
                    cut_count=1,
                    seed="render-error-seed",
                    status=order_status,
                    error=error if order_status == "failed" else "",
                    state_version=0,
                )
            )
            session.add(
                MixcutCut(
                    id=cut_id,
                    order_id=order_id,
                    index=0,
                    status=cut_status,
                    seed="render-error-seed:0",
                    picks=picks or [],
                )
            )
            session.add(
                MixcutRender(
                    id=render_id,
                    order_id=order_id,
                    cut_id=cut_id,
                    attempt=1,
                    status=render_status,
                    progress=0,
                    temp_key="",
                    duration=None,
                    error=error,
                    error_code=error_code,
                    error_detail=error_detail,
                    **({"updated_at": updated_at} if updated_at else {}),
                )
            )
            await session.commit()

    asyncio.run(run())
    return order_id, cut_id, render_id


def test_build_error_detail_truncates_redacts_and_strips_control_chars() -> None:
    # 长日志在前、敏感行在后：tail 取最后 4KB，脱敏行必须仍在尾巴里。
    stderr = (
        "x" * 6000
        + "\npassword=hunter2\n"
        + "postgresql://user:topsecret@db.local/app\n"
        + "Authorization: Bearer abcdefghijklmnopqrstuvwxyz\n"
        + "\x00\x1b[31mcontrol\x1b[0m\n"
    )
    detail = build_error_detail(
        "RENDER_FAILED", "渲染失败，请重试", exit_code=1, stderr=stderr
    )

    assert detail["code"] == "RENDER_FAILED"
    assert detail["stage"] == "render"
    assert detail["exitCode"] == 1
    tail = detail["stderrTail"]
    assert isinstance(tail, str)
    assert len(tail) <= MAX_STDERR_TAIL
    assert "hunter2" not in tail
    assert "topsecret" not in tail
    assert "abcdefghijklmnopqrstuvwxyz" not in tail
    assert "<redacted>" in tail and "***@" in tail
    assert "\x00" not in tail and "\x1b" not in tail
    assert "control" in tail
    assert "\n" in tail
    # 不存完整命令：没有 ffmpeg 参数/本地路径字段
    assert "cmd" not in detail and "command" not in detail

    assert build_error_detail("RENDER_FAILED", "x")["stderrTail"] is None


def test_render_error_endpoint_visibility_and_fallback(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_h = make_user(client, admin, ["mixcut:review"])
    stranger, stranger_h = make_user(client, admin, ["mixcut:order:read"])
    _, asset_h = make_user(client, admin, ["mixcut:asset:read"])

    detail = {
        "code": "RENDER_FAILED",
        "message": "渲染失败，请重试",
        "stage": "render",
        "exitCode": 2,
        "stderrTail": "ffmpeg: 编码失败",
        "createdAt": utcnow().isoformat(),
    }
    order_id, cut_id, render_id = _insert_render(
        owner_id=owner["id"], reviewer_id=reviewer["id"], error_detail=detail
    )

    def get(headers, rid=render_id):
        return client.get(f"{API}/mixcut/renders/{rid}/error", headers=headers)

    owner_res = get(owner_h)
    assert owner_res.status_code == 200, owner_res.text
    payload = owner_res.json()["data"]
    assert payload["renderId"] == render_id
    assert payload["cutId"] == cut_id
    assert payload["orderId"] == order_id
    assert payload["attempt"] == 1
    assert payload["code"] == "RENDER_FAILED"
    assert payload["message"] == "渲染失败，请重试"
    assert payload["stage"] == "render"
    assert payload["exitCode"] == 2
    assert payload["stderrTail"] == "ffmpeg: 编码失败"
    assert payload["createdAt"]

    # 受派审片人可读；非 owner/非受派/无 read:any 的普通用户 403
    assert get(reviewer_h).status_code == 200
    assert get(stranger_h).status_code == 403
    assert get(admin).status_code == 200
    # 连工单读权限都没有：路由权限直接 403
    assert get(asset_h).status_code == 403

    # 旧 render（error_detail=NULL）：stderrTail 为空，code/message 取落库字段
    _, _, legacy_id = _insert_render(
        owner_id=owner["id"],
        reviewer_id=reviewer["id"],
        error="旧渲染失败",
        error_code="RENDER_TEMP_QUOTA",
        error_detail=None,
    )
    legacy = get(owner_h, legacy_id).json()["data"]
    assert legacy["code"] == "RENDER_TEMP_QUOTA"
    assert legacy["message"] == "旧渲染失败"
    assert legacy["stderrTail"] is None

    # 工单详情暴露 errorCode（MixcutRenderOut）
    order = client.get(f"{API}/mixcut/orders/{order_id}", headers=admin).json()["data"]
    assert order["cuts"][0]["render"]["errorCode"] == "RENDER_FAILED"

    missing = client.get(
        f"{API}/mixcut/renders/{uuid.uuid4().hex}/error", headers=owner_h
    )
    assert missing.status_code == 404


async def _read_render(render_id: str) -> MixcutRender:
    async with get_session_factory()() as session:
        row = await session.get(MixcutRender, render_id)
        assert row is not None
        return row


def test_worker_writes_stderr_detail_and_success_clears(
    client: TestClient, monkeypatch
) -> None:
    from infra.queue.base import Job
    from modules.mixcut import worker

    admin = admin_headers(client)
    asset = upload_mixcut_video(client, API, admin, name="error-detail.mp4")
    _, _, render_id = _insert_render(
        owner_id="u_001",
        reviewer_id="u_001",
        order_status="rendering",
        cut_status="queued",
        render_status="queued",
        error="",
        error_code="",
        picks=[{"assetId": asset["id"], "segmentKey": "s1", "durationSec": 1.0}],
    )

    fake = SimpleNamespace(
        returncode=1,
        stderr="y" * 6000 + "\nffmpeg failed\npassword=hunter2\n",
    )
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: fake)

    asyncio.run(
        worker.render_cut(Job(name="mixcut.render", payload={"renderId": render_id}))
    )

    render = asyncio.run(_read_render(render_id))
    assert render.status == "failed"
    assert render.error_code == "RENDER_FAILED"
    detail = render.error_detail or {}
    assert detail["code"] == "RENDER_FAILED"
    assert detail["exitCode"] == 1
    assert len(detail["stderrTail"]) <= MAX_STDERR_TAIL
    assert "hunter2" not in detail["stderrTail"]
    assert "<redacted>" in detail["stderrTail"]

    # 成功收尾清空 detail（旧错误不留在成功记录上）
    from modules.mixcut.worker import _finalize_render

    order2, cut2, render2 = _insert_render(
        owner_id="u_001",
        reviewer_id="u_001",
        order_status="rendering",
        cut_status="rendering",
        render_status="rendering",
        error_detail={"code": "OLD", "message": "旧错误"},
    )

    async def finalize_success() -> None:
        async with get_session_factory()() as session:
            ok = await _finalize_render(
                session,
                render_id=render2,
                order_id=order2,
                cut_id=cut2,
                success=True,
                temp_key="",
                duration=1.0,
                size_bytes=10,
            )
            assert ok

    asyncio.run(finalize_success())
    cleared = asyncio.run(_read_render(render2))
    assert cleared.error_detail is None
    assert cleared.error_code == ""


def test_recover_interrupted_writes_code_and_message_only() -> None:
    from modules.mixcut.worker import recover_interrupted_renders

    _, _, render_id = _insert_render(
        owner_id="u_001",
        reviewer_id="u_001",
        order_status="rendering",
        cut_status="rendering",
        render_status="rendering",
        error="",
        error_code="",
    )
    asyncio.run(recover_interrupted_renders())

    row = asyncio.run(_read_render(render_id))
    detail = row.error_detail or {}
    assert detail["code"] == "RENDER_INTERRUPTED"
    assert detail["message"] == "服务重启导致渲染中断，请重试"
    assert detail.get("stderrTail") is None
    assert detail.get("exitCode") is None


def test_error_detail_is_purged_after_thirty_days() -> None:
    old_detail = {"code": "RENDER_FAILED", "message": "旧", "stderrTail": "tail"}
    recent_detail = {"code": "RENDER_FAILED", "message": "新", "stderrTail": "tail"}
    _, _, old_id = _insert_render(
        owner_id="u_001",
        reviewer_id="u_001",
        error_detail=old_detail,
        updated_at=utcnow() - timedelta(days=40),
    )
    _, _, recent_id = _insert_render(
        owner_id="u_001",
        reviewer_id="u_001",
        error_detail=recent_detail,
        updated_at=utcnow() - timedelta(days=3),
    )

    async def purge() -> int:
        async with get_session_factory()() as session:
            count = await purge_expired_render_errors(session)
            await session.commit()
            return count

    assert asyncio.run(purge()) == 1

    async def detail_of(render_id: str) -> dict | None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutRender, render_id)
            assert row is not None
            return row.error_detail

    assert asyncio.run(detail_of(old_id)) is None
    assert asyncio.run(detail_of(recent_id)) == recent_detail
