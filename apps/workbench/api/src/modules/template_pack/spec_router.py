"""模板规格路由：只做协议转换，判定全在 `spec_service`。

## 权限码不新增

沿用 `template_pack:read / create / publish`。新增码会让内置角色静默失权
（`identity` 的内置角色里没有新码），而且语义本来就对得上：读=看模板、
create=存草稿、publish=发布/下架。

## 顺序有意义

`/published` 必须声明在 `/{key}` 之前，否则 `published` 会被当成一个 key。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from api.deps import SessionDep, rate_limit, require
from core.config import settings
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.logging import get_logger
from core.ports.billing import billing
from core.response import ApiResponse
from core.template_spec import MAX_ALLOWED_MODELS
from modules.template_pack.dependencies import (
    TemplatePackCreateDep,
    TemplatePackPublishDep,
    TemplatePackReadDep,
)
from modules.template_pack.rewrite_debug import (
    debug_options,
    run_debug_rewrite,
    save_debug_settings,
)
from modules.template_pack.rewrite_debug_schema import (
    RandomRewriteSettingsIn,
    RandomRewriteSettingsOut,
    RewriteDebugIn,
    RewriteDebugOptionsOut,
    RewriteDebugOut,
)
from modules.template_pack.spec_schema import (
    SpecCompileIn,
    SpecCompileOut,
    SpecDateField,
    SpecLimitsOut,
    SpecPublishOut,
    SpecSort,
    SpecTagsIn,
    SpecValidateOut,
    TagIn,
    TagOut,
    TagParentIn,
    TemplateCostEstimateOut,
    TemplateCostModelsOut,
    TemplateModelEstimateOut,
    TemplateSpecIn,
    TemplateSpecListOut,
    TemplateSpecOut,
)
from modules.template_pack.spec_service import (
    compile_for,
    delete,
    disable,
    get_out,
    list_out,
    publish,
    publish_test,
    restore,
    save,
    set_tags,
    validate,
    withdraw,
)
from modules.template_pack.tags import TagService

router = APIRouter(prefix="/template-specs", tags=["模板规格"])

logger = get_logger(__name__)

_WRITE_LIMIT = Depends(
    rate_limit("template_pack.create", limit=settings.rate_limit_default_per_min)
)
_DEBUG_LIMIT = Depends(
    rate_limit("llm_config.debug", limit=settings.rate_limit_default_per_min)
)

#: LLM 调试台挂在模板模块（要读模板、跑改写、做编译预览），但权限沿用
#: `llm_config:write`：它是 LLM 配置页里的运维工具，不该要求模板编辑权限。
DebugDep = Annotated[CurrentUser, Depends(require("llm_config:write"))]


@router.post("/validate", summary="预检模板规格（不落库）", dependencies=[_WRITE_LIMIT])
async def validate_spec_draft(
    payload: TemplateSpecIn,
    session: SessionDep,
    actor: TemplatePackCreateDep,
) -> ApiResponse[SpecValidateOut]:
    return ApiResponse.ok(await validate(session, actor, payload))


@router.get(
    "/debug/templates",
    summary="LLM 调试台：可调试的模板与默认改写参数",
)
async def debug_templates(
    session: SessionDep, actor: DebugDep
) -> ApiResponse[RewriteDebugOptionsOut]:
    """只读：列出有发布版本的模板，并给出默认 system prompt / 温度。"""
    return ApiResponse.ok(await debug_options(session))


@router.put(
    "/debug/settings",
    summary="LLM 调试台：把当前 system prompt / 温度 / 模型保存为生产配置",
    dependencies=[_DEBUG_LIMIT],
)
async def debug_save_settings(
    payload: RandomRewriteSettingsIn, session: SessionDep, actor: DebugDep
) -> ApiResponse[RandomRewriteSettingsOut]:
    """写入 `app_meta.llm.random_rewrite`；下一次随机档编译即生效。"""
    return ApiResponse.ok(await save_debug_settings(session, payload, actor=actor.id))


@router.post(
    "/debug/rewrite",
    summary="LLM 调试台：改写并预览生成提示词（不创建任务）",
    dependencies=[_DEBUG_LIMIT],
)
async def debug_rewrite(
    payload: RewriteDebugIn, session: SessionDep, actor: DebugDep
) -> ApiResponse[RewriteDebugOut]:
    """调一次模型 + 纯函数编译；不落库、不调 task、不物化素材。"""
    return ApiResponse.ok(await run_debug_rewrite(session, payload))


# ---- 模板独立标签词表（必须在 /{key} 之前声明，否则 tags 会被当成 key）----
_TAG_LIMIT = Depends(rate_limit("template_pack.tag", limit=settings.rate_limit_default_per_min))


@router.get("/tags", summary="模板标签词表（两级平铺，含每个标签的模板数）")
async def list_tags(
    session: SessionDep,
    actor: TemplatePackReadDep,
    scope: Literal["all", "mine", "published"] = Query(
        default="all", description="计数口径：all / 我的全部状态 / 模板库"
    ),
    status_filter: Literal["published", "testing"] = Query(
        default="published",
        alias="status",
        description="scope=published 时的计数状态",
    ),
) -> ApiResponse[list[TagOut]]:
    return ApiResponse.ok(
        await TagService(session).list_tags(
            actor, scope=scope, status=status_filter
        )
    )


@router.post(
    "/tags",
    summary="新建模板标签（同父同名返回已有那条）",
    dependencies=[_TAG_LIMIT],
    status_code=status.HTTP_201_CREATED,
)
async def create_tag(
    payload: TagIn, session: SessionDep, actor: TemplatePackCreateDep
) -> ApiResponse[TagOut]:
    return ApiResponse.ok(await TagService(session).create(payload, actor))


@router.patch("/tags/{tag_id}", summary="重命名模板标签", dependencies=[_TAG_LIMIT])
async def rename_tag(
    tag_id: str, payload: TagIn, session: SessionDep, actor: TemplatePackCreateDep
) -> ApiResponse[TagOut]:
    return ApiResponse.ok(await TagService(session).rename(tag_id, payload))


@router.patch("/tags/{tag_id}/parent", summary="移动模板标签层级", dependencies=[_TAG_LIMIT])
async def move_tag(
    tag_id: str,
    payload: TagParentIn,
    session: SessionDep,
    actor: TemplatePackCreateDep,
) -> ApiResponse[TagOut]:
    return ApiResponse.ok(await TagService(session).move(tag_id, payload))


@router.delete("/tags/{tag_id}", summary="删除模板标签", dependencies=[_TAG_LIMIT])
async def delete_tag(
    tag_id: str, session: SessionDep, actor: TemplatePackCreateDep
) -> ApiResponse[None]:
    await TagService(session).delete(tag_id)
    return ApiResponse.ok(None)


@router.patch(
    "/{key}/tags", summary="给模板打标签（完整替换，不改草稿/不发版）", dependencies=[_WRITE_LIMIT]
)
async def set_spec_tags(
    key: str,
    payload: SpecTagsIn,
    session: SessionDep,
    actor: TemplatePackCreateDep,
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await set_tags(session, actor, key, payload.tag_ids))


@router.post("", summary="保存草稿（同内容幂等，revision 冲突 409）", dependencies=[_WRITE_LIMIT])
async def save_spec(
    payload: TemplateSpecIn,
    session: SessionDep,
    actor: TemplatePackCreateDep,
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await save(session, actor, payload))


@router.get("", summary="本人可见的规格列表")
async def list_specs(
    session: SessionDep,
    actor: TemplatePackReadDep,
    status_filter: str = Query(default="", alias="status", max_length=16),
    keyword: str = Query(default="", max_length=80),
    tag_ids: Annotated[list[str] | None, Query(alias="tagIds")] = None,
    sort: SpecSort = Query(
        default=SpecSort.UPDATED_DESC,
        description="排序：-updatedAt（默认）/ updatedAt / -firstPublishedAt / firstPublishedAt",
    ),
    date_field: Annotated[
        SpecDateField | None,
        Query(alias="dateField", description="日期筛选字段：updatedAt（缺省）/ firstPublishedAt"),
    ] = None,
    date_from: Annotated[
        datetime | None,
        Query(alias="dateFrom", description="起始时间（含），ISO 8601；本地自然日零点转 UTC"),
    ] = None,
    date_to: Annotated[
        datetime | None,
        Query(alias="dateTo", description="结束时间（不含），ISO 8601；结束日次日零点转 UTC"),
    ] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
) -> ApiResponse[TemplateSpecListOut]:
    """模板封装（本人列表）：status / keyword / 标签 / 排序 / 日期范围均走服务端。

    筛选与排序参数与模板库 `/published` 同名同义（`list_out` 同一份实现），
    模板封装页的「按名称 / 状态 / 排序 / 时间范围」直接复用。
    """
    return ApiResponse.ok(
        await list_out(
            session,
            actor,
            tag_ids=tuple(tag_ids or ()),
            status=status_filter,
            keyword=keyword,
            sort=sort,
            date_field=date_field,
            date_from=date_from,
            date_to=date_to,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/published", summary="模板库：已发布 / 测试中卡片")
async def list_published_specs(
    session: SessionDep,
    actor: TemplatePackReadDep,
    status_filter: Annotated[
        Literal["published", "testing"],
        Query(alias="status", description="已发布 / 测试中"),
    ] = "published",
    keyword: str = Query(default="", max_length=80),
    tag_ids: Annotated[list[str] | None, Query(alias="tagIds")] = None,
    target: Annotated[
        Literal["all", "replacement", "generation"],
        Query(description="按模型声明的替换能力筛：replacement / generation / all"),
    ] = "all",
    sort: SpecSort = Query(
        default=SpecSort.UPDATED_DESC,
        description="排序：-updatedAt（默认）/ updatedAt / -firstPublishedAt / firstPublishedAt",
    ),
    date_field: Annotated[
        SpecDateField | None,
        Query(alias="dateField", description="日期筛选字段：updatedAt（缺省）/ firstPublishedAt"),
    ] = None,
    date_from: Annotated[
        datetime | None,
        Query(alias="dateFrom", description="起始时间（含），ISO 8601；本地自然日零点转 UTC"),
    ] = None,
    date_to: Annotated[
        datetime | None,
        Query(alias="dateTo", description="结束时间（不含），ISO 8601；结束日次日零点转 UTC"),
    ] = None,
    mine: bool = Query(
        default=False,
        description="只看当前用户自己封装的模板（模板库「只看自己的」）",
    ),
    owner_keyword: str = Query(
        default="",
        max_length=80,
        alias="ownerKeyword",
        description="按封装人显示名或账号 id 模糊筛（模板库「按封装人筛选」）",
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
) -> ApiResponse[TemplateSpecListOut]:
    return ApiResponse.ok(
        await list_out(
            session,
            actor,
            published_only=True,
            library_status=status_filter,
            mine=mine,
            owner_keyword=owner_keyword,
            keyword=keyword,
            tag_ids=tuple(tag_ids or ()),
            target=target,
            sort=sort,
            date_field=date_field,
            date_from=date_from,
            date_to=date_to,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/trash", summary="回收站：已软删的规格")
async def list_trashed_specs(
    session: SessionDep,
    actor: TemplatePackReadDep,
    keyword: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
) -> ApiResponse[TemplateSpecListOut]:
    """必须声明在 `/{key}` 之前，否则 `trash` 会被当成一个 key。"""
    return ApiResponse.ok(
        await list_out(
            session,
            actor,
            keyword=keyword,
            trashed=True,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/limits", summary="编辑页要显示的上限（存草稿 / 可发布）")
async def get_spec_limits(actor: TemplatePackReadDep) -> ApiResponse[SpecLimitsOut]:
    """上限只在这里给一次，前端不再抄一份数字。

    必须声明在 `/{key}` 之前，否则 `limits` 会被当成一个规格 key。
    """
    return ApiResponse.ok(SpecLimitsOut())


@router.get(
    "/{key}/estimated-cost/models",
    summary="多模型模板的各模型预估（不回退到别的模型）",
)
async def get_estimated_cost_models(
    key: str,
    actor: TemplatePackReadDep,
    version: Annotated[int | None, Query(ge=1, description="模板版本；不传 = 按整个模板")] = None,
    models: Annotated[
        str | None,
        Query(max_length=1000, description="逗号分隔的模型 id；前端按模板 allowedModels 传"),
    ] = None,
) -> ApiResponse[TemplateCostModelsOut]:
    """多模型模板的右侧栏区间：**每个模型各算一份**，前端取最小/最大。

    与单模型预估的区别：这里不做跨模型回退。一个模型样本不足时，它的
    `amountFen` 就是 null，由前端说明「覆盖了几个模型」，而不是拿别的模型
    的价格冒充它。端口未接 / 读失败同样返回空列表，不挡住模板库。
    """
    names: list[str] = []
    seen: set[str] = set()
    for raw in (models or "").split(","):
        name = raw.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    if len(names) > MAX_ALLOWED_MODELS:
        raise BadRequest(f"一次最多查询 {MAX_ALLOWED_MODELS} 个模型的预估")

    port = billing()
    if port is None or not names:
        return ApiResponse.ok(TemplateCostModelsOut())
    try:
        estimates = await port.template_model_estimates(
            key=key,
            version=str(version) if version is not None else None,
            models=names,
        )
    except Exception:  # noqa: BLE001 - 次要数据源不可用只能降级，不能让模板库跟着挂
        logger.warning("读取多模型预估失败，按样本不足处理 key=%s", key, exc_info=True)
        return ApiResponse.ok(TemplateCostModelsOut())
    return ApiResponse.ok(
        TemplateCostModelsOut(
            models=[
                TemplateModelEstimateOut(
                    model=item.model,
                    amount_fen=item.amount_fen,
                    samples=item.samples,
                    scope=item.scope,
                    converted_share=item.converted_share,
                )
                for item in estimates
            ]
        )
    )


@router.get("/{key}/estimated-cost", summary="模板预估花费（近 30 天成功任务均值）")
async def get_estimated_cost(
    key: str,
    actor: TemplatePackReadDep,
    version: Annotated[int | None, Query(ge=1, description="模板版本；不传 = 按整个模板")] = None,
    model: Annotated[
        str | None,
        Query(max_length=80, description="模型 id；不传 = 该模板全部模型"),
    ] = None,
) -> ApiResponse[TemplateCostEstimateOut]:
    """模板库右侧栏的「大概要花多少」。

    **不校验 key 是否存在**：这是纯聚合值，一个从没被结算过的模板（或 key
    拼错）得到的都是「样本不足」，404 只会让前端多写一段无用的分支。
    端口未接上 / 读失败同样给空预估 —— 花费是次要信息，不能挡住选模板。

    声明在 `GET /{key}` 之前：虽然两段路径不会被单段的 `/{key}` 吃掉，但
    `key` 下的只读子资源都排在同一处（与 `/published`、`/trash`、`/limits`
    一个规矩），从上往下读路由表时不用逐个确认哪条会先命中。
    """
    empty = TemplateCostEstimateOut()
    port = billing()
    if port is None:
        return ApiResponse.ok(empty)
    try:
        estimate = await port.template_estimate(
            key=key,
            version=str(version) if version is not None else None,
            model=(model or "").strip() or None,
        )
    except Exception:  # noqa: BLE001 - 次要数据源不可用只能降级，不能让模板库跟着挂
        logger.warning("读取模板预估失败，按样本不足处理 key=%s", key, exc_info=True)
        return ApiResponse.ok(empty)
    return ApiResponse.ok(
        TemplateCostEstimateOut(
            amount_fen=estimate.amount_fen,
            samples=estimate.samples,
            scope=estimate.scope,
            converted_share=estimate.converted_share,
        )
    )


@router.get("/{key}", summary="规格详情（含草稿与最近发布）")
async def get_spec(
    key: str, session: SessionDep, actor: TemplatePackReadDep
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await get_out(session, actor, key))


@router.post(
    "/{key}/publish",
    summary="发布：把当前草稿冻结成新版本",
    dependencies=[_WRITE_LIMIT],
)
async def publish_spec(
    key: str,
    session: SessionDep,
    actor: TemplatePackPublishDep,
    expected_revision: Annotated[
        int | None, Query(alias="expectedRevision", ge=1, description="预检/保存时看到的修订号")
    ] = None,
) -> ApiResponse[SpecPublishOut]:
    """发布是**对外公开**的那一刻：从这里起，固定槽位的素材与展示案例必须
    **所有登录用户都读得到**（`purpose=case` 或 `visibility=team`），否则 400。

    草稿阶段不这么判 —— 作者在自己的工作区里引用自己的私有素材完全正常。
    收紧的理由见 `spec_gate._check_fixed_refs`：复用者填表时是用**复用者的
    身份**再判一次可见性的，而固定槽位在编译期必须等于作者钉的那一条
    （复用者没法自己换一张），所以作者的私有素材一发布，这个模板对所有人
    就是坏的 —— 错误还要延迟到别人点「生成」才炸出来。

    草稿里已经钉了私有素材的作者有两条出路：把素材移进案例池，或改成团队可见。
    """
    return ApiResponse.ok(
        await publish(session, actor, key, expected_revision=expected_revision)
    )


@router.post(
    "/{key}/publish-test",
    summary="发布测试版（仅作者可测试）",
    dependencies=[_WRITE_LIMIT],
)
async def publish_test_spec(
    key: str,
    session: SessionDep,
    actor: TemplatePackPublishDep,
    expected_revision: Annotated[
        int | None,
        Query(alias="expectedRevision", ge=1, description="预检/保存时看到的修订号"),
    ] = None,
) -> ApiResponse[SpecPublishOut]:
    return ApiResponse.ok(
        await publish_test(
            session, actor, key, expected_revision=expected_revision
        )
    )


@router.post(
    "/{key}/withdraw",
    summary="已发布 → 测试中（立即取消其他人的使用资格）",
    dependencies=[_WRITE_LIMIT],
)
async def withdraw_spec(
    key: str, session: SessionDep, actor: TemplatePackPublishDep
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await withdraw(session, actor, key))


@router.post("/{key}/disable", summary="下架（历史版本保留）", dependencies=[_WRITE_LIMIT])
async def disable_spec(
    key: str, session: SessionDep, actor: TemplatePackPublishDep
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await disable(session, actor, key))


@router.delete("/{key}", summary="移进回收站（软删，可恢复）", dependencies=[_WRITE_LIMIT])
async def delete_spec(
    key: str, session: SessionDep, actor: TemplatePackPublishDep
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await delete(session, actor, key))


@router.post("/{key}/restore", summary="从回收站恢复", dependencies=[_WRITE_LIMIT])
async def restore_spec(
    key: str, session: SessionDep, actor: TemplatePackPublishDep
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await restore(session, actor, key))


@router.post(
    "/{key}/compile",
    summary="填表结果 → 执行请求体（纯映射，不落库）",
    dependencies=[_WRITE_LIMIT],
    status_code=status.HTTP_200_OK,
)
async def compile_spec_request(
    key: str,
    payload: SpecCompileIn,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> ApiResponse[SpecCompileOut]:
    """给模板库用：拿到出参后由前端直接 `POST /tasks`。

    挂 `rate_limit` 是因为路由策略按 HTTP 方法扫写路由（POST 一律要限流），
    而这条虽然无副作用，形状上是 POST。
    """
    return ApiResponse.ok(await compile_for(session, actor, key, payload))
