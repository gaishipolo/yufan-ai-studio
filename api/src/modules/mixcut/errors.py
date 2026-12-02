"""混剪错误码。与 export 共用 9 号段（媒体生产），seq 避开其已占用的 1、2。"""

from __future__ import annotations

from core.exceptions import AppError, ModuleErrors

errors = ModuleErrors("mixcut", slot=9)


class MixcutAssetNotFound(AppError):
    code = errors.code(404, 3)
    message = "剪辑素材不存在"
    http_status = 404


class MixcutCategoryNotFound(AppError):
    code = errors.code(404, 5)
    message = "素材类别不存在，请刷新后重试"
    http_status = 404


class MixcutTagNotFound(AppError):
    code = errors.code(404, 8)
    message = "素材标签不存在，请刷新后重试"
    http_status = 404


class MixcutAssetUnreadable(AppError):
    code = errors.code(400, 5)
    message = "有素材已经不可读，请刷新素材库后重新选择"
    http_status = 400


class MixcutLocationInvalid(AppError):
    #: 400/1-9 已被本模块占满，位置不合法用 422 段（语义就是「参数不可处理」）。
    code = errors.code(422, 1)
    message = "产品与文件夹不匹配，请重新选择存放位置"
    http_status = 422


class MixcutTaxonomyInUse(AppError):
    code = errors.code(409, 3)
    message = "该类别或标签仍被使用，不能删除"
    http_status = 409


class MixcutTaxonomyExists(AppError):
    code = errors.code(409, 4)
    message = "同名类别或标签已存在"
    http_status = 409


class MixcutFrameworkNotFound(AppError):
    code = errors.code(404, 4)
    message = "框架不存在或已删除"
    http_status = 404


class MixcutFrameworkForbidden(AppError):
    code = errors.code(403, 3)
    message = "只能管理自己创建的框架"
    http_status = 403


class MixcutInvalidFramework(AppError):
    code = errors.code(400, 6)
    message = "框架配置不合法，请检查段、类别、标签和手动素材"
    http_status = 400


class MixcutInsufficientAssets(AppError):
    code = errors.code(409, 5)
    message = "可用素材不够，请减少条数或补充素材"
    http_status = 409


class MixcutOrderNotFound(AppError):
    code = errors.code(404, 6)
    message = "混剪工单不存在"
    http_status = 404


class MixcutOrderForbidden(AppError):
    code = errors.code(403, 4)
    message = "没有权限操作这张工单"
    http_status = 403


class MixcutScopeInvalid(AppError):
    code = errors.code(400, 7)
    message = "素材范围里有不在剪辑库或已失效的素材"
    http_status = 400


class MixcutOrderState(AppError):
    code = errors.code(409, 6)
    message = "工单当前状态不允许这个操作"
    http_status = 409


class MixcutRenderNotFound(AppError):
    code = errors.code(404, 7)
    message = "渲染记录不存在"
    http_status = 404


class MixcutReviewInvalid(AppError):
    code = errors.code(400, 8)
    message = "审片操作不合法：驳回必须填原因并选择重做或废弃"
    http_status = 400


class MixcutRenderNotReady(AppError):
    code = errors.code(409, 7)
    message = "这条成片还没有渲染成功，不能通过"
    http_status = 409


class MixcutRenderBusy(AppError):
    code = errors.code(409, 8)
    message = "同时渲染的工单太多，请等待当前工单完成或先取消"
    http_status = 409


class MixcutReviewerInvalid(AppError):
    code = errors.code(400, 9)
    message = "所选审片人没有审片权限，请重新选择"
    http_status = 400


class MixcutIngestFailed(AppError):
    code = errors.code(502, 3)
    message = "成片入库失败，请稍后重试"
    http_status = 502
