"""生图任务记录 ORM 实体。

字段命名刻意对齐 `modules/task/models.py`：`generation` 框架只认
`GenerationRecord`，两张表的差异全部由各自的 Store 吸收，所以这里多一个、
少一个字段都不影响框架，只影响各自 Store 里的那一次映射。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.library_text import parse_text_refs, text_ref_bindings
from db.base import Base, TimestampMixin, UUIDMixin
from generation.spec import STATUS_QUEUED


class ImageJob(Base, TimestampMixin, UUIDMixin):
    """一次生图请求。表名带模块前缀，避免与其他模块撞名。"""

    __tablename__ = "image_jobs"

    #: 任务名。列宽 200 与视频任务标题（`video_tasks.title`）一致：模板库把模板名
    #: （上限 160）原样当任务名传，两边显示要一样长。
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    #: 作业用途：`user` = 普通生图历史；`frame_candidate` = 模板帧候选内部作业
    #: （不产生素材库资产、不在 /images 列表展示、不计模板使用次数，但计入用量/计费）。
    purpose: Mapped[str] = mapped_column(String(24), default="user", nullable=False)
    #: 模板来源。直接生图是 NULL；模板库提交时冻结 key/version/name。
    template_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    template_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    size: Mapped[str] = mapped_column(String(32), default="1024x1024", nullable=False)
    count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 除 size / count 之外的模型参数（JSON 文本），键来自模型的 `param_schema`。
    # 必须落库：重试是从这条记录重建 `GenerationRecord` 的（`_to_record`），
    # 只存内存里的那份，重试就会用默认参数重新提交——用户选的 quality / seed
    # 无声丢失，而页面上什么问题都看不出来。
    params_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # 参考图（JSON 数组，元素 `{assetId, storageKey, mimeType}`），顺序即提交顺序。
    #
    # 为什么不并进 `params_json`：`params` 是**模型参数**，键必须来自模型的
    # `param_schema`、值只能是标量；参考图是**调用输入**，校验规则完全不同
    # （要查资产、要读字节）。混在一起会让「未声明键 400」这道校验把参考图也拦掉。
    #
    # 为什么存 `storageKey` 而不只是 `assetId`：提交时要把字节塞进请求体，
    # 而构造请求的那一步没有数据库会话（`build_request(record)` 只拿到记录）。
    # 资产被删也不影响重试——存储是内容寻址的，同一份字节可能还有别处在用。
    reference_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # 文本素材冻结快照（JSON 数组，元素见 `core.library_text`）。**必须落库**：
    # 重试从这条记录重建 `GenerationRecord`，而资产可能已经被编辑或删除；
    # 不存快照，重试就会用改过稿的正文（或干脆丢掉注入）。
    text_json: Mapped[str] = mapped_column(Text, default="", nullable=False)

    status: Mapped[str] = mapped_column(
        String(20), default=STATUS_QUEUED, nullable=False, index=True
    )
    # 可读名（展示用）；model_id 是与模型目录对齐的 id，供路由与聚合使用
    model: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 这两个列存的是**对象 key**，不是 URL：地址在出参时按当前存储驱动现签。
    # 落库地址一旦带上网址形态，换一次驱动存量链接就整批失联。
    cover_url: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    output_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)

    owner_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    #: 客户端为「一次提交意图」生成的键；同键重试不会重复落库/提交供应商。
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 这次请求的规范化指纹：同键不同指纹必须 409，不能返回错的任务。
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # 供应商侧任务标识；同步供应商（Agnes）也会写，便于对账
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    # 上一次提交的供应商任务号。重试必须清 external_id 才能重投，清掉之后
    # 对账凭证就没了；"可能已计费"的那次提交要留在这里（R12-01）。
    previous_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 被替换掉的全部任务号（JSON 数组，旧的在前）。单槽不够用：连续两次
    # 「确认已扣费」重试后，第一份凭证会被第二次覆盖（R13-02）；而审计写入
    # 按设计吞异常，不能把它当唯一备份。存文本而不是 JSONB 列，是为了
    # sqlite / PG 同一套代码，且这张表从不需要按历史内容查询。
    external_id_history: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 提交时供应商形态快照 "sync" / "async"：启动恢复按记录自身分类，
    # 不按当前模型目录重新解析（R12-05）。迁移前的老记录为 NULL。
    submit_mode: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # >0 且无 external_id = 提交结果未知，重启不得自动重提（可能已计费）
    submit_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # 模板卡片计数 + 用户×模板关系，与 video_tasks 同口径。
        Index("ix_image_jobs_template_owner", "template_key", "owner_id"),
        # 同一次提交意图只能落一条；NULL 键不参与约束（老客户端照旧）。
        Index(
            "ux_image_jobs_owner_idempotency",
            "owner_id",
            "idempotency_key",
            unique=True,
        ),
        # 巡检两条扫描各自按「状态 + 时间」取一批：排队未提交按创建时间，
        # 已受理按 updated_at。单列索引无法让 LIMIT 之前的过滤与排序共用一条。
        Index("ix_image_jobs_status_created", "status", "created_at"),
        Index("ix_image_jobs_status_updated", "status", "updated_at"),
    )

    @property
    def previous_external_ids(self) -> list[str]:
        """历史任务号（旧的在前）。列里是 JSON 文本，解析失败按空处理。

        直接暴露成列表属性，是为了让 `ImageJobOut` 能用 `from_attributes`
        读到它——契约里多一个「全量凭证」字段，不必给每个构造点加转换代码。
        """
        return parse_external_id_history(self.external_id_history)

    @property
    def params(self) -> dict[str, Any]:
        """模型额外参数（不含 size / count）。脏数据按空处理，不让列表接口 500。"""
        return parse_params_json(self.params_json)

    @property
    def references(self) -> list[dict[str, str]]:
        """参考图快照（顺序即提交顺序）。脏数据按空处理。"""
        return parse_references_json(self.reference_json)

    @property
    def reference_library_ids(self) -> list[str]:
        """只给契约用的资产 id 列表（`ImageJobOut` 经 `from_attributes` 读它）。

        名字里不带 `asset_ids`：架构守卫把 `reference_asset_ids` 当「写入了旧
        `assets.id`」的标记，而这里存的是 v2 素材库的 id。
        """
        return [item["assetId"] for item in self.references if item.get("assetId")]

    @property
    def text_refs(self) -> list[dict[str, Any]]:
        """文本素材冻结快照（含正文），只给提交期注入用，不进出参。"""
        return parse_text_refs(self.text_json)

    @property
    def text_library_ids(self) -> list[str]:
        """契约用：本次绑定了哪几份文本素材（顺序即 `{{Text N}}` 的编号）。"""
        return [str(item.get("assetId") or "") for item in self.text_refs if item.get("assetId")]

    @property
    def text_bindings(self) -> list[dict[str, Any]]:
        """契约用：绑定了哪些文案、各是第几版（**不带正文**）。"""
        return text_ref_bindings(self.text_refs)


def dumps_params(params: Mapping[str, Any]) -> str:
    """把额外参数写成 JSON 文本；空参数写空串（不是 `{}`），便于「无参数」判空。"""
    if not params:
        return ""
    return json.dumps(dict(params), ensure_ascii=False)


def parse_params_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return dict(data) if isinstance(data, dict) else {}


def dumps_references(references: Sequence[Mapping[str, str]]) -> str:
    """把参考图快照写成 JSON 文本；没有参考图写空串（与 `dumps_params` 同一口径）。"""
    if not references:
        return ""
    return json.dumps([dict(item) for item in references], ensure_ascii=False)


def parse_references_json(raw: str | None) -> list[dict[str, str]]:
    """解析参考图快照；脏数据（非数组、元素缺 `assetId`）整条丢弃而不是抛。

    列表接口会读这个属性，一条历史脏行不该让整页 500——与 `parse_params_json`
    同一条原则：读路径对脏数据必须宽容，写路径才严格。
    """
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    items: list[dict[str, str]] = []
    for entry in data:
        if not isinstance(entry, dict) or not str(entry.get("assetId") or "").strip():
            continue
        items.append(
            {key: str(entry.get(key) or "") for key in ("assetId", "storageKey", "mimeType")}
        )
    return items


def parse_external_id_history(raw: str | None) -> list[str]:
    """把 `external_id_history` 的 JSON 文本解析成列表，脏数据不抛。"""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if str(item).strip()]


def remember_previous_external_id(job: ImageJob, external_id: str) -> list[str]:
    """把即将被清掉的供应商任务号**追加**进历史，返回追加后的全量列表。

    重试要清 `external_id` 才能重新提交，但那个任务号是「上一次可能已扣费」
    的唯一凭证。留一个槽位不够：第二次确认会把第一次的覆盖掉（R13-02），
    而审计 detail 按设计会吞异常，不能当唯一备份——两份会一起丢。
    """
    history = parse_external_id_history(job.external_id_history)
    history.append(external_id)
    job.external_id_history = json.dumps(history, ensure_ascii=False)
    job.previous_external_id = external_id
    return history
