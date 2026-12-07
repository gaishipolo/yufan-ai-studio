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


class MixcutCategoryRequired(AppError):
    """批量设置类别却没给类别：请求内容不合法（422），不是「类别不存在」（404）。"""

    code = errors.code(422, 8)
    message = "请选择素材类别"
    http_status = 422


class MixcutTagNotFound(AppError):
    code = errors.code(404, 8)
    message = "素材标签不存在，请刷新后重试"
    http_status = 404


class MixcutAssetUnreadable(AppError):
    code = errors.code(400, 5)
    message = "有素材已经不可读，请刷新素材库后重新选择"
    http_status = 400


class MixcutAssetNotVideo(AppError):
    """剪辑素材库只接受视频：图片/音频/文本没有可剪辑的时间线。"""

    code = errors.code(422, 9)
    message = "只能加入视频素材，请从素材库选择视频"
    http_status = 422


class MixcutLocationInvalid(AppError):
    #: 400/1-9 已被本模块占满，位置不合法用 422 段（语义就是「参数不可处理」）。
    code = errors.code(422, 1)
    message = "产品与文件夹不匹配，请重新选择存放位置"
    http_status = 422


class MixcutTaxonomyInUse(AppError):
    code = errors.code(409, 3)
    message = "仍有内容在使用，不能删除；请先清空，或对产品或文件夹改用归档"
    http_status = 409


class MixcutTaxonomyExists(AppError):
    code = errors.code(409, 4)
    message = "同名类别或标签已存在"
    http_status = 409


class MixcutTagCategoryMismatch(AppError):
    """标签属于类别下的二级词表：不能把 A 类别的标签打到 B 类别的素材/段上。"""

    code = errors.code(422, 5)
    message = "标签不属于所选类别，请重新选择"
    http_status = 422


class MixcutProductNotFound(AppError):
    code = errors.code(404, 1)
    message = "产品不存在或已删除"
    http_status = 404


class MixcutFolderNotFound(AppError):
    code = errors.code(404, 2)
    message = "文件夹不存在或已删除"
    http_status = 404


class MixcutFolderDepthExceeded(AppError):
    code = errors.code(422, 2)
    message = "文件夹层级超过运维配置的上限，请调整目录结构"
    http_status = 422


class MixcutFolderMoveInvalid(AppError):
    code = errors.code(422, 3)
    message = "不能把文件夹移到自己的子目录下"
    http_status = 422


class MixcutNameExists(AppError):
    code = errors.code(409, 9)
    message = "同名产品或文件夹已存在，请换一个名称"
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


class MixcutManualConflict(AppError):
    """同一个原片既补充又取消：不替用户猜哪边优先，直接报冲突。

    用 400 而不是 409：409 号段（`409*1`/`409*2`）已被同 slot 的 export 占用，
    而这里本来就是「请求里的两组原片自相矛盾」，属于请求内容不合法。
    """

    code = errors.code(400, 1)
    message = "同一素材不能同时补充和取消，请去掉其中一个"
    http_status = 400


class MixcutManualLimitExceeded(AppError):
    """每段手动补充 / 取消各自的原片条数超过运维配置的上限。"""

    code = errors.code(422, 4)
    message = "手动补充或取消的素材条数超过上限，请减少后再试"
    http_status = 422


class MixcutManualOutOfScope(AppError):
    """补充的素材必须落在当前产品 + 当前类别的硬边界内，且仍然可用。"""

    code = errors.code(400, 2)
    message = "补充的素材必须属于当前产品与类别，并且仍然可用"
    http_status = 400


class MixcutProductArchived(AppError):
    """归档产品不能再被直接选来新建工单，只能从历史工单复用。"""

    code = errors.code(400, 3)
    message = "产品已归档，请从历史工单用「同款再下单」复用"
    http_status = 400


class MixcutReuseMismatch(AppError):
    """复用的源工单与请求里的产品不一致：换产品要用新的范围，不能沿用旧单。"""

    code = errors.code(400, 4)
    message = "复用来源与所选产品不一致，请改用「同款再下单」重新预填"
    http_status = 400


class MixcutScopeTooLarge(AppError):
    """单段候选池超过运维配置的上限：范围太大，收窄后再试。"""

    code = errors.code(413, 2)
    message = "这一段可用的素材太多，请收窄范围（文件夹或标签）后再试"
    http_status = 413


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


class MixcutClassifyRejected(AppError):
    """分类测试的素材 / 模型不满足条件：明确拒绝，不做抽帧、压缩或格式降级。

    400 段只剩 seq 7：视频超限、时长超限、不是视频、模型没标视频能力都用这一个
    码，由 `message` 说清是哪一条。前端只判断 `code !== 0`，文案直接展示。
    """

    code = errors.code(400, 7)
    message = "素材不符合视频分类测试的条件，请换一条素材或模型后重试"
    http_status = 400


class MixcutClassifyTaskNotFound(AppError):
    """分类任务不存在（或已被清理）：历史记录不会随素材删除而消失，只可能是 id 不对。"""

    code = errors.code(404, 9)
    message = "分类任务不存在，请刷新分类历史后重试"
    http_status = 404


class MixcutClassifyTaskInvalid(AppError):
    """发起分类时**选中的那批素材**不满足条件：条数、重复、已分类、已在别的任务里。

    用 422 而不是 400/409：这是「请求里这组素材不能这样处理」，用户要做的是改选，
    不是换素材文件（那是 `MixcutClassifyRejected` 的 400/7）。
    """

    code = errors.code(422, 6)
    message = "选中的素材不能这样发起分类，请按提示调整选择后重试"
    http_status = 422


class MixcutClassifyTaskState(AppError):
    """任务当前状态不允许这个操作（取消已完成/已取消的任务等）。"""

    code = errors.code(422, 7)
    message = "分类任务当前状态不允许这个操作，请刷新后重试"
    http_status = 422
