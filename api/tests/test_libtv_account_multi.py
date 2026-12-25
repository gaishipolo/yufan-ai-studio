"""任务中心额度条：多账号。

用户配了免费池 + 积分池两个地址，但接口以前只查「默认账号」（积分池第一个），
任务列表只显示一条额度条。这里钉住：配置过的每个账号都要列出来（去重保序），
单账号 / 两个池都没配时仍保持旧行为。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user

from modules.model_driver.libtv import account as libtv_account
from modules.model_driver.libtv import executor as libtv

FREE = "http://127.0.0.1:9411"
CREDITS = "http://127.0.0.1:9412"
THIRD = "http://127.0.0.1:9413"


def _settings(**over: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "browser_url": FREE,
        "browser_urls": "",
        "credits_browser_url": "",
        "credits_browser_urls": "",
        "node": "node",
    }
    base.update(over)
    return SimpleNamespace(**base)


def test_configured_accounts_unions_free_and_credit_pools(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        libtv,
        "get_libtv_settings",
        lambda: _settings(
            browser_urls=f"{FREE},{CREDITS}",
            credits_browser_urls=f"{CREDITS},{THIRD}",
        ),
    )
    assert libtv.configured_browser_urls() == (FREE, CREDITS)
    # 免费池在前、积分池独有的接后，重复的 9412 只出现一次
    assert libtv_account.configured_accounts() == (FREE, CREDITS, THIRD)


def test_configured_accounts_falls_back_to_single_account(monkeypatch: Any) -> None:
    """两个池都没配时退回默认账号，老部署仍然只有一条。"""
    monkeypatch.setattr(libtv, "get_libtv_settings", lambda: _settings())
    assert libtv.configured_browser_urls() == ()
    assert libtv_account.configured_accounts() == (FREE,)


async def test_snapshot_all_returns_each_account(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        libtv,
        "get_libtv_settings",
        lambda: _settings(
            browser_urls=f"{FREE},{CREDITS}",
            credits_browser_urls=f"{CREDITS}",
        ),
    )
    seen: list[str] = []

    async def fake_snapshot(account: str = "") -> dict[str, Any]:
        seen.append(account)
        return {
            "account": account,
            "asset": None,
            "freePower": 0,
            "zeroPowerBenefits": [],
        }

    monkeypatch.setattr(libtv_account, "snapshot", fake_snapshot)
    items = await libtv_account.snapshot_all()
    assert [item["account"] for item in items] == [FREE, CREDITS]
    assert seen == [FREE, CREDITS]


def test_account_endpoint_lists_every_configured_account(
    client: TestClient, api: str, monkeypatch: Any
) -> None:
    admin = admin_headers(client)
    _user, headers = make_user(client, admin, ["model_driver:read"])

    async def fake_snapshot(account: str = "") -> dict[str, Any]:
        usable = {FREE: 111220, CREDITS: 500}.get(account, 0)
        return {
            "account": account,
            "asset": SimpleNamespace(
                usable_power=usable,
                free_usable_power=0,
                used_power=0,
                total_power=usable,
                task_can_submit=10 if account == FREE else 3,
                concurrent=0,
                name="至尊版VIP",
                expire_date="",
            ),
            "freePower": 0,
            "zeroPowerBenefits": [],
        }

    monkeypatch.setattr(libtv_account, "configured_accounts", lambda: (FREE, CREDITS))
    monkeypatch.setattr(
        libtv_account, "default_account", lambda billing_mode="credits": FREE
    )
    monkeypatch.setattr(libtv_account, "snapshot", fake_snapshot)

    resp = client.get(f"{api}/model-driver/libtv/account", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    # 顶层仍是默认账号，兼容旧调用
    assert data["account"] == FREE
    assert data["asset"]["usablePower"] == 111220
    # 每个已配置账号都列出来，分别带自己的额度 / 可提交数
    assert [item["account"] for item in data["accounts"]] == [FREE, CREDITS]
    assert [item["asset"]["taskCanSubmit"] for item in data["accounts"]] == [10, 3]
    assert data["accounts"][1]["asset"]["usablePower"] == 500
    assert data["accounts"][1]["asset"]["memberLevel"] == "至尊版VIP"
