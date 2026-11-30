"""混剪错误码。与 export 共用 9 号段（媒体生产），seq 避开其已占用的 1、2。"""

from __future__ import annotations

from core.exceptions import AppError, ModuleErrors

errors = ModuleErrors("mixcut", slot=9)


class MixcutAssetNotFound(AppError):
    code = errors.code(404, 3)
    message = "剪辑素材不存在"
    http_status = 404


class MixcutCategoryNotFound(AppError):
    code = errors.code(400, 3)
    message = "素材类别不存在，请刷新后重试"
    http_status = 400


class MixcutTagNotFound(AppError):
    code = errors.code(400, 4)
    message = "素材标签不存在，请刷新后重试"
    http_status = 400


class MixcutAssetUnreadable(AppError):
    code = errors.code(400, 5)
    message = "有素材已经不可读，请刷新素材库后重新选择"
    http_status = 400


class MixcutTaxonomyInUse(AppError):
    code = errors.code(409, 3)
    message = "该类别或标签仍被使用，不能删除"
    http_status = 409


class MixcutTaxonomyExists(AppError):
    code = errors.code(409, 4)
    message = "同名类别或标签已存在"
    http_status = 409