"""任务中心卡片显示哪些标签：全局配置的读写。

这一项配置**只管显示**：它决定任务卡上摆出素材的哪些标签（选中的一级维度
下面那些二级取值）。它不影响素材能不能被打上这些标签，也不参与任何筛选 ——
标签在卡片上只是「这条片子用了什么素材」的提示。

值是**一级标签 id** 的逗号分隔串；空串 = 不过滤（卡片显示素材上的全部标签）。
为什么存 id 不存名字，见 `core/runtime_keys.py`。
"""

from __future__ import annotations

import os

from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest
from core.logging import get_logger
from core.ports.library_lookup import get_library_lookup, has_library_lookup
from core.runtime_keys import TASK_CARD_TAG_DIMENSIONS, parse_dimension_ids
from infra.runtime_settings import store
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver

__all__ = ["configured_source", "read_configured", "write_configured"]

logger = get_logger(__name__)


def read_configured() -> tuple[str, ...]:
    """当前生效的一级标签 id 列表。

    读的是进程内快照（resolver）：刷新由启动任务、写入后的显式 refresh 与
    周期轮询负责，不为每次读打库。
    """
    value, _ = get_resolver().effective(TASK_CARD_TAG_DIMENSIONS)
    return parse_dimension_ids(value)


def configured_source() -> str:
    """配置的来源：environment / database / default。

    环境变量优先于库（与 `runtime_config` 同一口径）：部署里设了同名环境变量
    时，页面上的值只是「展示」，改它不生效 —— 所以页面要知道自己被锁住了。
    """
    _, source = get_resolver().effective(TASK_CARD_TAG_DIMENSIONS)
    return source


async def write_configured(
    session: AsyncSession, actor: str, dimension_ids: list[str]
) -> tuple[str, ...]:
    """写入并立即生效，返回真正生效的 id 列表。

    校验：**必须是现存的一级标签**。写进去一个不存在的 id 不会报错，
    但卡片会悄悄不再显示任何标签 —— 那正是「配置错了没人知道」的那类故障。
    """
    if TASK_CARD_TAG_DIMENSIONS in os.environ:
        # 环境变量优先：写库也不生效（`effective()` 先读环境变量）。
        # 照 `runtime_config.apply_updates` 的口径 —— 这种键「跳过并说明」，
        # 不能假装保存成功。
        raise BadRequest("该配置由进程环境变量提供，请在部署配置里修改")
    wanted = parse_dimension_ids(",".join(dimension_ids))
    if wanted:
        if not has_library_lookup():
            raise BadRequest("素材库未装配，无法校验标签维度")
        lookup = get_library_lookup()
        known = {dimension.id for dimension in await lookup.tag_dimensions(session)}
        missing = [item for item in wanted if item not in known]
        if missing:
            raise BadRequest(f"不是一级标签（维度）：{missing[0]}")
    await store.write(
        session,
        {TASK_CARD_TAG_DIMENSIONS: ",".join(wanted)},
        secret_keys=set(),
        actor=actor,
    )
    # 本副本立刻生效：不等轮询，否则「保存后刷新页面还是老样子」。
    #
    # 库已经写进去了，这里只是让本地快照跟上：从未加载成功过（启动时库还
    # 不可用）而这次读又失败时 refresh 会抛 ConfigUnavailable，说明快照读不到
    # 而不是写入失败 —— 把它变成 500 会让用户以为没保存、再点一次「保存」。
    # 交给下一轮轮询重试即可。
    try:
        await get_resolver().refresh(force=True)
    except ConfigUnavailable:
        logger.warning("标签维度已写入，但本地快照刷新失败，将在下一轮轮询重试")
    return wanted

