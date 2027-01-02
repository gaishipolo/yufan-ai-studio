"""卡审台接口（V9.2 10）：/api/v1/teardown/compliance/* 与 /card-submissions/*

- GET    /compliance/rules                          规则库 K 列表（搜索/筛选/分页 + 汇总计数）
- POST   /compliance/rules                          新建规则（K 编号自动取号）
- PATCH  /compliance/rules/{rule_id}                 编辑 / 上下架规则
- POST   /compliance/rules/import                    批量导入 xlsx / csv 规则表
- POST   /compliance/checks                          预检：persist=false 实时；persist=true 正式落库
- GET    /compliance/checks?versionId=               某版本 / 脚本的正式预检记录
- GET    /compliance/checks/{check_id}               预检详情（含命中明细）
- GET    /card-submissions                           送审单 Q 列表（状态/脚本/版本筛选 + 状态计数）
- POST   /card-submissions                           基于通过正式预检的版本创建并提交送审单
- GET    /card-submissions/{submission_id}           送审单详情
- POST   /card-submissions/{submission_id}/result    录入通过 / 驳回结果
"""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, Query, Request

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown import card_submission_service, compliance_service
from modules.teardown.compliance_schema import (
    CardSubmissionCreateIn,
    CardSubmissionListOut,
    CardSubmissionOut,
    CardSubmissionResultIn,
    ComplianceCheckIn,
    ComplianceCheckListOut,
    ComplianceCheckOut,
    ComplianceRuleImportOut,
    ComplianceRuleIn,
    ComplianceRuleListOut,
    ComplianceRuleOut,
    ComplianceRuleUpdateIn,
)

router = APIRouter(tags=["创意拆解·卡审台"])

ComplianceReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
ComplianceManageDep = Annotated[
    CurrentUser, Depends(require("teardown:compliance_manage"))
]
ScriptWriteDep = Annotated[CurrentUser, Depends(require("teardown:script_write"))]


@router.get("/compliance/rules", summary="卡审规则库 K 列表（搜索/筛选/分页）")
async def list_compliance_rules(
    session: SessionDep,
    actor: ComplianceReadDep,
    q: Annotated[str, Query(max_length=80, description="搜编号/违规类型/词条/依据")] = "",
    risk_level: Annotated[
        Literal["", "high", "medium", "low"],
        Query(alias="riskLevel", description="风险等级筛选"),
    ] = "",
    status: Annotated[
        Literal["", "active", "inactive"], Query(description="生效状态筛选")
    ] = "",
    visual: Annotated[bool, Query(description="只看画面类规则")] = False,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[ComplianceRuleListOut]:
    return ApiResponse.ok(
        await compliance_service.list_rules(
            session,
            q=q,
            risk_level=risk_level,
            status=status,
            visual=visual,
            page=page,
            page_size=page_size,
        )
    )


@router.post(
    "/compliance/rules",
    status_code=201,
    summary="新建卡审规则（K 编号自动生成）",
    dependencies=[Depends(rate_limit("teardown.compliance_rule.write", limit=60))],
)
async def create_compliance_rule(
    payload: ComplianceRuleIn,
    session: SessionDep,
    actor: ComplianceManageDep,
) -> ApiResponse[ComplianceRuleOut]:
    return ApiResponse.ok(await compliance_service.create_rule(session, actor, payload))


@router.patch(
    "/compliance/rules/{rule_id}",
    summary="编辑 / 上下架卡审规则",
    dependencies=[Depends(rate_limit("teardown.compliance_rule.update", limit=120))],
)
async def update_compliance_rule(
    rule_id: str,
    payload: ComplianceRuleUpdateIn,
    session: SessionDep,
    actor: ComplianceManageDep,
) -> ApiResponse[ComplianceRuleOut]:
    return ApiResponse.ok(
        await compliance_service.update_rule(session, actor, rule_id, payload)
    )


@router.post(
    "/compliance/rules/import",
    summary="批量导入卡审规则表（xlsx / csv 原始字节流）",
    dependencies=[Depends(rate_limit("teardown.compliance_rule.import", limit=10))],
)
async def import_compliance_rules(
    request: Request,
    session: SessionDep,
    actor: ComplianceManageDep,
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[ComplianceRuleImportOut]:
    data = await request.body()
    file_name = unquote(x_file_name).strip() or "卡审规则.csv"
    return ApiResponse.ok(
        await compliance_service.import_rules(
            session, actor, file_name=file_name, data=data
        )
    )


@router.post(
    "/compliance/checks",
    summary="文案预检（persist=false 实时提示；persist=true 正式预检落库）",
    dependencies=[Depends(rate_limit("teardown.compliance_check", limit=300))],
)
async def run_compliance_check(
    payload: ComplianceCheckIn,
    session: SessionDep,
    actor: ComplianceReadDep,
) -> ApiResponse[ComplianceCheckOut]:
    return ApiResponse.ok(await compliance_service.run_check(session, actor, payload))


@router.get("/compliance/checks", summary="预检记录列表（按版本 / 脚本）")
async def list_compliance_checks(
    session: SessionDep,
    actor: ComplianceReadDep,
    version_id: Annotated[str, Query(alias="versionId", max_length=32)] = "",
    script_id: Annotated[str, Query(alias="scriptId", max_length=32)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ApiResponse[ComplianceCheckListOut]:
    return ApiResponse.ok(
        await compliance_service.list_checks(
            session, version_id=version_id, script_id=script_id, limit=limit
        )
    )


@router.get("/compliance/checks/{check_id}", summary="预检详情（含命中明细）")
async def get_compliance_check(
    check_id: str,
    session: SessionDep,
    actor: ComplianceReadDep,
) -> ApiResponse[ComplianceCheckOut]:
    return ApiResponse.ok(await compliance_service.get_check(session, check_id))


@router.get("/card-submissions", summary="送审单 Q 列表")
async def list_card_submissions(
    session: SessionDep,
    actor: ComplianceReadDep,
    status: Annotated[
        Literal["all", "pending_submit", "submitted", "approved", "rejected"],
        Query(description="状态筛选"),
    ] = "all",
    script_id: Annotated[str, Query(alias="scriptId", max_length=32)] = "",
    version_id: Annotated[str, Query(alias="versionId", max_length=32)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[CardSubmissionListOut]:
    return ApiResponse.ok(
        await card_submission_service.list_submissions(
            session,
            status=status,
            script_id=script_id,
            version_id=version_id,
            page=page,
            page_size=page_size,
        )
    )


@router.post(
    "/card-submissions",
    status_code=201,
    summary="提交送审单 Q（正式预检高/中风险清零才可提交）",
    dependencies=[Depends(rate_limit("teardown.card_submission.write", limit=60))],
)
async def create_card_submission(
    payload: CardSubmissionCreateIn,
    session: SessionDep,
    actor: ScriptWriteDep,
) -> ApiResponse[CardSubmissionOut]:
    return ApiResponse.ok(
        await card_submission_service.create_submission(session, actor, payload)
    )


@router.get("/card-submissions/{submission_id}", summary="送审单 Q 详情")
async def get_card_submission(
    submission_id: str,
    session: SessionDep,
    actor: ComplianceReadDep,
) -> ApiResponse[CardSubmissionOut]:
    return ApiResponse.ok(
        await card_submission_service.get_submission(session, submission_id)
    )


@router.post(
    "/card-submissions/{submission_id}/result",
    summary="录入送审单结果（通过 / 驳回）",
    dependencies=[Depends(rate_limit("teardown.card_submission.result", limit=60))],
)
async def submit_card_submission_result(
    submission_id: str,
    payload: CardSubmissionResultIn,
    session: SessionDep,
    actor: ComplianceManageDep,
) -> ApiResponse[CardSubmissionOut]:
    return ApiResponse.ok(
        await card_submission_service.record_submission_result(
            session, actor, submission_id, payload
        )
    )
