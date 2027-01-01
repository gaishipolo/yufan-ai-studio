"""创意权限目录（跨产品共享）：只声明云端工作台需要的创意权限点与页面码。

权限判定与实现都在创意服（apps/creative/api/src/modules/{mixcut,teardown,yyt}）。
本模块作为公共模块在两端都会加载：
- 云端工作台：把创意权限与页面码并进身份权限目录，「用户与权限」页可直接配置，
  云端 /identity/me 做页面门控后随权限集合下发；
- 创意服：与创意模块声明来自同一份 core.creative_catalog，目录去重后无副作用。

内置角色默认追加只包含创意模块代码原先声明过的 teardown / yyt 项；混剪权限
在旧库里的角色配置由一次性迁移复制到云端角色，不作为代码默认值。
"""

from fastapi import APIRouter

from api.module import ModuleSpec
from core.creative_catalog import (
    CREATIVE_CATALOG_PAGES,
    CREATIVE_CATALOG_PERMISSIONS,
    CREATIVE_EDITOR_DEFAULTS,
    CREATIVE_VIEWER_DEFAULTS,
)
from core.permissions import register_role_permissions

register_role_permissions("editor", *CREATIVE_EDITOR_DEFAULTS)
register_role_permissions("viewer", *CREATIVE_VIEWER_DEFAULTS)

router = APIRouter()

module = ModuleSpec(
    name="creative_access",
    router=router,
    tags=["创意权限目录"],
    description="创意产品（混剪 / 创意拆解 / 数据复盘）的权限点与页面码目录：供云端统一配置",
    order=48,
    catalog_only=True,
    catalog_permissions=CREATIVE_CATALOG_PERMISSIONS,
    pages=CREATIVE_CATALOG_PAGES,
)
