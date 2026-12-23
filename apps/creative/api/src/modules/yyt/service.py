"""柚柚兔只读数据服务：通过本机 yyt-cli 查询投放报表与任务进度。

只读边界：只调用 `api-preflight` + `api`，不调用任何写入命令；CLI 保持默认 readOnly。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from core.exceptions import BadRequest
from modules.yyt.errors import (
    YytAuthExpired,
    YytCliUnavailable,
    YytQueryFailed,
    YytQueryTimeout,
)
from modules.yyt.schema import (
    AccountOut,
    AccountsOut,
    InvestmentMetricOut,
    InvestmentOverviewOut,
    MaterialRowOut,
    MaterialsOut,
    OrgOptionOut,
    OrgOptionsOut,
    PlatformOut,
    TagGroupOut,
    TagOptionOut,
    TaskReportOut,
    TaskRowOut,
    TaskStateOut,
    TaskStatesOut,
    TaskTotalsOut,
    TaskTrendPointOut,
    TrendPointOut,
)

_CACHE_TTL_SEC = 300.0
_CLI_TIMEOUT_SEC = 60.0
_MAX_DATE_RANGE_DAYS = 90
_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_LOCK: asyncio.Lock | None = None

#: (id, 展示名, 是否已接入投放报表)
_PLATFORMS: tuple[tuple[str, str, bool], ...] = (
    ("qianchuan", "巨量千川", True),
    ("kuaishou", "快手磁力金牛", False),
    ("taobao", "淘宝", False),
    ("tiktok", "TikTok", False),
    ("adq", "腾讯 ADQ", False),
)
_PLATFORM_LABELS = {pid: label for pid, label, _ in _PLATFORMS}

#: 任务报表维度 -> (ID 字段, 名称字段, 请求里的 ID 数组字段)
_TASK_DIM_FIELDS: dict[int, tuple[str, str, str]] = {
    1: ("teamId", "teamName", "teamIds"),
    2: ("groupId", "groupName", "groupIds"),
    3: ("userId", "userName", "userIds"),
}


def _cache_lock() -> asyncio.Lock:
    global _CACHE_LOCK
    if _CACHE_LOCK is None:
        _CACHE_LOCK = asyncio.Lock()
    return _CACHE_LOCK


def clear_cache() -> None:
    _CACHE.clear()


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise BadRequest(f"{field} 需为 YYYY-MM-DD 格式") from exc


def _validate_range(start_date: str, end_date: str) -> None:
    start = _parse_date(start_date, "开始日期")
    end = _parse_date(end_date, "结束日期")
    if end < start:
        raise BadRequest("结束日期不能早于开始日期")
    if (end - start).days > _MAX_DATE_RANGE_DAYS:
        raise BadRequest(f"时间范围最多 {_MAX_DATE_RANGE_DAYS} 天")


def _validate_task_params(req_type: int, dim: int, date_type: int) -> None:
    if req_type not in (1, 2):
        raise BadRequest("任务视角只能是 1（发布的任务）或 2（被指派的任务）")
    if dim not in _TASK_DIM_FIELDS:
        raise BadRequest("统计维度只能是 1（团队）、2（小组）或 3（个人）")
    if date_type not in (1, 2):
        raise BadRequest("日期口径只能是 1（下单日期）或 2（出片日期）")


def _cli_candidates() -> list[str]:
    override = os.environ.get("YYT_CLI_BIN")
    if override:
        return [override]
    candidates: list[str] = []
    found = shutil.which("yyt-cli")
    if found:
        candidates.append(found)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        bin_dir = Path(local) / "pnpm" / "bin"
        candidates.extend([str(bin_dir / "yyt-cli.cmd"), str(bin_dir / "yyt-cli")])
    home = Path.home()
    candidates.extend(
        [
            str(home / "AppData" / "Roaming" / "npm" / "yyt-cli.cmd"),
            str(home / ".local" / "share" / "pnpm" / "yyt-cli"),
            "/usr/local/bin/yyt-cli",
        ]
    )
    return candidates


def _resolve_cli() -> list[str]:
    for candidate in _cli_candidates():
        path = Path(candidate)
        if not path.is_file():
            continue
        if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
            return [os.environ.get("COMSPEC", "cmd.exe"), "/c", str(path)]
        return [str(path)]
    raise YytCliUnavailable()


def _raise_cli_error(stdout: str, stderr: str) -> None:
    message = ""
    request_id = ""
    raw = stderr.strip() or stdout.strip()
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            message = raw[:400]
        else:
            err = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(err, dict):
                message = str(err.get("message") or "")
                request_id = str(err.get("requestId") or "")
        lowered = message.lower()
        if any(token in lowered for token in ("login", "登录", "授权", "session", "token")):
            raise YytAuthExpired(details={"requestId": request_id})
        raise YytQueryFailed(message or "柚柚兔查询失败", details={"requestId": request_id})
    raise YytQueryFailed(details={"requestId": request_id})


async def _run_cli(args: list[str], payload: dict[str, Any]) -> dict[str, Any]:
    cmd = [*_resolve_cli(), *args]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise YytCliUnavailable(f"无法启动 yyt-cli：{exc}") from exc
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(json.dumps(payload, ensure_ascii=False).encode("utf-8")),
            timeout=_CLI_TIMEOUT_SEC,
        )
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise YytQueryTimeout() from exc
    stdout = stdout_b.decode("utf-8", errors="replace").strip()
    stderr = stderr_b.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0 or not stdout:
        _raise_cli_error(stdout, stderr)
    try:
        parsed = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise YytQueryFailed("柚柚兔返回了无法解析的结果") from exc
    if not isinstance(parsed, dict):
        raise YytQueryFailed("柚柚兔返回了无法解析的结果")
    return parsed


def _unwrap(raw: dict[str, Any]) -> Any:
    request_id = str(raw.get("requestId") or "")
    if raw.get("businessError"):
        raise YytQueryFailed(
            str(raw.get("msg") or "柚柚兔查询失败"), details={"requestId": request_id}
        )
    status = raw.get("status")
    if status not in (None, 200, 201, "200", "201"):
        raise YytQueryFailed(
            str(raw.get("msg") or "柚柚兔查询失败"), details={"requestId": request_id}
        )
    data = raw.get("data")
    if isinstance(data, dict) and "data" in data and "code" in data:
        code = data.get("code")
        if code not in (200, 201, "200", "201"):
            raise YytQueryFailed(
                str(data.get("msg") or "柚柚兔查询失败"), details={"requestId": request_id}
            )
        return data.get("data")
    return data


async def _query(
    path: str,
    method: str,
    *,
    query: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    refresh: bool = False,
) -> Any:
    payload: dict[str, Any] = {"method": method, "path": path, "responseMode": "full"}
    if query is not None:
        payload["query"] = query
    if body is not None:
        payload["body"] = body
    key = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    if not refresh:
        cached = _CACHE.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    async with _cache_lock():
        if not refresh:
            cached = _CACHE.get(key)
            if cached and cached[0] > time.monotonic():
                return cached[1]
        preflight = await _run_cli(["api-preflight", "--stdin"], payload)
        reason = preflight.get("reasonCode") or preflight.get("status")
        if reason != "READY_FOR_API":
            raise YytQueryFailed(
                f"柚柚兔查询预检未通过：{reason or '未知原因'}",
                details={"preflight": preflight},
            )
        raw = await _run_cli(["api", "--stdin"], payload)
        data = _unwrap(raw)
        _CACHE[key] = (time.monotonic() + _CACHE_TTL_SEC, data)
        return data


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int:
    number = _to_float(value)
    return int(number) if number is not None else 0


async def _fetch_accounts(platform: str, keyword: str, page: int, page_size: int) -> AccountsOut:
    if platform == "qianchuan":
        data = (
            await _query(
                "/p/l/user/qianchuanAdvert/getAdvertReportList",
                "POST",
                body={"searchAdvert": keyword, "page": page, "pageSize": page_size},
            )
            or {}
        )
        items = [
            AccountOut(
                id=str(row.get("advert_id")),
                name=str(row.get("advert_name") or row.get("advert_id") or ""),
            )
            for row in (data.get("list") or [])
            if row.get("advert_id")
        ]
        return AccountsOut(
            items=items, total=_to_int(data.get("total")), page=page, page_size=page_size
        )
    if platform == "kuaishou":
        data = (
            await _query(
                "/home/kuaishouAdvertAccount/getAdvertAccount",
                "GET",
                query={"page": page, "pageSize": page_size},
            )
            or {}
        )
        rows = list(data.get("list") or [])
        total = _to_int(data.get("total"))
        items = [
            AccountOut(
                id=str(row.get("advertiser_id") or ""),
                name=str(row.get("advertiser_name") or row.get("advertiser_id") or ""),
            )
            for row in rows
            if row.get("advertiser_id")
        ]
        if keyword:
            items = [a for a in items if keyword in a.name or keyword in a.id]
            total = len(items)
        return AccountsOut(items=items, total=total, page=page, page_size=page_size)
    if platform == "taobao":
        data = (
            await _query(
                "/p/l/user/taobao/getAccountList",
                "POST",
                body={"page": page, "pageSize": page_size},
            )
            or {}
        )
        rows = list(data.get("list") or [])
        total = _to_int(data.get("total"))
        items = [
            AccountOut(
                id=str(row.get("advertiser_id") or row.get("taobao_user_id") or ""),
                name=str(
                    row.get("advertiser_name")
                    or row.get("taobao_user_nick")
                    or row.get("taobao_user_id")
                    or ""
                ),
            )
            for row in rows
            if row.get("advertiser_id") or row.get("taobao_user_id")
        ]
        if keyword:
            items = [a for a in items if keyword in a.name or keyword in a.id]
            total = len(items)
        return AccountsOut(items=items, total=total, page=page, page_size=page_size)
    if platform == "tiktok":
        data = (
            await _query(
                "/p/l/user/TKAccount/getAccountAll",
                "POST",
                body={"page": page, "pageSize": page_size, "searchAdvert": keyword},
            )
            or {}
        )
        items = [
            AccountOut(
                id=str(row.get("advertiser_id") or row.get("account_id") or ""),
                name=str(row.get("advertiser_name") or row.get("advertiser_id") or ""),
            )
            for row in (data.get("list") or [])
            if row.get("advertiser_id")
        ]
        return AccountsOut(
            items=items, total=_to_int(data.get("total")), page=page, page_size=page_size
        )
    if platform == "adq":
        data = (
            await _query(
                "/p/l/user/adqMerchantAccount/getAdvertList",
                "POST",
                body={"page": page, "pageSize": page_size, "searchAdvert": keyword},
            )
            or {}
        )
        items = [
            AccountOut(
                id=str(row.get("advert_id") or ""),
                name=str(row.get("advert_name") or row.get("advert_id") or ""),
            )
            for row in (data.get("list") or [])
            if row.get("advert_id")
        ]
        return AccountsOut(
            items=items, total=_to_int(data.get("total")), page=page, page_size=page_size
        )
    raise BadRequest("未知的平台")


async def list_accounts(
    platform: str, keyword: str = "", page: int = 1, page_size: int = 20
) -> AccountsOut:
    return await _fetch_accounts(platform, keyword.strip(), page, page_size)


async def list_platforms() -> list[PlatformOut]:
    results = await asyncio.gather(
        *(list_accounts(pid, "", 1, 1) for pid, _, _ in _PLATFORMS), return_exceptions=True
    )
    out: list[PlatformOut] = []
    for (pid, label, supported), result in zip(_PLATFORMS, results, strict=True):
        if isinstance(result, BaseException):
            out.append(
                PlatformOut(
                    id=pid, label=label, account_count=0, report_supported=supported, ok=False
                )
            )
        else:
            out.append(
                PlatformOut(
                    id=pid,
                    label=label,
                    account_count=result.total,
                    report_supported=supported,
                    ok=True,
                )
            )
    return out


def _metric_cards(report_sum: dict[str, Any]) -> list[InvestmentMetricOut]:
    def card(key: str, label: str, unit: str) -> InvestmentMetricOut:
        block = report_sum.get(key) or {}
        if not isinstance(block, dict):
            block = {}
        return InvestmentMetricOut(
            key=key,
            label=label,
            unit=unit,
            now=_to_float(block.get("now")),
            last_week=_to_float(block.get("last_week")),
            rate=_to_float(block.get("rate")),
        )

    return [
        card("stat_cost", "消耗", "元"),
        card("pay_order_amount", "成交金额", "元"),
        card("pay_order_count", "成交订单数", "单"),
        card("roi", "订单 ROI", "倍"),
    ]


def _pick_trend(chart_rows: list[Any], report_sum: dict[str, Any]) -> list[TrendPointOut]:
    rows = [row for row in chart_rows if isinstance(row, dict)]
    if not rows:
        return []
    target_cost = _to_float((report_sum.get("stat_cost") or {}).get("now"))
    target_gmv = _to_float((report_sum.get("pay_order_amount") or {}).get("now"))

    def series_sum(row: dict[str, Any], key: str) -> float:
        chart = row.get("chartData") or {}
        return sum(_to_float(p.get("num")) or 0.0 for p in (chart.get(key) or []))

    chosen: dict[str, Any] | None = None
    if target_cost is not None and target_gmv is not None:
        for row in rows:
            if (
                abs(series_sum(row, "stat_cost") - target_cost) < 0.5
                and abs(series_sum(row, "pay_order_amount") - target_gmv) < 0.5
            ):
                chosen = row
                break
    if chosen is None:
        chosen = max(rows, key=lambda r: series_sum(r, "stat_cost"))
    chart = chosen.get("chartData") or {}
    by_date: dict[str, dict[str, float]] = {}

    def collect(key: str) -> None:
        for point in chart.get(key) or []:
            day = str(point.get("date") or "")
            value = _to_float(point.get("num"))
            if not day or value is None:
                continue
            bucket = by_date.setdefault(
                day, {"stat_cost": 0.0, "pay_order_amount": 0.0, "pay_order_count": 0.0, "roi": 0.0}
            )
            bucket[key] = value

    collect("stat_cost")
    collect("pay_order_amount")
    collect("pay_order_count")
    collect("roi")
    points: list[TrendPointOut] = []
    for day in sorted(by_date):
        bucket = by_date[day]
        roi = bucket["roi"] or (
            bucket["pay_order_amount"] / bucket["stat_cost"] if bucket["stat_cost"] > 0 else None
        )
        points.append(
            TrendPointOut(
                date=day,
                stat_cost=bucket["stat_cost"],
                pay_order_amount=bucket["pay_order_amount"],
                pay_order_count=bucket["pay_order_count"],
                roi=roi,
            )
        )
    return points


async def get_investment_overview(
    *,
    start_date: str,
    end_date: str,
    platform: str = "qianchuan",
    advertiser_id: str | None = None,
    advertiser_name: str | None = None,
    refresh: bool = False,
) -> InvestmentOverviewOut:
    _validate_range(start_date, end_date)
    if platform != "qianchuan":
        label = _PLATFORM_LABELS.get(platform, platform)
        raise BadRequest(f"{label} 的投放报表暂未接入")
    body: dict[str, Any] = {
        "platformType": "qianchuan",
        "startTime": start_date,
        "endTime": end_date,
        "topNum": 10,
    }
    if advertiser_id:
        body["advertiserId"] = [advertiser_id]
    data = (
        await _query(
            "/p/l/user/qianchuanAllReport/getQianchuanData", "POST", body=body, refresh=refresh
        )
        or {}
    )
    report_sum = data.get("reportSum") or {}
    metrics = _metric_cards(report_sum)
    trend = _pick_trend(data.get("reportChart") or [], report_sum)
    has_data = any((m.now or 0) > 0 for m in metrics)
    return InvestmentOverviewOut(
        platform="qianchuan",
        platform_label="巨量千川",
        advertiser_id=advertiser_id or None,
        advertiser_name=advertiser_name or None,
        start_date=start_date,
        end_date=end_date,
        metrics=metrics,
        trend=trend,
        latest_time=data.get("latest_time") or None,
        has_data=has_data,
    )


async def get_task_report(
    *, req_type: int, dim: int, date_type: int, start_date: str, end_date: str
) -> TaskReportOut:
    _validate_task_params(req_type, dim, date_type)
    _validate_range(start_date, end_date)
    body = {
        "reqType": req_type,
        "type": dim,
        "dateType": date_type,
        "startDate": start_date,
        "endDate": end_date,
    }
    data = await _query("/j/task/report/get/report/data", "POST", body=body) or {}
    id_key, name_key, _ = _TASK_DIM_FIELDS[dim]
    rows: list[TaskRowOut] = []
    totals = TaskTotalsOut()
    for item in data.get("taskReportTotalVos") or []:
        row_id = item.get(id_key)
        if row_id is None:
            continue
        row = TaskRowOut(
            id=str(row_id),
            name=str(item.get(name_key) or "未命名"),
            task_num=_to_int(item.get("taskNum")),
            order_num=_to_int(item.get("orderNum")),
            out_num=_to_int(item.get("outNum")),
            pending_num=_to_int(item.get("pendingNum")),
            finish_num=_to_int(item.get("finishNum")),
        )
        rows.append(row)
        totals.task_num += row.task_num
        totals.order_num += row.order_num
        totals.out_num += row.out_num
        totals.pending_num += row.pending_num
        totals.finish_num += row.finish_num
    totals.dimension_count = len(rows)
    daily: dict[str, TaskTrendPointOut] = {}
    for group in data.get("groupReportDateVos") or []:
        for item in group.get("taskReportVos") or []:
            day = str(item.get("reportTime") or "")
            if not day:
                continue
            point = daily.get(day)
            if point is None:
                point = TaskTrendPointOut(date=day)
                daily[day] = point
            point.task_num += _to_int(item.get("taskNum"))
            point.order_num += _to_int(item.get("orderNum"))
            point.out_num += _to_int(item.get("outNum"))
            point.pending_num += _to_int(item.get("pendingNum"))
            point.finish_num += _to_int(item.get("finishNum"))
    trend = [daily[day] for day in sorted(daily)]
    has_data = totals.task_num > 0 or totals.order_num > 0 or totals.out_num > 0
    return TaskReportOut(
        req_type=req_type,
        type=dim,
        date_type=date_type,
        start_date=start_date,
        end_date=end_date,
        totals=totals,
        rows=rows,
        trend=trend,
        has_data=has_data,
    )


async def get_task_states(
    *,
    req_type: int,
    dim: int,
    date_type: int,
    start_date: str,
    end_date: str,
    dimension_id: str,
) -> TaskStatesOut:
    _validate_task_params(req_type, dim, date_type)
    _validate_range(start_date, end_date)
    _, _, body_key = _TASK_DIM_FIELDS[dim]
    try:
        dim_int = int(dimension_id)
    except ValueError as exc:
        raise BadRequest("维度 ID 不合法") from exc
    body = {
        "reqType": req_type,
        "type": dim,
        "dateType": date_type,
        "startDate": start_date,
        "endDate": end_date,
        body_key: [dim_int],
    }
    data = await _query("/j/task/report/get/video/state/data", "POST", body=body)
    items: list[TaskStateOut] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        items.append(
            TaskStateOut(
                state_title=str(item.get("stateTitle") or "未命名状态"),
                video_num=_to_int(item.get("videoNum")),
                percentage=_to_float(item.get("percentage")),
                background_color=item.get("backgroundColor") or None,
                font_color=item.get("fontColor") or None,
            )
        )
    return TaskStatesOut(items=items)


_MATERIAL_DIMENSIONS: tuple[int, ...] = (1, 2, 3)
_MATERIAL_SORT_FIELDS: tuple[str, ...] = (
    "stat_cost",
    "pay_order_amount",
    "roi",
    "pay_order_count",
)
_STATIC_PREFIX_TTL_SEC = 3600.0
_STATIC_PREFIX: dict[str, tuple[float, str]] = {}


async def get_org_options() -> OrgOptionsOut:
    """团队 / 小组 / 成员筛选项（素材下钻用）。"""
    data = await _query("/home/Videos/getTeamGroupUsers", "POST", body={}) or {}

    def options(key: str) -> list[OrgOptionOut]:
        out: list[OrgOptionOut] = []
        for item in data.get(key) or []:
            if not isinstance(item, dict) or item.get("id") is None:
                continue
            if key == "user" and item.get("is_del") == 1:
                continue
            name = str(item.get("name") or "").strip() or str(item.get("id"))
            out.append(OrgOptionOut(id=str(item.get("id")), name=name))
        return out

    return OrgOptionsOut(teams=options("team"), groups=options("group"), users=options("user"))


async def _asset_prefix(sample_path: str) -> str | None:
    """用第一条相对资源路径换取静态资源前缀；失败不影响列表返回。"""
    cached = _STATIC_PREFIX.get("default")
    if cached and cached[0] > time.monotonic():
        return cached[1]
    try:
        result = await _run_cli(["resolve-static-url", "--stdin"], {"filePath": sample_path})
    except (YytCliUnavailable, YytAuthExpired, YytQueryFailed, YytQueryTimeout):
        return None
    url = str(result.get("url") or "")
    if url.endswith(sample_path):
        prefix = url[: -len(sample_path)]
    elif url.endswith("/"):
        prefix = url
    else:
        return None
    _STATIC_PREFIX["default"] = (time.monotonic() + _STATIC_PREFIX_TTL_SEC, prefix)
    return prefix


def _material_row(item: dict[str, Any]) -> MaterialRowOut | None:
    info = item.get("video_info")
    if not isinstance(info, dict):
        info = {}
    video_id = item.get("video_id") or info.get("id")
    if video_id is None:
        return None
    cate_keys = ("cate_1_name", "cate_2_name", "cate_3_name")
    category = " / ".join(
        text for text in (str(info.get(key) or "").strip() for key in cate_keys) if text
    )
    tags = [
        str(tag.get("tag_title")).strip()
        for tag in (info.get("public_labels") or [])
        if isinstance(tag, dict) and str(tag.get("tag_title") or "").strip()
    ]
    audit_raw = info.get("latest_audit_reason")
    if isinstance(audit_raw, list):
        audit_reason = "；".join(str(part) for part in audit_raw if part)
    else:
        audit_reason = str(audit_raw or "").strip()
    status_raw = info.get("latest_launch_status")
    launch_status = _to_int(status_raw) if status_raw is not None else None
    material_ids = [
        part.strip() for part in str(item.get("material_ids") or "").split(",") if part.strip()
    ]
    cover_path = str(info.get("cover_url") or "")
    relative_cover = (
        cover_path if cover_path and not cover_path.startswith(("http://", "https://")) else ""
    )
    video_raw = str(info.get("trans_file_url") or info.get("file_url") or "")
    relative_video = (
        video_raw if video_raw and not video_raw.startswith(("http://", "https://")) else ""
    )
    return MaterialRowOut(
        video_id=str(video_id),
        file_name=str(info.get("file_name") or f"素材 {video_id}"),
        cover_path=relative_cover,
        video_path=relative_video,
        link_url=str(info.get("link_url") or "") or None,
        category=category,
        tags=tags,
        team_name=str(item.get("team_name") or ""),
        group_name=str(item.get("group_name") or ""),
        author_name=str(item.get("real_name") or ""),
        material_ids=material_ids,
        stat_cost=_to_float(item.get("stat_cost")) or 0.0,
        pay_order_amount=_to_float(item.get("pay_order_amount")) or 0.0,
        pay_order_count=_to_int(item.get("pay_order_count")),
        roi=_to_float(item.get("roi")),
        show_count=_to_int(item.get("show_cnt")),
        click_count=_to_int(item.get("click_cnt")),
        click_rate=_to_float(item.get("click_rate")),
        convert_count=_to_int(item.get("convert_cnt")),
        convert_rate=_to_float(item.get("convert_rate")),
        convert_cost=_to_float(item.get("convert_cost")),
        pay_order_cost=_to_float(item.get("pay_order_cost")),
        total_play=_to_int(item.get("total_play")),
        play_over_rate=_to_float(item.get("play_over_rate")),
        like_count=_to_int(item.get("dy_like")),
        comment_count=_to_int(item.get("dy_comment")),
        launch_status=launch_status,
        launch_status_text=str(info.get("latest_launch_status_text") or ""),
        audit_reason=audit_reason,
        create_time=str(info.get("create_time") or ""),
    )


async def get_material_tags(refresh: bool = False) -> list[TagGroupOut]:
    """公共标签组及标签（素材明细筛选用）。"""
    data = await _query("/p/l/user/tagCommon/getPubTagList", "GET", refresh=refresh) or []
    groups: list[TagGroupOut] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        tags = [
            TagOptionOut(
                id=str(child.get("id")),
                name=str(child.get("name") or child.get("id")),
            )
            for child in (item.get("child") or [])
            if isinstance(child, dict) and child.get("id") is not None
        ]
        groups.append(
            TagGroupOut(
                id=str(item.get("id")),
                name=str(item.get("name") or item.get("id")),
                tags=tags,
            )
        )
    return groups


async def get_materials(
    *,
    author_type: int,
    author_id: str,
    start_date: str,
    end_date: str,
    sort: str = "stat_cost",
    public_tag: str | None = None,
    page: int = 1,
    page_size: int = 20,
    refresh: bool = False,
) -> MaterialsOut:
    """按团队 / 小组 / 成员下钻到每个投放素材的期间表现（分页）。"""
    if author_type not in _MATERIAL_DIMENSIONS:
        raise BadRequest("统计维度只能是 1（团队）、2（小组）或 3（成员）")
    _validate_range(start_date, end_date)
    if sort not in _MATERIAL_SORT_FIELDS:
        raise BadRequest("排序字段不支持")
    if page < 1 or page_size < 1 or page_size > 100:
        raise BadRequest("分页参数不合法")
    try:
        dim_int = int(author_id)
    except ValueError as exc:
        raise BadRequest("维度 ID 不合法") from exc
    tag_ids: list[int] = []
    if public_tag:
        try:
            tag_ids = [int(part) for part in public_tag.split(",") if part.strip()]
        except ValueError as exc:
            raise BadRequest("标签 ID 不合法") from exc
    body: dict[str, Any] = {
        "dataType": 1,
        "authorType": author_type,
        "authorIds": [dim_int],
        "startStatDate": start_date,
        "endStatDate": end_date,
        "page": page,
        "pageSize": page_size,
        "orderByField": sort,
        "sort": "desc",
    }
    if tag_ids:
        body["publicTags"] = tag_ids
    data = (
        await _query("/p/l/user/qcProduce/getProduceVideo", "POST", body=body, refresh=refresh)
        or {}
    )
    raw_rows = [row for row in (data.get("list") or []) if isinstance(row, dict)]
    rows: list[MaterialRowOut] = []
    for row in raw_rows:
        mapped = _material_row(row)
        if mapped is not None:
            rows.append(mapped)
    total = _to_int(data.get("total"))
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0
    return MaterialsOut(
        start_date=start_date,
        end_date=end_date,
        author_type=author_type,
        author_id=str(author_id),
        sort=sort,
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
        rows=rows,
        has_data=total > 0 or bool(rows),
    )


_ASSET_PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
_COVER_MEDIA_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_VIDEO_MEDIA_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}
_COVER_MAX_BYTES = 8 * 1024 * 1024


def _clean_asset_path(path: str, media_types: dict[str, str]) -> tuple[str, str]:
    clean = path.strip().lstrip("/")
    suffix = Path(clean).suffix.lower()
    if (
        not clean
        or ".." in clean.split("/")
        or not _ASSET_PATH_RE.match(clean)
        or suffix not in media_types
    ):
        raise BadRequest("资源路径不合法")
    return clean, media_types[suffix]


async def fetch_material_cover(path: str) -> tuple[bytes, str]:
    """服务端代取素材封面字节：浏览器只需访问本服务，不直连柚柚兔静态域名。"""
    clean, media_type = _clean_asset_path(path, _COVER_MEDIA_TYPES)
    prefix = await _asset_prefix(clean)
    if not prefix:
        raise YytQueryFailed("封面地址暂不可用")
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(prefix + clean)
    except httpx.HTTPError as exc:
        raise YytQueryFailed("封面加载失败") from exc
    body = resp.content
    if resp.status_code != 200 or not body or len(body) > _COVER_MAX_BYTES:
        raise YytQueryFailed("封面加载失败")
    return body, media_type


async def open_material_video(
    path: str, range_header: str | None
) -> tuple[httpx.AsyncClient, httpx.Response]:
    """打开素材视频的上游流（Range 透传），由路由层转成 StreamingResponse。"""
    clean, _ = _clean_asset_path(path, _VIDEO_MEDIA_TYPES)
    prefix = await _asset_prefix(clean)
    if not prefix:
        raise YytQueryFailed("视频地址暂不可用")
    client = httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=120.0), follow_redirects=True)
    headers = {"Range": range_header} if range_header else {}
    try:
        request = client.build_request("GET", prefix + clean, headers=headers)
        resp = await client.send(request, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise YytQueryFailed("视频加载失败") from exc
    if resp.status_code not in (200, 206):
        await resp.aclose()
        await client.aclose()
        raise YytQueryFailed("视频加载失败")
    return client, resp
