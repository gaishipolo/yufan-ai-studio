"""数据复盘：只读接入柚柚兔投放报表与任务进度（经本机 yyt-cli），并把成片日明细每日落库。"""

from collections.abc import AsyncIterator

from api.module import ModuleSpec
from core.pages import PageSpec
from core.permissions import PermissionSpec, register_role_permissions
from core.ports.yyt_materials import YytMaterialsPage, register_yyt_materials_source
from core.ports.yyt_metrics import register_yyt_metrics_source

from modules.yyt import collector as _collector  # noqa: E402,F401  isort: skip
from modules.yyt import service as yyt_service
from modules.yyt.metrics_port import YytMetricsSourceImpl
from modules.yyt.router import router


class _YytMaterialsSource:
    """把 `get_materials` 的出参转成跨模块只读注入口的纯字典形态。"""

    async def get_materials(
        self,
        *,
        author_type: int,
        author_id: str,
        start_date: str,
        end_date: str,
        page: int = 1,
        page_size: int = 20,
        refresh: bool = False,
    ) -> YytMaterialsPage:
        result = await yyt_service.get_materials(
            author_type=author_type,
            author_id=author_id,
            start_date=start_date,
            end_date=end_date,
            page=page,
            page_size=page_size,
            refresh=refresh,
        )
        return YytMaterialsPage(
            rows=[row.model_dump(mode="json", by_alias=True) for row in result.rows],
            total_pages=result.total_pages,
        )

    async def iter_material_video(self, path: str) -> AsyncIterator[bytes]:
        """流式读取素材原片字节：与 GET /yyt/materials/video 走同一条上游与鉴权。"""
        client, resp = await yyt_service.open_material_video(path, None)
        try:
            async for chunk in resp.aiter_bytes(256 * 1024):
                if chunk:
                    yield chunk
        finally:
            await resp.aclose()
            await client.aclose()


register_yyt_materials_source(_YytMaterialsSource())
register_yyt_metrics_source(YytMetricsSourceImpl())

# 全部登录用户可看：内置编辑/只读角色默认获得只读权限与两个页面码（超管 * 自动可见）。
register_role_permissions(
    "editor",
    "yyt:read",
    "page:yyt-reports",
    "page:yyt-tasks",
    "page:yyt-analytics",
)
register_role_permissions(
    "viewer",
    "yyt:read",
    "page:yyt-reports",
    "page:yyt-tasks",
    "page:yyt-analytics",
)

module = ModuleSpec(
    name="yyt",
    router=router,
    tags=["数据复盘"],
    description="数据复盘：柚柚兔投放报表、任务进度与投放日明细透视",
    order=47,
    permissions=(
        PermissionSpec(
            "yyt:read",
            "查看柚柚兔投放报表、任务进度与复盘分析",
            group="数据复盘",
            pages=("page:yyt-reports", "page:yyt-tasks", "page:yyt-analytics"),
        ),
    ),
    pages=(
        PageSpec(
            code="page:yyt-reports",
            name="投放报表",
            route="/yyt/reports",
            description="柚柚兔投放报表只读视图（平台/账户筛选 + 大盘与趋势）",
        ),
        PageSpec(
            code="page:yyt-tasks",
            name="任务与审核",
            route="/yyt/tasks",
            description="柚柚兔任务与审核进度只读视图",
        ),
        PageSpec(
            code="page:yyt-analytics",
            name="复盘分析",
            route="/yyt/analytics",
            description="成片×日投放复盘分析（透视与下钻，读本地落库数据）",
        ),
        PageSpec(
            code="page:teardown-performance",
            name="表现分析",
            route="/teardown/performance",
            description="表现分析看板：达标口径、排行、元素透视、阈值复盘与素材明细",
        ),
        PageSpec(
            code="page:yyt-review",
            name="内容复盘",
            route="/yyt/review",
            description="内容复盘决策工作台：显著结论、维度提升度与置信区间、单片诊断",
        ),
    ),
    jobs=("yyt.sync",),
    periodic=("yyt.daily.sync",),
)
