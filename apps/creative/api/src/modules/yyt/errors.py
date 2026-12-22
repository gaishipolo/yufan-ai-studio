"""柚柚兔数据模块错误码（7 号段）。"""

from __future__ import annotations

from core.exceptions import AppError, ModuleErrors

errors = ModuleErrors("yyt", slot=7)


class YytCliUnavailable(AppError):
    code = errors.code(503, 1)
    message = "未找到 yyt-cli，或本机尚未完成柚柚兔授权"
    http_status = 503


class YytAuthExpired(AppError):
    code = errors.code(503, 2)
    message = "柚柚兔授权已失效，请在运行工作台的电脑上重新执行 yyt-cli login"
    http_status = 503


class YytQueryFailed(AppError):
    code = errors.code(502, 1)
    message = "柚柚兔查询失败"
    http_status = 502


class YytQueryTimeout(AppError):
    code = errors.code(504, 1)
    message = "柚柚兔查询超时，请稍后重试"
    http_status = 504
