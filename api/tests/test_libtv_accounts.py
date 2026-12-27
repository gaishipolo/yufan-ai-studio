"""LibTV 双账号：按计费模式选账号、账号绑定、每账号一把串行锁。

背景：9411 那个账号的积分快用完了，但它的 0 积分畅用（免费）队列照常能用；
积分加速必须落到 9412 那个还有额度的账号上。所以「哪个账号」不是随机或
轮询出来的，而是**由计费模式决定**的：

- `billingMode=credits` → `LIBTV_CREDITS_BROWSER_URL`（9412），**不降级**；
- `billingMode=free`    → 账号池里第一个在线的（9411 优先，掉线才用 9412）。

另一条不能破的约束是**账号绑定**：一次任务从上传到下载必须回同一个账号，
上游 `task_id` 和上传素材都属于那个账号。绑定记在 `run.json::browser_url`。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from modules.model_driver.libtv import executor as libtv
from modules.model_driver.libtv import process as libtv_process
from modules.model_driver.libtv.state import LibTVState

FREE = "http://127.0.0.1:9411"
CREDITS = "http://127.0.0.1:9412"


def _settings(
    *,
    browser_url: str = FREE,
    browser_urls: str = "",
    credits_browser_url: str = "",
    credits_browser_urls: str = "",
    node: str = "node",
    free_queue_enabled: bool = False,
) -> SimpleNamespace:
    return SimpleNamespace(
        browser_url=browser_url,
        browser_urls=browser_urls,
        credits_browser_url=credits_browser_url,
        credits_browser_urls=credits_browser_urls,
        # node 随设置一起搬进了供应商侧（以前在全局配置里）。
        node=node,
        free_queue_enabled=free_queue_enabled,
    )


@pytest.fixture(autouse=True)
def _reset_credit_cursor() -> None:
    """选号游标是进程内状态：每个用例都从「谁都没被分过」开始。"""
    libtv._credit_cursor.clear()


@pytest.fixture
def two_accounts(monkeypatch: pytest.MonkeyPatch) -> None:
    """9411 免费、9412 积分。"""
    monkeypatch.setattr(
        libtv,
        "get_libtv_settings",
        lambda: _settings(browser_urls=f"{FREE},{CREDITS}", credits_browser_url=CREDITS),
    )


# ---------- 账号池解析 ----------


def test_single_account_configuration_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    """没配账号池时退回单账号行为：老部署一行都不用改。"""
    monkeypatch.setattr(libtv, "get_libtv_settings", lambda: _settings())
    assert libtv.account_urls() == (FREE,)
    assert libtv.credit_account_url() == ""


def test_account_pool_is_ordered_and_deduplicated(two_accounts: None) -> None:
    assert libtv.account_urls() == (FREE, CREDITS)


def test_unregistered_cdp_account_is_rejected(two_accounts: None) -> None:
    """客户端只能引用配置里登记过的 CDP；任意 loopback 地址不接受。"""
    from core.exceptions import BadRequest
    from modules.model_driver.libtv import account

    assert account._validated_account(f"{FREE}/") == FREE
    with pytest.raises(BadRequest, match="未登记"):
        account._validated_account("http://127.0.0.1:9999")


def test_account_urls_tolerate_trailing_slash_and_whitespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`...:9411/` 与 `...:9411 ` 是同一个账号，不该被当成两个。"""
    monkeypatch.setattr(
        libtv,
        "get_libtv_settings",
        lambda: _settings(browser_urls=f" {FREE}/ , {CREDITS} "),
    )
    assert libtv.account_urls() == (FREE, CREDITS)


# ---------- 选号规则 ----------


def test_credit_queue_uses_its_own_account(two_accounts: None) -> None:
    assert libtv.select_browser("credits", has_task=False) == CREDITS


def test_credit_queue_does_not_fall_back_to_the_free_only_account(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """9412 掉线时仍然返回 9412。

    回落到 9411 只会换来一次被上游拒绝的提交（那个账号没有积分），
    而且错误发生在「已经传完素材」之后。宁可报「浏览器未连接」。
    """
    monkeypatch.setattr(libtv, "browser_online", lambda url: url == FREE)
    assert libtv.select_browser("credits", has_task=False) == CREDITS


def test_free_queue_takes_the_first_online_account(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    monkeypatch.setattr(libtv, "browser_online", lambda url: url == CREDITS)
    assert libtv.select_browser("free", has_task=False) == CREDITS


def test_free_queue_prefers_the_primary_account(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """两个都在线时用 9411：免费队列不花积分，额度快用完的账号正好拿来跑免费。"""
    monkeypatch.setattr(libtv, "browser_online", lambda url: True)
    assert libtv.select_browser("free", has_task=False) == FREE


def test_free_queue_falls_back_to_the_primary_when_all_are_offline(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """全都没起来也别返回空串：报错消息要带着一个具体端口，人才知道去看哪个。"""
    monkeypatch.setattr(libtv, "browser_online", lambda url: False)
    assert libtv.select_browser("free", has_task=False) == FREE


def test_existing_upstream_task_stays_on_the_submitting_account(
    two_accounts: None,
) -> None:
    """已经有 task_id 的历史任务：换号查不到任务，所以不按计费模式重挑。"""
    assert libtv.select_browser("credits", has_task=True) == FREE


# ---------- 积分账号池：两个号都有积分时轮流接单 ----------


def _two_credit_accounts(
    monkeypatch: pytest.MonkeyPatch, *, online: tuple[str, ...] = (FREE, CREDITS)
) -> None:
    """两个账号都在积分池里，免费池留空（免费队列已下线）。"""
    monkeypatch.setattr(
        libtv,
        "get_libtv_settings",
        lambda: _settings(credits_browser_urls=f"{FREE},{CREDITS}"),
    )
    monkeypatch.setattr(libtv, "browser_online", lambda url: url in online)


def test_credits_pool_alternates_between_accounts(monkeypatch: pytest.MonkeyPatch) -> None:
    """两个号都还有积分：新任务按「最久没被分到」轮流落，否则 9412 永远接不到单。"""
    _two_credit_accounts(monkeypatch)
    picks = [libtv.select_browser("credits", has_task=False) for _ in range(4)]
    assert picks == [FREE, CREDITS, FREE, CREDITS]


def test_credits_pool_skips_the_offline_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """池子里掉线的那个跳过，不让任务落到一个没有浏览器在听的端口上。"""
    _two_credit_accounts(monkeypatch, online=(CREDITS,))
    picks = [libtv.select_browser("credits", has_task=False) for _ in range(3)]
    assert picks == [CREDITS, CREDITS, CREDITS]


def test_credits_pool_still_names_a_port_when_every_browser_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """全掉线也要返回池里的真实端口：报错消息得指着某个号去查。"""
    _two_credit_accounts(monkeypatch, online=())
    assert libtv.select_browser("credits", has_task=False) in (FREE, CREDITS)


def test_credits_pool_parsing_accepts_separators_and_dedupes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        libtv,
        "get_libtv_settings",
        lambda: _settings(credits_browser_urls=f" {FREE}/ ; {CREDITS}\n{CREDITS} "),
    )
    assert libtv.credit_account_urls() == (FREE, CREDITS)
    # 默认账号（查额度、展示状态用）就是池子第一个。
    assert libtv.credit_account_url() == FREE


def test_credits_pool_falls_back_to_the_single_account_key(
    two_accounts: None,
) -> None:
    """只配了 `LIBTV_CREDITS_BROWSER_URL` 的老部署：池子就是那一个号。"""
    assert libtv.credit_account_urls() == (CREDITS,)
    assert libtv.select_browser("credits", has_task=False) == CREDITS


# ---------- 账号绑定 ----------


def _state(monkeypatch: pytest.MonkeyPatch, **fields: Any) -> None:
    monkeypatch.setattr(libtv, "state", lambda path: LibTVState(id="a" * 32, **fields))


def test_pinned_account_wins_over_configuration(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """档案里绑的是 9411，就继续用 9411 —— 即使这一单是积分模式。

    这正是「改配置后历史任务仍然能查」的那条路径。
    """
    _state(monkeypatch, billing_mode="credits", browser_url=FREE, task_id="upstream")
    assert libtv.browser_for(Path(".")) == FREE


def test_unpinned_new_run_follows_the_billing_mode(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    _state(monkeypatch, billing_mode="credits")
    assert libtv.browser_for(Path(".")) == CREDITS


def test_unpinned_free_run_uses_the_account_pool(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    _state(monkeypatch, billing_mode="free")
    monkeypatch.setattr(libtv, "browser_online", lambda url: url == CREDITS)
    assert libtv.browser_for(Path(".")) == CREDITS


def test_missing_archive_falls_back_to_the_primary_account(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """档案读不到时不能把整个阶段卡在选号上：退回默认账号，让桥接层报真正的错。"""

    def broken(path: Any) -> LibTVState:
        raise FileNotFoundError("run.json")

    monkeypatch.setattr(libtv, "state", broken)
    assert libtv.browser_for(Path(".")) == FREE


# ---------- 账号级串行锁 ----------


def test_each_account_gets_its_own_lock() -> None:
    """两个账号各一把锁：9411 上传时 9412 的积分任务不该排队。"""
    assert libtv_process.account_lock_name(FREE) != libtv_process.account_lock_name(CREDITS)
    assert libtv_process.account_lock_name(FREE).startswith(libtv_process.ACCOUNT_LOCK_NAME)
    assert "9412" in libtv_process.account_lock_name(CREDITS)


def test_same_account_shares_one_lock() -> None:
    assert libtv_process.account_lock_name(FREE) == libtv_process.account_lock_name(f"{FREE}/")


def test_missing_account_keeps_the_legacy_lock_name() -> None:
    assert libtv_process.account_lock_name("") == libtv_process.ACCOUNT_LOCK_NAME


# ---------- 账号一路传到子进程 ----------


async def test_stage_passes_the_account_to_supervisor_and_bridge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, two_accounts: None
) -> None:
    """选中的账号必须同时进参数包与子进程环境。

    只给环境变量不够：监督进程要用参数包里的账号挑锁，两者取不同的来源就会
    「锁在 9411 上、浏览器连的是 9412」。
    """
    monkeypatch.setattr(libtv, "run_path", lambda _: tmp_path)
    _state(monkeypatch, billing_mode="credits")
    captured: dict[str, Any] = {}
    payloads: list[dict[str, Any]] = []

    def start(*args: Any, **kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)

        def communicate(payload: bytes) -> None:
            payloads.append(json.loads(payload))

        return SimpleNamespace(communicate=communicate, returncode=1)

    monkeypatch.setattr(libtv.subprocess, "Popen", start)
    await libtv.execute_stage("a" * 32, "submit")

    assert captured["env"]["JS_REVERSE_BROWSER_URL"] == CREDITS
    assert payloads[0]["browser"] == CREDITS


def test_browser_outage_names_the_offending_account() -> None:
    """报错里的端口是「去看哪个浏览器」的唯一线索，必须是真正出问题的那个。"""
    explained = libtv.explain_login_failure(
        libtv.ExecutorResult(code="ADAPTER_FAILED", stage="submit"),
        libtv.AdapterError(code="LOGIN_REQUIRED", stage="login", detail="fetch failed"),
        CREDITS,
    )
    assert "9412" in explained.message
    assert "9411" not in explained.message


async def test_account_request_ignores_socks_proxy_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """宿主环境带 ALL_PROXY=socks5:// 时，未装 socksio 也不该在建 client 时直接炸掉。"""
    import httpx

    from modules.model_driver.libtv import account

    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:7897")

    async def fake_headers(_account: str) -> dict[str, str]:
        return {"token": "tok"}

    async def fake_request(
        self: httpx.AsyncClient, method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": {}})

    monkeypatch.setattr(account, "_headers", fake_headers)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)

    payload = await account._request(
        "GET", f"{account.API_ART}/api/www/member/account", account=CREDITS
    )
    assert payload == {"code": 0, "data": {}}


async def test_progress_merges_multi_account_responses(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """9411 查 9412 的任务会回 status=3/percent=0；多账号下要择优取归属账号的真实进度。"""
    from modules.model_driver.libtv import account

    async def fake_request(
        method: str, url: str, *, account: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if account == FREE:
            return {
                "code": 0,
                "data": {
                    "progresses": [
                        {
                            "taskId": "t-free",
                            "status": 0,
                            "progressPercent": 18,
                            "queueReason": "UNLIMITED_SERIAL",
                            "unlimitedQueueNum": 2,
                            "unlimitedQueueTotal": 4,
                            "unlimitedQueueLimit": 10,
                        },
                        {"taskId": "t-credits", "status": 3, "progressPercent": 0},
                    ]
                },
            }
        return {
            "code": 0,
            "data": {
                "progresses": [
                    {"taskId": "t-free", "status": 3, "progressPercent": 0},
                    {"taskId": "t-credits", "status": 1, "progressPercent": 66},
                ]
            },
        }

    monkeypatch.setattr(account, "_request", fake_request)
    items = await account.progress(["t-free", "t-credits"])

    by_id = {item.task_id: item for item in items}
    assert by_id["t-free"].status == 0 and by_id["t-free"].percent == 18
    assert by_id["t-credits"].status == 1 and by_id["t-credits"].percent == 66


async def test_progress_does_not_mask_account_error_with_fake_status_3(
    monkeypatch: pytest.MonkeyPatch, two_accounts: None
) -> None:
    """一个账号查询报错时，另一账号对不属于它的任务回的假 status=3/percent=0 不能吞掉错误。"""
    from core.exceptions import UpstreamError
    from modules.model_driver.libtv import account

    async def fake_request(
        method: str, url: str, *, account: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if account == FREE:
            raise UpstreamError("9411 cookie expired")
        return {
            "code": 0,
            "data": {"progresses": [{"taskId": "t-free", "status": 3, "progressPercent": 0}]},
        }

    monkeypatch.setattr(account, "_request", fake_request)
    with pytest.raises(UpstreamError, match="9411 cookie expired"):
        await account.progress(["t-free"])

async def test_stage_uses_explicit_browser_without_reselecting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, two_accounts: None
) -> None:
    """调用方已经选过号时，execute_stage 必须沿用，不能再调 browser_for。

    每调一次选号都会推进积分池的轮转游标：一次提交里选两次，第一次选的号
    只拿去拼报错文案，实际执行落到另一个号上 —— 双账号形同虚设。
    """
    monkeypatch.setattr(libtv, "run_path", lambda _: tmp_path)

    def fail_reselect(_: Any) -> str:
        raise AssertionError("显式传入账号后不得再选号")

    monkeypatch.setattr(libtv, "browser_for", fail_reselect)
    captured: dict[str, Any] = {}
    payloads: list[dict[str, Any]] = []

    def start(*args: Any, **kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)

        def communicate(payload: bytes) -> None:
            payloads.append(json.loads(payload))

        return SimpleNamespace(communicate=communicate, returncode=1)

    monkeypatch.setattr(libtv.subprocess, "Popen", start)
    await libtv.execute_stage("a" * 32, "submit", browser=FREE)

    assert captured["env"]["JS_REVERSE_BROWSER_URL"] == FREE
    assert payloads[0]["browser"] == FREE


async def test_consecutive_new_tasks_really_alternate_credit_accounts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """双账号积分池：连续两条新任务必须真的交替（9411 → 9412）。

    旧实现 `_submit_untracked` 先 `browser_for` 选一次（只用于报错文案），
    `execute_stage` 内部再选一次、把轮转游标推进两格 → 每条任务固定
    「文案 9411、实际上传 9412」，9411 闲置（2026-12-27 生产实测）。
    """
    from infra.ai.base import Capability, GenerationRequest
    from modules.model_driver.drivers import libtv as driver_mod
    from modules.model_driver.libtv.state import ExecutorResult

    _two_credit_accounts(monkeypatch)
    holders: dict[str, dict[str, Any]] = {}
    calls: list[tuple[str, str, str | None]] = []

    async def fake_materialize(request: GenerationRequest) -> None:
        folder = tmp_path / request.request_id
        (folder / "inputs").mkdir(parents=True, exist_ok=True)
        (folder / "records").mkdir(parents=True, exist_ok=True)
        holders[request.request_id] = {
            "meta": LibTVState(
                id=request.request_id, status="uploaded", billing_mode="credits"
            )
        }

    def fake_state(path: Path) -> LibTVState:
        return holders[path.name]["meta"]

    def fake_save_state(path: Path, meta: LibTVState) -> None:
        holders[path.name]["meta"] = meta

    async def fake_execute_stage(
        run_id: str, stage: str, *, browser: str | None = None
    ) -> ExecutorResult:
        calls.append((run_id, stage, browser))
        meta = holders[run_id]["meta"]
        if stage == "upload":
            # 桥接层在第一个阶段把当时用的账号写进 run.json（账号绑定）
            meta = meta.model_copy(update={"browser_url": browser})
        elif stage == "submit":
            meta = meta.model_copy(update={"task_id": "up-" + run_id[:4]})
        holders[run_id]["meta"] = meta
        return ExecutorResult(code="OK", stage=stage)

    monkeypatch.setattr(driver_mod, "materialize", fake_materialize)
    monkeypatch.setattr(libtv, "run_path", lambda run_id: tmp_path / run_id)
    monkeypatch.setattr(libtv, "state", fake_state)
    monkeypatch.setattr(libtv, "save_state", fake_save_state)
    monkeypatch.setattr(libtv, "execute_stage", fake_execute_stage)

    results = []
    for rid in ("a" * 32, "b" * 32):
        request = GenerationRequest(
            capability=Capability.VIDEO,
            model="libtv-wan3-replacement",
            prompt="p",
            params={"billingMode": "credits"},
            request_id=rid,
        )
        results.append(await driver_mod.LibTVProvider()._submit_untracked(request))

    assert results == ["a" * 32 + ":up-aaaa", "b" * 32 + ":up-bbbb"]
    assert calls == [
        ("a" * 32, "upload", FREE),
        ("a" * 32, "submit", FREE),
        ("b" * 32, "upload", CREDITS),
        ("b" * 32, "submit", CREDITS),
    ], "连续两条新任务必须真的交替账号，同一次任务的上传/提交沿用同一个号"
