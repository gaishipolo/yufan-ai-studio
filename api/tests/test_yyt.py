"""柚柚兔只读数据模块：口径映射、聚合、错误处理与接口返回。"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from core.exceptions import BadRequest
from modules.yyt import service
from modules.yyt.errors import YytAuthExpired, YytQueryFailed
from modules.yyt.schema import (
    AccountOut,
    AccountsOut,
    InvestmentMetricOut,
    InvestmentOverviewOut,
    PlatformOut,
    TaskReportOut,
    TaskRowOut,
    TaskTotalsOut,
    TaskTrendPointOut,
)


def _market_data() -> dict[str, Any]:
    return {
        "latest_time": "2026-12-22 10:18:39",
        "reportSum": {
            "stat_cost": {"now": "1500", "last_week": "1900", "rate": "0.79"},
            "pay_order_amount": {"now": "3000", "last_week": "4200", "rate": "0.71"},
            "pay_order_count": {"now": "20", "last_week": "25", "rate": "0.80"},
            "roi": {"now": "2.0", "last_week": "2.2", "rate": "0.91"},
        },
        "reportChart": [
            {
                "team_name": "管理组",
                "chartData": {
                    "stat_cost": [
                        {"date": "2026-12-15", "num": "100"},
                        {"date": "2026-12-16", "num": "50"},
                    ],
                    "pay_order_amount": [
                        {"date": "2026-12-15", "num": "200"},
                        {"date": "2026-12-16", "num": "100"},
                    ],
                    "pay_order_count": [{"date": "2026-12-15", "num": "2"}],
                    "roi": [{"date": "2026-12-15", "num": "2.0"}],
                },
            },
            {
                "team_name": "运营组",
                "chartData": {
                    "stat_cost": [
                        {"date": "2026-12-15", "num": "1000"},
                        {"date": "2026-12-16", "num": "500"},
                    ],
                    "pay_order_amount": [
                        {"date": "2026-12-15", "num": "2000"},
                        {"date": "2026-12-16", "num": "1000"},
                    ],
                    "pay_order_count": [{"date": "2026-12-15", "num": "20"}],
                    "roi": [{"date": "2026-12-15", "num": "2.0"}],
                },
            },
        ],
    }


async def test_overview_picks_series_matching_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None, bool]] = []

    async def fake_query(
        path: str,
        method: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        refresh: bool = False,
    ) -> Any:
        del query
        calls.append((path, method, body, refresh))
        return _market_data()

    monkeypatch.setattr(service, "_query", fake_query)
    out = await service.get_investment_overview(
        start_date="2026-12-15",
        end_date="2026-12-16",
        advertiser_id="123",
        advertiser_name="测试账户",
        refresh=True,
    )
    assert out.latest_time == "2026-12-22 10:18:39"
    assert [m.key for m in out.metrics] == [
        "stat_cost",
        "pay_order_amount",
        "pay_order_count",
        "roi",
    ]
    assert out.metrics[0].now == 1500.0 and out.metrics[0].rate == 0.79
    # 选到与大盘汇总一致的运营组序列，而不是管理组
    assert [p.stat_cost for p in out.trend] == [1000.0, 500.0]
    assert out.trend[0].roi == 2.0
    assert out.trend[1].roi == 2.0  # 当日未返回 roi 时按 成交金额/消耗 推导
    assert out.has_data is True
    path, method, body, refresh = calls[0]
    assert path == "/p/l/user/qianchuanAllReport/getQianchuanData"
    assert method == "POST" and refresh is True
    assert body is not None and body["advertiserId"] == ["123"]
    assert body["startTime"] == "2026-12-15" and body["endTime"] == "2026-12-16"


async def test_overview_validates_params() -> None:
    with pytest.raises(BadRequest):
        await service.get_investment_overview(start_date="2026-12-16", end_date="2026-12-15")
    with pytest.raises(BadRequest):
        await service.get_investment_overview(start_date="2026-01-01", end_date="2026-06-01")
    with pytest.raises(BadRequest):
        await service.get_investment_overview(
            start_date="2026-12-15", end_date="2026-12-21", platform="kuaishou"
        )


async def test_task_report_and_states(monkeypatch: pytest.MonkeyPatch) -> None:
    bodies: list[dict[str, Any]] = []

    async def fake_query(
        path: str,
        method: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        refresh: bool = False,
    ) -> Any:
        del query, refresh
        assert method == "POST"
        assert body is not None
        bodies.append(body)
        if path == "/j/task/report/get/report/data":
            return {
                "taskReportTotalVos": [
                    {
                        "teamId": 67,
                        "teamName": "管理组",
                        "taskNum": 1,
                        "orderNum": 9,
                        "outNum": 0,
                        "pendingNum": 1,
                        "finishNum": 0,
                    },
                    {
                        "teamId": 58,
                        "teamName": "雨范团队",
                        "taskNum": 0,
                        "orderNum": 0,
                        "outNum": 0,
                        "pendingNum": 0,
                        "finishNum": 0,
                    },
                    {"teamName": "缺少 ID 的行", "taskNum": 5},
                ],
                "groupReportDateVos": [
                    {
                        "teamId": 67,
                        "taskReportVos": [
                            {
                                "reportTime": "2026-03-26",
                                "taskNum": 1,
                                "orderNum": 9,
                                "outNum": 0,
                                "pendingNum": 1,
                                "finishNum": 0,
                            }
                        ],
                    }
                ],
            }
        return [
            {
                "stateTitle": "待审核",
                "videoNum": 4,
                "percentage": 40.0,
                "backgroundColor": "#fff",
                "fontColor": "#000",
            }
        ]

    monkeypatch.setattr(service, "_query", fake_query)
    report = await service.get_task_report(
        req_type=1, dim=1, date_type=1, start_date="2026-01-01", end_date="2026-03-31"
    )
    assert report.totals.task_num == 1
    assert report.totals.dimension_count == 2
    assert [r.name for r in report.rows] == ["管理组", "雨范团队"]
    assert report.trend[0].date == "2026-03-26" and report.trend[0].order_num == 9
    assert report.has_data is True
    assert bodies[0]["reqType"] == 1 and bodies[0]["type"] == 1

    states = await service.get_task_states(
        req_type=1,
        dim=1,
        date_type=1,
        start_date="2026-01-01",
        end_date="2026-03-31",
        dimension_id="67",
    )
    assert states.items[0].state_title == "待审核"
    assert states.items[0].video_num == 4 and states.items[0].percentage == 40.0
    assert bodies[-1]["teamIds"] == [67]

    with pytest.raises(BadRequest):
        await service.get_task_states(
            req_type=1,
            dim=2,
            date_type=1,
            start_date="2026-01-01",
            end_date="2026-03-31",
            dimension_id="abc",
        )


async def test_list_accounts_and_platforms(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_query(
        path: str,
        method: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        refresh: bool = False,
    ) -> Any:
        del method, query, refresh
        if path == "/p/l/user/qianchuanAdvert/getAdvertReportList":
            assert body is not None and body["searchAdvert"] in ("", "雨范")
            return {"total": 119, "list": [{"advert_id": "1", "advert_name": "雨范官方旗舰店"}]}
        if path == "/home/kuaishouAdvertAccount/getAdvertAccount":
            return {
                "total": 3,
                "list": [
                    {"advertiser_id": "32350198", "advertiser_name": "雨范美体内衣专卖店"},
                    {"advertiser_id": "29404225", "advertiser_name": "雨范内衣专业调整"},
                ],
            }
        if path == "/p/l/user/taobao/getAccountList":
            return {
                "total": 1,
                "list": [{"taobao_user_id": "2933862850", "taobao_user_nick": "雨范内衣旗舰店"}],
            }
        if path == "/p/l/user/TKAccount/getAccountAll":
            return {"total": 0, "list": []}
        if path == "/p/l/user/adqMerchantAccount/getAdvertList":
            return {"total": 0, "list": []}
        raise AssertionError(path)

    monkeypatch.setattr(service, "_query", fake_query)
    page = await service.list_accounts("qianchuan", " 雨范 ", 1, 20)
    assert page.total == 119
    assert page.items[0].id == "1" and page.items[0].name == "雨范官方旗舰店"

    filtered = await service.list_accounts("kuaishou", "调整", 1, 20)
    assert filtered.total == 1 and filtered.items[0].id == "29404225"

    taobao = await service.list_accounts("taobao", "", 1, 20)
    assert taobao.items[0].id == "2933862850" and taobao.items[0].name == "雨范内衣旗舰店"

    platforms = await service.list_platforms()
    by_id = {p.id: p for p in platforms}
    assert by_id["qianchuan"].account_count == 119 and by_id["qianchuan"].report_supported
    assert by_id["kuaishou"].account_count == 3 and not by_id["kuaishou"].report_supported
    assert by_id["tiktok"].ok and by_id["tiktok"].account_count == 0

    with pytest.raises(BadRequest):
        await service.list_accounts("unknown", "", 1, 20)


def test_unwrap_and_cli_error_mapping() -> None:
    data = service._unwrap(
        {"status": 200, "data": {"code": 200, "msg": "success", "data": {"hello": 1}}}
    )
    assert data == {"hello": 1}
    with pytest.raises(YytQueryFailed) as nested:
        service._unwrap({"status": 200, "data": {"code": 400, "msg": "平台异常", "data": None}})
    assert nested.value.details == {"requestId": ""}

    with pytest.raises(YytQueryFailed) as business:
        service._unwrap(
            {"status": 200, "businessError": True, "msg": "时间区域最多为90天", "requestId": "rid-1"}
        )
    assert business.value.details == {"requestId": "rid-1"}

    with pytest.raises(YytAuthExpired):
        service._raise_cli_error(
            "", '{"ok":false,"error":{"message":"session_expired","requestId":"r"}}'
        )
    with pytest.raises(YytQueryFailed) as failed:
        service._raise_cli_error("", '{"ok":false,"error":{"message":"boom","requestId":"r2"}}')
    assert failed.value.details == {"requestId": "r2"}


def _overview_stub() -> InvestmentOverviewOut:
    return InvestmentOverviewOut(
        platform="qianchuan",
        platform_label="巨量千川",
        advertiser_id="123",
        advertiser_name="测试账户",
        start_date="2026-12-15",
        end_date="2026-12-21",
        metrics=[
            InvestmentMetricOut(
                key="stat_cost", label="消耗", unit="元", now=1500.0, last_week=1900.0, rate=0.79
            )
        ],
        trend=[],
        latest_time="2026-12-22 10:18:39",
        has_data=True,
    )


def test_routes_return_read_only_data(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_platforms() -> list[PlatformOut]:
        return [
            PlatformOut(id="qianchuan", label="巨量千川", account_count=197, report_supported=True)
        ]

    async def fake_accounts(
        platform: str, keyword: str = "", page: int = 1, page_size: int = 20
    ) -> AccountsOut:
        assert platform == "qianchuan" and keyword == "雨范"
        return AccountsOut(
            items=[AccountOut(id="1", name="雨范")], total=1, page=page, page_size=page_size
        )

    async def fake_overview(**kwargs: Any) -> InvestmentOverviewOut:
        assert kwargs["start_date"] == "2026-12-15" and kwargs["end_date"] == "2026-12-21"
        assert kwargs["advertiser_id"] == "123"
        return _overview_stub()

    async def fake_task_report(**kwargs: Any) -> TaskReportOut:
        assert kwargs["req_type"] == 2 and kwargs["dim"] == 3 and kwargs["date_type"] == 2
        return TaskReportOut(
            req_type=2,
            type=3,
            date_type=2,
            start_date="2026-12-01",
            end_date="2026-12-21",
            totals=TaskTotalsOut(task_num=1, pending_num=1, dimension_count=1),
            rows=[TaskRowOut(id="3622", name="王志伟", task_num=1, pending_num=1)],
            trend=[TaskTrendPointOut(date="2026-12-01", task_num=1)],
            has_data=True,
        )

    monkeypatch.setattr(service, "list_platforms", fake_platforms)
    monkeypatch.setattr(service, "list_accounts", fake_accounts)
    monkeypatch.setattr(service, "get_investment_overview", fake_overview)
    monkeypatch.setattr(service, "get_task_report", fake_task_report)

    platforms = client.get(api + "/yyt/platforms")
    assert platforms.status_code == 200, platforms.text
    body = platforms.json()["data"]
    assert body[0]["id"] == "qianchuan" and body[0]["accountCount"] == 197
    assert body[0]["reportSupported"] is True

    accounts = client.get(
        api + "/yyt/accounts", params={"platform": "qianchuan", "keyword": "雨范", "pageSize": 5}
    )
    assert accounts.status_code == 200, accounts.text
    page = accounts.json()["data"]
    assert page["items"][0]["name"] == "雨范" and page["pageSize"] == 5

    overview = client.get(
        api + "/yyt/reports/investment",
        params={
            "startDate": "2026-12-15",
            "endDate": "2026-12-21",
            "advertiserId": "123",
            "advertiserName": "测试账户",
        },
    )
    assert overview.status_code == 200, overview.text
    ov = overview.json()["data"]
    assert ov["metrics"][0]["now"] == 1500.0 and ov["platformLabel"] == "巨量千川"
    assert ov["advertiserName"] == "测试账户"

    report = client.get(
        api + "/yyt/tasks/report",
        params={
            "reqType": 2,
            "type": 3,
            "dateType": 2,
            "startDate": "2026-12-01",
            "endDate": "2026-12-21",
        },
    )
    assert report.status_code == 200, report.text
    tr = report.json()["data"]
    assert tr["totals"]["taskNum"] == 1 and tr["rows"][0]["name"] == "王志伟"
    assert tr["trend"][0]["date"] == "2026-12-01"
