"""混剪路由。

第一期只有页面骨架：给四个页面一个共同的读取权限点，接口随工单逐步接入。
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from api.deps import require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.mixcut.schema import MixcutStatusOut

router = APIRouter(prefix="/mixcut", tags=["混剪"])

MixcutReadDep = Annotated[CurrentUser, Depends(require("mixcut:read"))]


@router.get("", summary="混剪工作台状态")
async def status(actor: MixcutReadDep) -> ApiResponse[MixcutStatusOut]:
    return ApiResponse.ok(MixcutStatusOut(ready=True))