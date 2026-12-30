"""脚本库写作参考（段落句子索引）接口：/api/v1/teardown/script-reference/*

- GET /script-reference/sentences  检索段落句子（段落 / 阶段 / 手法 / 句式 / 提问 / 价格 / 情绪词）
                                    结果带所属成片效果，可按消耗或前链路播放率排序
- GET /script-reference/facets     筛选项（取自索引当前内容，不写死词表）
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.script_modules import list_modules, module_facets
from modules.teardown.script_openings import opening_lab
from modules.teardown.script_reference import (
    list_formulas,
    sample_sentences_by_function,
    search_sentences,
    sentence_facets,
)
from modules.teardown.script_reference_schema import (
    OpeningLabOut,
    ScriptFormulaListOut,
    ScriptModuleFacetsOut,
    ScriptModuleListOut,
    ScriptReferenceFacetsOut,
    ScriptReferencePatternsOut,
    ScriptReferenceSentenceListOut,
)

router = APIRouter(tags=["创意拆解·脚本库"])

RefReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]


@router.get(
    "/script-reference/sentences",
    summary="写作参考：段落句子检索（带所属成片效果，按消耗 / 前链路播放率排序）",
)
async def list_script_reference_sentences(
    session: SessionDep,
    actor: RefReadDep,
    q: Annotated[str, Query(max_length=100, description="句子关键词")] = "",
    segment: Annotated[str, Query(max_length=80, description="段落名（精确，空 = 不限）")] = "",
    stage: Annotated[
        Literal["opening", "middle", "ending"] | None,
        Query(description="阶段：opening 开头 / middle 中段 / ending 结尾"),
    ] = None,
    technique: Annotated[
        str, Query(max_length=40, description="整条手法标签（手法·开头 / 中段 / 结尾）")
    ] = "",
    function_tag: Annotated[
        str, Query(alias="functionTag", max_length=40, description="所在镜头的功能标签")
    ] = "",
    sentence_type: Annotated[
        Literal["question", "exclamation", "imperative", "statement"] | None,
        Query(alias="sentenceType", description="句式：疑问 / 感叹 / 祈使 / 陈述"),
    ] = None,
    function: Annotated[
        Literal["pain", "selling", "proof", "price", "guide"] | None,
        Query(description="句子功能：痛点 / 卖点 / 证据 / 价格 / 引导"),
    ] = None,
    is_question: Annotated[bool | None, Query(alias="isQuestion", description="是否提问")] = None,
    has_price: Annotated[bool | None, Query(alias="hasPrice", description="是否含价格")] = None,
    emotion: Annotated[str, Query(max_length=20, description="情绪词")] = "",
    sort: Annotated[
        Literal["cost", "rate3s", "rate5s", "rate10s"],
        Query(
            description=(
                "排序（降序）：cost 消耗 / rate3s|5s|10s 前链路播放率；未匹配投放数据的排最后"
            )
        ),
    ] = "cost",
    start_date: Annotated[
        str | None,
        Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
    end_date: Annotated[
        str | None, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）")
    ] = None,
    page: Annotated[int, Query(ge=1, description="页码（1 起）")] = 1,
    page_size: Annotated[
        int, Query(alias="pageSize", ge=1, le=100, description="每页条数（默认 20，最多 100）")
    ] = 20,
) -> ApiResponse[ScriptReferenceSentenceListOut]:
    return ApiResponse.ok(
        await search_sentences(
            session,
            q=q,
            segment=segment,
            stage=stage or "",
            technique=technique,
            function_tag=function_tag,
            sentence_type=sentence_type or "",
            function=function or "",
            is_question=is_question,
            has_price=has_price,
            emotion=emotion,
            sort=sort,
            start_date=start_date,
            end_date=end_date,
            page=page,
            page_size=page_size,
        )
    )


@router.get(
    "/script-reference/patterns",
    summary="写作参考：句式样本（按痛点 / 卖点 / 证据 / 价格 / 引导五类分组）",
)
async def list_script_reference_patterns(
    session: SessionDep,
    actor: RefReadDep,
    limit: Annotated[int, Query(ge=1, le=20, description="每组样本条数（默认 5）")] = 5,
    start_date: Annotated[
        str | None,
        Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
    end_date: Annotated[
        str | None,
        Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
) -> ApiResponse[ScriptReferencePatternsOut]:
    return ApiResponse.ok(
        await sample_sentences_by_function(
            session, start_date=start_date, end_date=end_date, limit=limit
        )
    )


@router.get(
    "/script-reference/formulas",
    summary="写作参考：结构公式（按消耗 / 前链路播放率排序，带池内条数与段落骨架数据）",
)
async def list_script_reference_formulas(
    session: SessionDep,
    actor: RefReadDep,
    sort: Annotated[
        Literal["cost", "rate3s", "rate5s", "rate10s"],
        Query(description="排序（降序）：cost 消耗 / rate3s|5s|10s 前链路播放率"),
    ] = "cost",
    limit: Annotated[int, Query(ge=1, le=100, description="最多几条（默认 30）")] = 30,
    start_date: Annotated[
        str | None,
        Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
    end_date: Annotated[
        str | None,
        Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
) -> ApiResponse[ScriptFormulaListOut]:
    return ApiResponse.ok(
        await list_formulas(
            session,
            sort=sort,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
    )


@router.get(
    "/script-reference/modules",
    summary="写作参考：段落模块检索（段落名 / 阶段 / 手法 / 效果；未标段落用 unlabeled 开关筛）",
)
async def list_script_reference_modules(
    session: SessionDep,
    actor: RefReadDep,
    segment: Annotated[
        str, Query(max_length=80, description="段落名（精确；未标段落不进这个筛选）")
    ] = "",
    stage: Annotated[
        Literal["opening", "middle", "ending"] | None,
        Query(description="阶段：opening 开头 / middle 中段 / ending 结尾"),
    ] = None,
    technique: Annotated[
        str, Query(max_length=40, description="手法标签（按阶段引用）")
    ] = "",
    unlabeled: Annotated[
        bool | None,
        Query(description="true 只看未标段落 / false 排除未标段落（不传 = 全部）"),
    ] = None,
    sort: Annotated[
        Literal["cost", "rate3s", "rate5s", "rate10s"],
        Query(description="排序（降序）：cost 消耗 / rate3s|5s|10s 前链路播放率"),
    ] = "cost",
    start_date: Annotated[
        str | None,
        Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
    end_date: Annotated[
        str | None,
        Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
    page: Annotated[int, Query(ge=1, description="页码（1 起）")] = 1,
    page_size: Annotated[
        int, Query(alias="pageSize", ge=1, le=100, description="每页条数（默认 20，最多 100）")
    ] = 20,
) -> ApiResponse[ScriptModuleListOut]:
    return ApiResponse.ok(
        await list_modules(
            session,
            segment=segment,
            stage=stage or "",
            technique=technique,
            unlabeled=unlabeled,
            sort=sort,
            start_date=start_date,
            end_date=end_date,
            page=page,
            page_size=page_size,
        )
    )


@router.get(
    "/script-reference/modules/facets",
    summary="写作参考：段落模块筛选项（段落名 / 阶段 / 手法；段落名不含未标段落）",
)
async def get_script_reference_module_facets(
    session: SessionDep,
    actor: RefReadDep,
) -> ApiResponse[ScriptModuleFacetsOut]:
    return ApiResponse.ok(await module_facets(session))


@router.get(
    "/script-reference/opening-lab",
    summary="开头实验室：开头手法 × 前 3 / 5 秒播放率 lift（复用复盘口径，只返回显著结论）",
)
async def get_script_reference_opening_lab(
    session: SessionDep,
    actor: RefReadDep,
    start_date: Annotated[
        str | None,
        Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
    end_date: Annotated[
        str | None,
        Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）"),
    ] = None,
) -> ApiResponse[OpeningLabOut]:
    return ApiResponse.ok(await opening_lab(session, start_date=start_date, end_date=end_date))


@router.get(
    "/script-reference/facets",
    summary="写作参考：筛选项（段落名 / 阶段 / 手法 / 功能标签 / 句式 / 情绪词）",
)
async def get_script_reference_facets(
    session: SessionDep,
    actor: RefReadDep,
) -> ApiResponse[ScriptReferenceFacetsOut]:
    return ApiResponse.ok(await sentence_facets(session))
