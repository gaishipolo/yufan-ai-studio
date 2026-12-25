"""复刻脚本 → 模板草稿封装接口（跨服务器：调 AI 工作台 HTTP 接口）。"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import make_user
from sqlalchemy import delete

from core.config import get_settings
from db.session import get_session_factory
from modules.teardown import service as teardown_service
from modules.teardown import workbench_client
from modules.teardown.models import TeardownItem, TeardownScript

API = "/api/v1"
MODEL = "libtv-wan3.0"
PROMPT = (
    "【总体描述】\n8秒，9:16竖屏，720P，开启声音。\n\n"
    "【产品】\n参考图1（产品正面图）为产品正面主参考。\n\n"
    "【镜头】\n[0–8秒] 人物A展示产品，口播。"
)
WB_BASE = "http://wb.example.test:8080"


def _add_item(item_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="测试参考视频",
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                )
            )
            await session.commit()

    asyncio.run(run())


def _add_script(
    script_id: str,
    item_id: str,
    *,
    prompt: str,
    reference_slots: list[dict[str, Any]] | None = None,
    status: str = "succeeded",
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownScript, script_id)
            if row is None:
                row = TeardownScript(
                    id=script_id,
                    report_id="tdreport-" + script_id[-8:],
                    item_id=item_id,
                )
                session.add(row)
            row.brief = {
                "product_name": "测试产品",
                "selling_points": "轻便、耐用",
                "audience": "年轻女性",
                "extra": "",
                "duration_sec": 8,
                "shot_indices": [1],
                "insight_notes": [],
            }
            row.script = {
                "title": "同款复刻脚本",
                "summary": "",
                "shots": [
                    {
                        "index": 1,
                        "duration_sec": 8,
                        "voiceover": "口播",
                        "visual_prompt": "画面",
                    }
                ],
                "video_prompt": prompt,
                "reference_slots": reference_slots
                if reference_slots is not None
                else [{"index": 1, "role": "产品正面图", "note": "锁定款式"}],
            }
            row.model = "fake/script-model"
            row.status = status
            row.error_message = ""
            await session.commit()

    asyncio.run(run())


def _cleanup(script_id: str, item_id: str, template_keys: list[str]) -> None:
    async def run() -> None:
        from modules.template_pack.models import TemplateSpec

        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownScript).where(TeardownScript.id == script_id)
            )
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            if template_keys:
                await session.execute(
                    delete(TemplateSpec).where(TemplateSpec.spec_key.in_(template_keys))
                )
            await session.commit()

    asyncio.run(run())


def _set_workbench_config(client: TestClient, *, username: str, password: str) -> None:
    res = client.patch(
        API + "/identity/me",
        json={"workbenchUsername": username, "workbenchPassword": password},
    )
    assert res.status_code == 200, res.text


def _clear_workbench_config(client: TestClient) -> None:
    res = client.patch(
        API + "/identity/me",
        json={"workbenchUsername": "", "workbenchPassword": ""},
    )
    assert res.status_code == 200, res.text


def _set_global_workbench_base(monkeypatch: pytest.MonkeyPatch, base_url: str = WB_BASE) -> None:
    """全局 AI 工作台地址（运维面板 WORKBENCH_BASE_URL）：测试里直接替掉读取函数。"""
    monkeypatch.setattr(teardown_service, "_workbench_base_url", lambda: base_url)


def _asgi_client_factory(client: TestClient):
    """把调 AI 工作台的 httpx 客户端接到同一测试 app 上。

    真实走 /identity/login 与 /template-specs 两条接口。
    """

    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=client.app),
            base_url="http://workbench.test",
        )

    return factory


@pytest.fixture()
def workbench_user(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """在（测试 app 的）工作台侧建一个带模板封装权限的账号，并把它配到 admin 的个人资料里。"""
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    admin = admin_headers(client)
    _, headers = make_user(
        client,
        admin,
        ["template_pack:read", "template_pack:create", "template_pack:publish", "catalog:read"],
    )
    me = client.get(API + "/identity/me", headers=headers)
    assert me.status_code == 200, me.text
    # make_user 的固定口令（见 library_support.make_user）
    _set_workbench_config(
        client,
        username=str(me.json()["data"]["username"]),
        password="lib-pass-12345",
    )
    try:
        yield headers
    finally:
        _clear_workbench_config(client)


def test_package_script_prompt_into_template_draft(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch, workbench_user: dict[str, str]
) -> None:
    monkeypatch.setattr(workbench_client, "_client", _asgi_client_factory(client))
    _set_global_workbench_base(monkeypatch)
    script_id = "tdtestscript0000000000000001"
    item_id = "tdtestitem000000000000000901"
    key = f"td-{suffix()}"
    _add_item(item_id)
    _add_script(script_id, item_id, prompt=PROMPT)
    try:
        response = client.post(
            api + f"/teardown/scripts/{script_id}/package-template",
            json={
                "name": "复刻模板",
                "key": key,
                "model": MODEL,
                "durationSec": 8,
                "aspectRatio": "9:16",
                "resolution": "720P",
                "slotTagIds": {"1": ["tag-product"]},
            },
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["templateKey"] == key
        assert data["templateName"] == "复刻模板"
        assert data["templateEditUrl"] == f"{WB_BASE}/templates/specs?key={key}"

        # 草稿只有作者（封装时登录的那个工作台账号）能读：用工作台账号的登录态查
        detail = client.get(api + f"/template-specs/{key}", headers=workbench_user)
        assert detail.status_code == 200, detail.text
        assert detail.json()["data"]["status"] == "draft"
        draft = detail.json()["data"]["draft"]
        assert draft["prompt"] == (
            "【总体描述】\n8秒，9:16竖屏，720P，开启声音。\n\n"
            "【产品】\n{{slot:product_image}}为产品正面主参考。\n\n"
            "【镜头】\n[0–8秒] 人物A展示产品，口播。"
        )
        slots = draft["slots"]
        assert len(slots) == 1
        assert slots[0]["key"] == "product_image"
        assert slots[0]["label"] == "产品正面图"
        assert slots[0]["binding"] == "user"
        assert slots[0]["refMode"] == "mixed"
        assert slots[0]["minCount"] == 1
        assert slots[0]["maxCount"] == 1
        assert slots[0]["tagIds"] == ["tag-product"]
        assert draft["params"]["durationSec"] == 8
        assert draft["params"]["aspectRatio"] == "9:16"
        assert draft["params"]["resolution"] == "720P"

        script = client.get(api + f"/teardown/scripts/{script_id}")
        assert script.status_code == 200, script.text
        assert script.json()["data"]["templateKey"] == key
        assert script.json()["data"]["templateEditUrl"] == (
            f"{WB_BASE}/templates/specs?key={key}"
        )

        listed = client.get(api + "/teardown/scripts")
        assert listed.status_code == 200, listed.text
        row = next(item for item in listed.json()["data"] if item["id"] == script_id)
        assert row["templateKey"] == key
        assert row["templateName"] == "复刻模板"
        assert row["templateEditUrl"] == f"{WB_BASE}/templates/specs?key={key}"
    finally:
        _cleanup(script_id, item_id, [key])


def test_package_rejects_bad_inputs_and_missing_permission(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workbench_client, "_client", _asgi_client_factory(client))
    _set_global_workbench_base(monkeypatch)
    script_id = "tdtestscript0000000000000002"
    item_id = "tdtestitem000000000000000902"
    key = f"td-{suffix()}"
    _add_item(item_id)
    _add_script(
        script_id,
        item_id,
        prompt=PROMPT + "\n参考图2（场景参考图）用于背景。",
    )
    try:
        body = {
            "name": "复刻模板",
            "key": key,
            "model": MODEL,
            "slotTagIds": {"1": ["tag-product"]},
        }
        # 正文提到参考图2，但参考槽位只有 1 条
        bad_ref = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert bad_ref.status_code == 400, bad_ref.text
        assert "参考图2" in bad_ref.json()["message"]

        # 没权限（没有 teardown:manage）→ 403
        admin = admin_headers(client)
        _, headers = make_user(client, admin, ["teardown:read"])
        forbidden = client.post(
            api + f"/teardown/scripts/{script_id}/package-template", json=body, headers=headers
        )
        assert forbidden.status_code == 403, forbidden.text

        # 全局地址已配、但个人资料没配工作台账号 → 400，并指出去个人资料配
        _add_script(script_id, item_id, prompt=PROMPT)
        not_configured = client.post(
            api + f"/teardown/scripts/{script_id}/package-template", json=body
        )
        assert not_configured.status_code == 400, not_configured.text
        assert "个人资料" in not_configured.json()["message"]

        missing = client.post(
            api + "/teardown/scripts/no-such-script/package-template", json=body
        )
        assert missing.status_code == 404
    finally:
        _cleanup(script_id, item_id, [key])


def test_package_requires_global_workbench_address(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch, workbench_user: dict[str, str]
) -> None:
    """全局地址没配：个人账号已配也封不了，提示管理员去运维面板配置。"""
    monkeypatch.setattr(workbench_client, "_client", _asgi_client_factory(client))
    _set_global_workbench_base(monkeypatch, "")
    script_id = "tdtestscript0000000000000005"
    item_id = "tdtestitem000000000000000905"
    key = f"td-{suffix()}"
    _add_item(item_id)
    _add_script(script_id, item_id, prompt=PROMPT)
    try:
        body = {"name": "复刻模板", "key": key, "model": MODEL}
        res = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert res.status_code == 400, res.text
        assert "运维面板" in res.json()["message"]
    finally:
        _cleanup(script_id, item_id, [key])


def test_package_maps_workbench_errors(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch, workbench_user: dict[str, str]
) -> None:
    _set_global_workbench_base(monkeypatch)
    script_id = "tdtestscript0000000000000004"
    item_id = "tdtestitem000000000000000904"
    key = f"td-{suffix()}"
    _add_item(item_id)
    _add_script(script_id, item_id, prompt=PROMPT)
    try:
        body = {
            "name": "复刻模板",
            "key": key,
            "model": "no-such-model",
            "durationSec": 8,
        }
        # 工作台校验不过（模型不存在）→ 400 并带上工作台的错误说明
        monkeypatch.setattr(workbench_client, "_client", _asgi_client_factory(client))
        bad_model = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert bad_model.status_code == 400, bad_model.text
        assert "AI 工作台" in bad_model.json()["message"]

        # 工作台密码错 → 登录失败，提示检查个人资料里的账号密码
        me = client.get(api + "/identity/me")
        assert me.status_code == 200
        username = me.json()["data"]["workbenchUsername"]
        _set_workbench_config(client, username=username, password="wrong-pass-1")
        bad_login = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert bad_login.status_code == 400, bad_login.text
        assert "登录 AI 工作台失败" in bad_login.json()["message"]

        # 网络不通 → 503（连接失败/超时）
        def failing_factory() -> httpx.AsyncClient:
            def handler(request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError("boom", request=request)

            return httpx.AsyncClient(transport=httpx.MockTransport(handler))

        monkeypatch.setattr(workbench_client, "_client", failing_factory)
        _set_workbench_config(client, username=username, password="lib-pass-12345")
        offline = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert offline.status_code == 503, offline.text
        assert "连接 AI 工作台失败" in offline.json()["message"]
    finally:
        _cleanup(script_id, item_id, [key])


def test_package_requires_finished_script_and_prompt(
    client: TestClient, api: str
) -> None:
    script_id = "tdtestscript0000000000000003"
    item_id = "tdtestitem000000000000000903"
    key = f"td-{suffix()}"
    _add_item(item_id)
    _add_script(script_id, item_id, prompt="", status="running")
    try:
        body = {"name": "复刻模板", "key": key, "model": MODEL}
        running = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert running.status_code == 400, running.text
        assert "尚未生成完成" in running.json()["message"]

        _add_script(script_id, item_id, prompt="", status="succeeded")
        empty = client.post(api + f"/teardown/scripts/{script_id}/package-template", json=body)
        assert empty.status_code == 400, empty.text
        assert "提示词" in empty.json()["message"]
    finally:
        _cleanup(script_id, item_id, [key])
