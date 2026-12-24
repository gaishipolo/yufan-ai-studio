"""拆解规则绑定接口（Phase 2）：公司默认 / 按商品默认模板。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.schema import TeardownRuleBindingIn, TeardownRuleBindingsOut
from modules.teardown.service import TeardownService

router = APIRouter(tags=["创意拆解·规则绑定"])


def get_teardown_service(session: SessionDep) -> TeardownService:
    return TeardownService(session)


RuleServiceDep = Annotated[TeardownService, Depends(get_teardown_service)]
RuleReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
RuleManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]


@router.get("/rule-bindings", summary="拆解规则绑定（公司默认 / 按商品默认）")
async def get_rule_bindings(
    service: RuleServiceDep,
    actor: RuleReadDep,
) -> ApiResponse[TeardownRuleBindingsOut]:
    return ApiResponse.ok(await service.list_rule_bindings())


@router.put(
    "/rule-bindings",
    summary="设置规则绑定（productId 为空串 = 公司默认）",
    dependencies=[Depends(rate_limit("teardown.rule_bindings", limit=30))],
)
async def put_rule_binding(
    payload: TeardownRuleBindingIn,
    service: RuleServiceDep,
    actor: RuleManageDep,
) -> ApiResponse[TeardownRuleBindingsOut]:
    data = await service.set_rule_binding(actor, payload.product_id, payload.template_id)
    return ApiResponse.ok(data)


@router.delete(
    "/rule-bindings",
    summary="取消规则绑定（productId 为空串 = 公司默认）",
    dependencies=[Depends(rate_limit("teardown.rule_bindings", limit=30))],
)
async def delete_rule_binding(
    service: RuleServiceDep,
    actor: RuleManageDep,
    product_id: Annotated[str, Query(alias="productId", max_length=32)] = "",
) -> ApiResponse[TeardownRuleBindingsOut]:
    return ApiResponse.ok(await service.delete_rule_binding(product_id))
