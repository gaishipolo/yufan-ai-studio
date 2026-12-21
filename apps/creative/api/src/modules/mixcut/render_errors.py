"""渲染失败的受控错误详情：写入、脱敏、读取与 30 天清理。

只存**最后 4KB** stderr、先脱敏再去控制字符，不存完整命令（命令含本地路径、
可能的凭证）。`error_detail` 是 nullable JSON：旧行保持 NULL，接口用 render
自身的 error/error_code 兜底。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.logging import redact
from db.base import utcnow
from modules.mixcut.errors import MixcutOrderForbidden, MixcutRenderNotFound
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender
from modules.mixcut.schema import MixcutRenderErrorOut

#: stderr 只保留最后 4KB：足够定位常见 ffmpeg 失败，又不会把日志表撑大。
MAX_STDERR_TAIL = 4096
#: 错误详情的保留期（与计划一致：30 天）。挂在现有 mixcut.tmp.gc 周期任务上。
ERROR_DETAIL_RETENTION = timedelta(days=30)
#: 当前只有渲染阶段会写错误详情；保留字段是为了将来可扩展（如上传/探测）。
STAGE_RENDER = "render"


class RenderCommandError(RuntimeError):
    """ffmpeg 以非零退出码失败：带上 exit code 与 stderr 供落库。

    不把 command 放进来：命令里可能有本地路径与凭证，错误详情只存受控 tail。
    """

    def __init__(
        self,
        message: str,
        *,
        exit_code: int | None = None,
        stderr: str | bytes | None = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.stderr = stderr


def sanitized_stderr_tail(stderr: str | bytes | None) -> str | None:
    """脱敏 + 去控制字符 + 截取最后 4KB；空文本返回 None。"""
    if stderr is None:
        return None
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    text = redact(text).replace("\r\n", "\n").replace("\r", "\n")
    # 保留换行与制表：ffmpeg 日志的可读性依赖它们；其它 C0 控制字符去掉。
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    text = text.strip()
    return text[-MAX_STDERR_TAIL:] if text else None


def build_error_detail(
    code: str,
    message: str,
    *,
    exit_code: int | None = None,
    stderr: str | bytes | None = None,
) -> dict[str, Any]:
    """落库用的 error_detail 结构；所有键固定存在，缺失值为 None。"""
    return {
        "code": code,
        "message": message,
        "stage": STAGE_RENDER,
        "exitCode": exit_code,
        "stderrTail": sanitized_stderr_tail(stderr),
        "createdAt": utcnow().isoformat(),
    }


def _parse_created(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            return None
    return None


async def purge_expired_render_errors(session: AsyncSession) -> int:
    """清空超过保留期的 error_detail；返回清理行数。

    时间锚点用 `updated_at`（失败写入时由 onupdate 刷新），比 JSON 内部字符串
    更跨库可靠（SQLite/PG 的 JSON 时间比较不支持同一写法）。
    """
    cutoff = utcnow() - ERROR_DETAIL_RETENTION
    result = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutRender)
            .where(
                MixcutRender.error_detail.is_not(None),
                MixcutRender.updated_at < cutoff,
            )
            .values(error_detail=None)
        ),
    )
    return int(result.rowcount or 0)


class MixcutRenderErrorService:
    """渲染错误详情的只读查询（权限与工单读边界一致）。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, actor: CurrentUser, render_id: str) -> MixcutRenderErrorOut:
        render = await self.session.get(MixcutRender, render_id)
        if render is None:
            raise MixcutRenderNotFound()
        cut = await self.session.get(MixcutCut, render.cut_id)
        # render 与 cut 的关系是只读链路：不一致按不存在处理，防止拼接 id 串单。
        if cut is None or cut.order_id != render.order_id:
            raise MixcutRenderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutRenderNotFound()
        self._require_access(order, actor)

        detail = render.error_detail if isinstance(render.error_detail, dict) else {}
        exit_code = detail.get("exitCode")
        stderr_tail = detail.get("stderrTail")
        return MixcutRenderErrorOut(
            render_id=render.id,
            cut_id=render.cut_id,
            order_id=render.order_id,
            attempt=render.attempt,
            code=str(detail.get("code") or render.error_code or ""),
            message=str(detail.get("message") or render.error or ""),
            stage=str(detail.get("stage") or STAGE_RENDER),
            exit_code=exit_code if isinstance(exit_code, int) else None,
            stderr_tail=str(stderr_tail) if stderr_tail else None,
            created_at=_parse_created(detail.get("createdAt")) or render.updated_at,
        )

    @staticmethod
    def _require_access(order: MixcutOrder, actor: CurrentUser) -> None:
        """owner / 受派审片人 / read:any 可读错误日志；其余 403。"""
        if order.owner_id == actor.id or actor.has("mixcut:order:read:any"):
            return
        if order.reviewer_id == actor.id:
            return
        raise MixcutOrderForbidden()
