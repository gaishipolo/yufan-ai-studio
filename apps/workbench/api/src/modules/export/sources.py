"""导出源：内置源 + 运行时注册表 + CSV 渲染。

## 两类数据源

1. **业务模块的表**（`video_tasks`、`image_jobs`…）：由拥有它的模块通过
   `core.ports.export_sources` 注册，本模块只按名字查，绝不 import 对方的 models。
2. **框架表**（`audit_events`）：表就在 `db/` 里，`modules → db` 是合法方向，
   所以直接在这里实现，不必绕道注入口。

## 为什么 CSV 要加 BOM

Excel 打开 UTF-8 CSV 时默认按系统编码（简体中文 Windows 上是 GBK）解释，
中文标题会变成乱码。加 `\ufeff` 是唯一不依赖用户设置的办法；代价是
`cat` 看第一列会多一个不可见字符，可接受。

## 为什么过滤 `=`、`+`、`@`、`-` 开头的单元格

CSV 公式注入：某条任务的标题写成 `=cmd|'/c calc'!A1`，管理员用 Excel 打开导出文件
就会触发。前缀一个单引号让 Excel 当文本，是 OWASP 的推荐做法。

`-` 同样是公式触发字符（`-2+3+cmd|' /C calc'!A0`），但它也是**负数**的写法。
早先刻意不处理 `-`（负数太多，误伤比收益大），代价是留了一条注入口子。
现在按内容区分：`-` 后面是**纯数字**的当数值原样输出（`-2`、`-1.5`、`- 3`），
其余（`-cmd|...`、`-2+3`）当公式加前缀 —— 注入堵住了，负数没被改成文本。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Forbidden
from core.ports.export_sources import ExportSource, get_export_source
from db.audit import AuditEvent
from modules.export.enums import ExportSource as SourceName
from modules.export.errors import ExportTooLarge

#: 参数里允许出现的时间键：从 ExportParams 归一化后只会是 ISO 字符串
_TIME_KEYS = ("since", "until")


def params_digest(params: dict[str, Any]) -> str:
    """规范化参数的 sha256：同一份筛选条件在任何来源下都是同一个键。"""
    payload = json.dumps(params, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def normalize_params(raw: dict[str, Any]) -> dict[str, Any]:
    """把入参压成「可 JSON 存、可判等」的标量字典。

    两个用途：
    1. 落库到 `exports.params`（JSON 列不能存 datetime）；
    2. 判断「同参数是否已有进行中的导出」（409 去重），必须能稳定比较。

    时间一律先归一 UTC 再序列化：sqlite 的 `DATETIME` 绑定会丢掉偏移量，
    `+08:00` 的窗口在库里会被当成墙钟原样比较，整体偏移 8 小时；而同一时刻
    换个偏移写法本该是同一份筛选条件，归一后去重也不会误判成两份。
    """
    normalized: dict[str, Any] = {}
    for key, value in raw.items():
        if value is None or value == "":
            continue
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            normalized[key] = value.astimezone(UTC).isoformat()
        elif isinstance(value, date):
            normalized[key] = value.isoformat()
        elif isinstance(value, bool | int | float | str):
            normalized[key] = value
        else:  # pragma: no cover - schema 已挡住，防御未来加的字段
            raise BadRequest(f"参数 {key} 的类型不受支持：{type(value).__name__}")
    return normalized


#: 纯数字（可带小数与科学计数法）——用来区分「负数」与「以 `-` 开头的公式」
_NUMERIC_RE = re.compile(r"^(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        # CSV 公式注入：让 Excel 把这一格当文本，而不是执行它
        if value[:1] in ("=", "+", "@", "\t", "\r", "\n"):
            return "'" + value
        # `-` 也是公式触发字符（`-2+3+cmd|' /C calc'!A0`），但负数是合法业务值，
        # 一律加前缀会把 "-2" 变成文本 —— 那是数据损坏，不是安全修复。
        # 判据：`-` 后面（去掉空白后）是纯数字就当数值，否则当公式。
        if value[:1] == "-" and not _NUMERIC_RE.match(value[1:].lstrip()):
            return "'" + value
        return value
    return str(value)


class _Utf8Stream:
    """`csv.writer` 要的最小文本流：每次 write 立刻编码成字节写进二进制流。

    `csv.writer` 只要求对象有 `write(str) -> int`，不要求是真正的文件对象。
    这样峰值内存是「一行 str + 已写出的字节」，而不是「整份 str + 整份字节」。
    """

    __slots__ = ("_stream",)

    def __init__(self, stream: io.BufferedIOBase) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        self._stream.write(text.encode("utf-8"))
        return len(text)


def new_csv_writer(handle: io.BufferedIOBase, columns: Sequence[str]):
    """写 BOM + 表头，返回可逐行追加的 writer（worker 流式导出用）。"""
    handle.write(bytes([0xEF, 0xBB, 0xBF]))
    writer = csv.writer(_Utf8Stream(handle), lineterminator="\r\n")
    writer.writerow(list(columns))
    return writer


def write_csv_row(writer: Any, row: Sequence[Any]) -> None:
    writer.writerow([_cell(value) for value in row])


def render_csv_to_path(
    path: str | Path,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    max_bytes: int | None = None,
) -> int:
    """把 CSV 直接写进文件，返回字节数。

    worker 用这条路径：生成完直接 `storage.put_file`，不再把整份 CSV 留在
    应用内存里。`render_csv` 保留给需要字节的调用方（测试/小文件）。
    """
    written = 0
    with open(path, "wb") as handle:
        handle.write(bytes([0xEF, 0xBB, 0xBF]))
        written += 3
        writer = csv.writer(_Utf8Stream(handle), lineterminator="\r\n")
        writer.writerow(list(columns))
        for row in rows:
            writer.writerow([_cell(value) for value in row])
            written = handle.tell()
            if max_bytes is not None and written > max_bytes:
                raise ExportTooLarge
    return written


def render_csv(
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    max_bytes: int | None = None,
) -> bytes:
    """渲染成可直接下载的 CSV 字节（UTF-8 BOM + CRLF）。

    **直接写二进制流**：中间不再留「整份 str」这一份全量副本。旧写法
    （`io.StringIO` → 拼 BOM → `encode`）在构造过程中同时存在 str 缓冲、
    拼接后的 str、编码后的 bytes 三份副本；10 万行的中文 CSV 能到几十 MB，
    而 worker 是共享进程（见 `core/config.py` 里 `export_max_rows` 的注释），
    多出来的那一份全量副本就够把同进程里别的 job 一起拖下水。

    `max_bytes` 是**字节熔断**：超过就抛 `ExportTooLarge`。行数上限挡不住
    「行少但每行很长」，字节上限是最后一道闸。
    """
    buffer = io.BytesIO()
    # BOM 直接写进流里：拼在前面会多一份全量副本
    buffer.write(bytes([0xEF, 0xBB, 0xBF]))
    writer = csv.writer(_Utf8Stream(buffer), lineterminator="\r\n")
    writer.writerow(list(columns))
    for row in rows:
        writer.writerow([_cell(value) for value in row])
        if max_bytes is not None and buffer.tell() > max_bytes:
            raise ExportTooLarge
    return buffer.getvalue()


class AuditEventExportSource:
    """操作留痕。含他人行为，所以额外要求 `export:read:audit`。

    这里不做数据范围过滤是刻意的：审计本来就是「谁都能被看见」的东西，
    真正的闸门是那个权限点——它只发给运维/审计角色。
    """

    name: str = SourceName.AUDIT_EVENTS.value
    label: str = "操作留痕"
    columns: tuple[str, ...] = (
        "created_at",
        "action",
        "actor_id",
        "target_type",
        "target_id",
        "detail",
    )
    permission: str | None = "export:read:audit"

    @staticmethod
    def _stmt(params: dict[str, Any], limit: int):
        stmt = select(AuditEvent)
        action = params.get("action")
        if isinstance(action, str) and action:
            stmt = stmt.where(AuditEvent.action.startswith(action))
        since = _as_datetime(params.get("since"))
        if since is not None:
            stmt = stmt.where(AuditEvent.created_at >= since)
        until = _as_datetime(params.get("until"))
        if until is not None:
            stmt = stmt.where(AuditEvent.created_at < until)
        return stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit)

    @staticmethod
    def _row(event: AuditEvent) -> list[Any]:
        return [
            event.created_at,
            event.action,
            event.actor_id,
            event.target_type,
            event.target_id,
            event.detail,
        ]

    async def fetch(
        self,
        session: AsyncSession,
        *,
        actor_id: str,
        params: dict[str, Any],
        limit: int,
    ) -> list[Sequence[Any]]:
        rows = (await session.execute(self._stmt(params, limit))).scalars().all()
        return [self._row(event) for event in rows]

    async def iter_rows(
        self,
        session: AsyncSession,
        *,
        actor_id: str,
        params: dict[str, Any],
        limit: int,
    ):
        result = await session.stream(self._stmt(params, limit))
        async for row in result:
            yield self._row(row[0])


AUDIT_EXPORT_SOURCE = AuditEventExportSource()


def _as_datetime(value: object) -> datetime | None:
    """params 从 JSON 列读回来时是 ISO 字符串；统一按 UTC 解释再比较。

    新写入的 params 已由 `normalize_params` 归一；这里兜旧行与外部塞进来的
    带偏移字符串：naive 按 UTC，带偏移换到 UTC，避免 sqlite 丢 tzinfo 后
    墙钟直接比墙钟。
    """
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value:
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def available_sources(actor: CurrentUser) -> list[dict[str, Any]]:
    """当前身份可用的数据源（`GET /exports/sources` 的载荷）。

    授权在这里判一次，创建接口还会再判一次——前置过滤只是让前端不显示
    点进去必然 403 的按钮，安全不能靠它。
    """
    from core.ports.export_sources import export_sources

    found: dict[str, ExportSource] = dict(export_sources())
    found[AUDIT_EXPORT_SOURCE.name] = AUDIT_EXPORT_SOURCE

    items: list[dict[str, Any]] = []
    for source in found.values():
        allowed = source.permission is None or actor.has(source.permission)
        if not allowed:
            continue
        items.append(
            {
                "name": source.name,
                "label": source.label,
                "columns": list(source.columns),
                "permission": source.permission,
            }
        )
    return sorted(items, key=lambda item: str(item["name"]))


def lookup_source(name: str) -> ExportSource:
    """按名字取源，**不判权限**（worker 用：权限在受理时已经判过）。

    数据源不存在是客户端传错（400），不是 404。
    """
    source = get_export_source(name)
    if source is None and name == AUDIT_EXPORT_SOURCE.name:
        source = AUDIT_EXPORT_SOURCE
    if source is None:
        raise BadRequest(f"不支持的数据源：{name}")
    return source


def resolve_source(name: str, actor: CurrentUser) -> ExportSource:
    """按名字取源并校验权限。"""
    source = lookup_source(name)
    if source.permission is not None and not actor.has(source.permission):
        raise Forbidden(f"缺少权限: {source.permission}")
    return source
