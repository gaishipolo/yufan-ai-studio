"""LibTV 专属端点：额度 / 排队位次 / 消费明细。

## 为什么端点长在供应商侧

这三条只读接口把「浏览器里能看到、任务中心看不到」的状态搬到平台上：
任务卡只显示一个百分比，排队中和真在生成看起来一模一样；而「为什么排队」
（`UNLIMITED_SERIAL` 的名额与位次）与「这笔到底扣没扣钱」（消费明细里的
上游 task_id）都在 LibTV 账号侧。接口细节见 `libtv/account.py`。

框架的公共路由不认识 LibTV：端点由驱动文件 `drivers/libtv.py` 用
`EXTRA_ROUTES` 自报，registry 扫描时挂到模块 router 上——于是「加一个供应商」
不需要改公共文件一行。

## 前缀

子 router 自带 `/libtv` 前缀，registry 把它并进模块 router（`/model-driver`），
所以对外仍是 `/model-driver/libtv/...`。子 router **不带 tags**：标签由父
router 统一给，避免同一个接口在 OpenAPI 里出现两个重复的「模型驱动」。
"""

from __future__ import annotations

from html import escape
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.ports.task_external_ids import visible_external_ids
from core.response import ApiResponse
from modules.model_driver.libtv import account as libtv_api
from modules.model_driver.libtv.schema import (
    LibTvAccountItemOut,
    LibTvAccountOut,
    LibTvAssetOut,
    LibTvBenefitOut,
    LibTvConsumptionItemOut,
    LibTvConsumptionOut,
    LibTvProgressIn,
    LibTvProgressOut,
    LibTvQueueItemOut,
)

router = APIRouter(prefix="/libtv")

DriverReadDep = Annotated[CurrentUser, Depends(require("model_driver:read"))]
#: 排队位次是**任务**的属性（用户看自己的任务为什么慢），不是驱动管理动作：
#: 用 `task:read` 而不是 `model_driver:read`，否则只有超管看得到 —— 而
#: `model_driver:read` 在种子角色里没有任何一个角色拥有。
TaskReadDep = Annotated[
    CurrentUser, Depends(require("task:read", product_optional=True))
]


def _benefit_out(item: dict[str, Any]) -> LibTvBenefitOut:
    return LibTvBenefitOut(
        model_version_id=item.get("modelVersionId"),
        target_name=item.get("targetName") or "",
        activity_name=item.get("activityName") or "",
        end_time=item.get("endTime") or "",
        tags=list(item.get("tags") or []),
    )


def _account_item_out(snapshot: dict[str, Any]) -> LibTvAccountItemOut:
    asset = snapshot.get("asset")
    return LibTvAccountItemOut(
        account=snapshot["account"],
        asset=(
            LibTvAssetOut(
                usable_power=asset.usable_power,
                free_usable_power=asset.free_usable_power,
                used_power=asset.used_power,
                total_power=asset.total_power,
                task_can_submit=asset.task_can_submit,
                concurrent=asset.concurrent,
                member_level=asset.name,
                expire_date=asset.expire_date,
            )
            if asset is not None
            else None
        ),
        free_power=snapshot.get("freePower") or 0,
        free_power_expire_at=snapshot.get("freePowerExpireAt"),
        zero_power_benefits=[
            _benefit_out(item) for item in snapshot.get("zeroPowerBenefits") or []
        ],
    )


@router.get("/account", summary="LibTV 账号额度、免费权益与队列名额（全部已配置账号）")
async def libtv_account(
    actor: DriverReadDep,
    account: Annotated[
        str, Query(description="CDP 地址；留空返回所有已配置账号（免费池 + 积分池去重）")
    ] = "",
    _: None = Depends(rate_limit("model_driver.libtv_account", limit=30)),
) -> ApiResponse[LibTvAccountOut]:
    """返回配置过的每个账号的快照（`accounts`）；顶层字段是默认账号，兼容旧调用。

    传 `account=` 时只看这一个账号（运维排查用），`accounts` 也只有它自己。
    """
    if account:
        snapshots = [await libtv_api.snapshot(account)]
        primary = snapshots[0]
    else:
        snapshots = await libtv_api.snapshot_all()
        default_addr = libtv_api.default_account()
        primary = next(
            (item for item in snapshots if item["account"] == default_addr), snapshots[0]
        )
    primary_out = _account_item_out(primary)
    return ApiResponse.ok(
        LibTvAccountOut(
            account=primary_out.account,
            asset=primary_out.asset,
            free_power=primary_out.free_power,
            free_power_expire_at=primary_out.free_power_expire_at,
            zero_power_benefits=primary_out.zero_power_benefits,
            accounts=[_account_item_out(item) for item in snapshots],
        )
    )


@router.post("/progress", summary="批量查上游进度与排队位次（只读，不触发下载）")
async def libtv_progress(
    payload: LibTvProgressIn,
    actor: TaskReadDep,
    session: SessionDep,
    _: None = Depends(rate_limit("model_driver.libtv_progress", limit=60)),
) -> ApiResponse[LibTvProgressOut]:
    # 上游账号全团队共用：不先与 `video_tasks` 做归属比对，持 `task:read`
    # 就能拿别人的 task_id 读到排队位次与失败原因。
    visible = await visible_external_ids(session, actor, payload.task_ids)
    ids = [task_id for task_id in payload.task_ids if task_id in visible]
    items = await libtv_api.progress(ids, payload.account) if ids else []
    return ApiResponse.ok(
        LibTvProgressOut(
            items=[
                LibTvQueueItemOut(
                    task_id=item.task_id,
                    status=item.status,
                    percent=item.percent,
                    queue_reason=item.queue_reason,
                    queue_position=item.queue_position,
                    queue_total=item.queue_total,
                    queue_limit=item.queue_limit,
                    power=item.power,
                    benefit_tag=item.benefit_tag,
                    remain_seconds=item.remain_seconds,
                    failed_reason=item.failed_reason,
                    describe=item.describe(),
                )
                for item in items
            ]
        )
    )


@router.get("/consumption", summary="积分消耗明细（含上游 task_id，对账用）")
async def libtv_consumption(
    actor: DriverReadDep,
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, alias="pageSize", description="每页条数")] = 20,
    account: Annotated[str, Query(description="CDP 地址，留空按规则挑")] = "",
    _: None = Depends(rate_limit("model_driver.libtv_consumption", limit=20)),
) -> ApiResponse[LibTvConsumptionOut]:
    detail = await libtv_api.consumption(page, page_size, account)
    total = await libtv_api.consumption_total(account)
    return ApiResponse.ok(
        LibTvConsumptionOut(
            total=detail.total,
            page=detail.page,
            page_size=detail.page_size,
            total_count=total.count,
            total_amount=total.amount,
            items=[
                LibTvConsumptionItemOut(
                    amount=item.amount,
                    seconds=item.seconds,
                    source_name=item.source_name,
                    task_id=item.task_id,
                    project_name=item.project_name,
                    model_name=item.model_name,
                    summary=item.summary,
                )
                for item in detail.items
            ],
        )
    )


_LOGIN_CODE_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LibTV 登录验证码</title>
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;max-width:440px;
margin:48px auto;padding:0 16px;color:#111}}
h1{{font-size:18px;margin:0 0 12px}}
p{{line-height:1.6;margin:0 0 16px}}
input{{font-size:16px;padding:10px 12px;width:100%;box-sizing:border-box;
border:1px solid #ccc;border-radius:8px;margin-bottom:12px}}
button{{font-size:16px;padding:10px 18px;border:0;border-radius:8px;background:#111;
color:#fff;cursor:pointer}}
</style></head><body><h1>LibTV 登录验证码</h1><p>{message}</p>{form}</body></html>"""

_LOGIN_CODE_FORM = """<form method="post" action="">
<input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8"
placeholder="请输入短信验证码" required>
<button type="submit">提交验证码</button>
</form>"""


def _login_code_html(message: str, with_form: bool) -> str:
    return _LOGIN_CODE_PAGE.format(
        message=escape(message),
        form=_LOGIN_CODE_FORM if with_form else "",
    )


# 公开的一次性验证码回填页：只凭随机 token 访问，不走登录鉴权（链接只通过飞书发给运维本人）。
@router.get("/login/code/{token}", include_in_schema=False)
async def libtv_login_code_page(token: str) -> HTMLResponse:
    from modules.model_driver.libtv import login as libtv_login

    account = libtv_login.pending_account(token)
    if account is None:
        return HTMLResponse(
            _login_code_html("链接已失效或已使用，请等待系统重新发送。", False),
            status_code=404,
        )
    return HTMLResponse(
        _login_code_html(f"LibTV 账号 {account} 正在登录，请输入短信收到的验证码：", True)
    )


@router.post("/login/code/{token}", include_in_schema=False)
async def libtv_login_code_submit(token: str, request: Request) -> HTMLResponse:
    from modules.model_driver.libtv import login as libtv_login

    body = (await request.body()).decode("utf-8", "ignore")
    code = (parse_qs(body).get("code") or [""])[0]
    ok, message = await libtv_login.submit_code(token, code)
    if ok:
        return HTMLResponse(_login_code_html(message, False))
    return HTMLResponse(_login_code_html(message, True), status_code=400)
