"""分享链接与一次性入口票据（Phase 6.3）。

- 分享链接只存 token 哈希；按链接范围（全部已拆解 / 指定 1–30 条）解析可访问素材；
- 过期 / 撤销立即失效并写入审计流水（teardown_share_events）；
- 一次性入口票据 60 秒有效，只能由创建账号或其已配对设备兑换一次。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from db.base import utcnow
from modules.teardown.models import (
    TeardownEntryTicket,
    TeardownItem,
    TeardownShareEvent,
    TeardownShareLink,
)
from modules.teardown.schema import (
    ClassificationIn,
    CreativeItemOut,
    TeardownEntryTicketExchangeOut,
    TeardownEntryTicketIn,
    TeardownEntryTicketOut,
    TeardownShareClassifyOut,
    TeardownSharedViewOut,
    TeardownShareEventOut,
    TeardownShareLinkDetailOut,
    TeardownShareLinkIn,
    TeardownShareLinkOut,
)
from modules.teardown.service import TeardownService

MAX_SHARE_ITEMS = 30


def _hash_token(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _new_token() -> str:
    return secrets.token_urlsafe(24)


def _as_utc(value: Any) -> Any:
    if value is None:
        return None
    return (
        value
        if getattr(value, "tzinfo", None) is not None
        else value.replace(tzinfo=utcnow().tzinfo)
    )


class TeardownShareService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _out(self, row: TeardownShareLink) -> TeardownShareLinkOut:
        now = utcnow()
        expires = _as_utc(row.expires_at)
        revoked = _as_utc(row.revoked_at)
        expired = bool(expires is not None and expires <= now and revoked is None)
        return TeardownShareLinkOut(
            id=row.id,
            label=row.label or "",
            scope_type=row.scope_type or "all",
            item_ids=list(row.scope_item_ids or []),
            writable=bool(row.writable),
            expires_at=expires,
            revoked_at=revoked,
            expired=expired,
            last_used_at=_as_utc(row.last_used_at),
            use_count=int(row.use_count or 0),
            created_at=row.created_at,
        )

    def _event(self, link_id: str, event: str, detail: str = "", client_ip: str = "") -> None:
        self.session.add(
            TeardownShareEvent(
                link_id=link_id,
                event=event[:24],
                detail=str(detail or "")[:200],
                client_ip=str(client_ip or "")[:64],
            )
        )

    async def _validate_scope(self, scope_type: str, item_ids: list[str]) -> list[str]:
        if scope_type not in ("all", "items"):
            raise BadRequest("分享范围不合法")
        ids = list(dict.fromkeys(i.strip() for i in item_ids if i and i.strip()))
        if scope_type == "items":
            if not ids or len(ids) > MAX_SHARE_ITEMS:
                raise BadRequest(f"指定素材分享需要 1–{MAX_SHARE_ITEMS} 条素材")
            if len(ids) != len(item_ids):
                raise BadRequest("素材列表不合法")
            rows = list(
                await self.session.scalars(select(TeardownItem.id).where(TeardownItem.id.in_(ids)))
            )
            if len(rows) != len(ids):
                raise BadRequest("部分素材不存在")
        else:
            ids = []
        return ids

    # ---------------- 管理端 ----------------
    async def create_link(
        self, actor: CurrentUser, payload: TeardownShareLinkIn
    ) -> TeardownShareLinkOut:
        scope_type = payload.scope_type.strip() or "all"
        item_ids = await self._validate_scope(scope_type, list(payload.item_ids))
        token = _new_token()
        expires_at = (
            utcnow() + timedelta(hours=int(payload.expires_in_hours))
            if payload.expires_in_hours
            else None
        )
        row = TeardownShareLink(
            id=secrets.token_hex(16),
            token_hash=_hash_token(token),
            label=payload.label.strip()[:120],
            scope_type=scope_type,
            scope_item_ids=item_ids,
            writable=bool(payload.writable),
            expires_at=expires_at,
            created_by=actor.id,
        )
        self.session.add(row)
        self._event(row.id, "created", "writable" if payload.writable else "readonly")
        await self.session.commit()
        out = self._out(row)
        out.token = token
        out.access_url = f"{get_settings().api_prefix}/teardown/shared?token={token}"
        return out

    async def list_links(self) -> list[TeardownShareLinkOut]:
        rows = list(
            await self.session.scalars(
                select(TeardownShareLink).order_by(TeardownShareLink.created_at.desc())
            )
        )
        return [self._out(row) for row in rows]

    async def get_link(self, link_id: str) -> TeardownShareLinkDetailOut:
        row = await self.session.get(TeardownShareLink, link_id)
        if row is None:
            raise NotFound("分享链接不存在")
        events = list(
            await self.session.scalars(
                select(TeardownShareEvent)
                .where(TeardownShareEvent.link_id == link_id)
                .order_by(TeardownShareEvent.created_at.desc())
                .limit(100)
            )
        )
        base = self._out(row)
        return TeardownShareLinkDetailOut(
            **base.model_dump(),
            events=[
                TeardownShareEventOut(
                    event=e.event,
                    detail=e.detail or "",
                    client_ip=e.client_ip or "",
                    created_at=e.created_at,
                )
                for e in events
            ],
        )

    async def revoke_link(self, actor: CurrentUser, link_id: str) -> TeardownShareLinkOut:
        row = await self.session.get(TeardownShareLink, link_id)
        if row is None:
            raise NotFound("分享链接不存在")
        if row.revoked_at is None:
            row.revoked_at = utcnow()
            self._event(link_id, "revoked", f"by {actor.id}")
            await self.session.commit()
        return self._out(row)

    async def create_ticket(
        self, actor: CurrentUser, payload: TeardownEntryTicketIn
    ) -> TeardownEntryTicketOut:
        scope_type = payload.scope_type.strip() or "all"
        item_ids = await self._validate_scope(scope_type, list(payload.item_ids))
        seconds = max(1, min(60, int(payload.expires_sec or 60)))
        ticket = _new_token()
        expires = utcnow() + timedelta(seconds=seconds)
        self.session.add(
            TeardownEntryTicket(
                ticket_hash=_hash_token(ticket),
                owner_id=actor.id,
                scope_type=scope_type,
                scope_item_ids=item_ids,
                expires_at=expires,
            )
        )
        await self.session.commit()
        return TeardownEntryTicketOut(
            ticket=ticket,
            expires_at=expires,
            scope_type=scope_type,
            item_ids=item_ids,
            owner_id=actor.id,
        )

    async def exchange_ticket(
        self, actor: CurrentUser, ticket: str
    ) -> TeardownEntryTicketExchangeOut:
        token = (ticket or "").strip()
        if not token:
            raise BadRequest("缺少入口票据")
        row = await self.session.scalar(
            select(TeardownEntryTicket).where(TeardownEntryTicket.ticket_hash == _hash_token(token))
        )
        if row is None:
            raise NotFound("入口票据不存在或已失效")
        expires = _as_utc(row.expires_at)
        if expires is not None and expires <= utcnow():
            raise Forbidden("入口票据已过期")
        if row.used_at is not None:
            raise Conflict("入口票据已使用，不能重复兑换")
        if row.owner_id and actor.id != row.owner_id:
            raise Forbidden("入口票据只能由创建账号或其已配对设备兑换")
        row.used_at = utcnow()
        row.used_by = actor.id
        await self.session.commit()
        redirect = "/teardown/library"
        if row.scope_type == "items" and row.scope_item_ids:
            redirect += "?items=" + ",".join(str(i) for i in row.scope_item_ids)
        return TeardownEntryTicketExchangeOut(
            owner_id=row.owner_id,
            scope_type=row.scope_type or "all",
            item_ids=list(row.scope_item_ids or []),
            redirect=redirect,
            link_id="",
        )

    # ---------------- 公开访问（token 解析范围） ----------------
    async def _active_link(
        self, token: str, *, client_ip: str = "", event: str = "used", detail: str = ""
    ) -> TeardownShareLink:
        row = await self.session.scalar(
            select(TeardownShareLink).where(TeardownShareLink.token_hash == _hash_token(token))
        )
        if row is None:
            raise NotFound("分享链接不存在或已失效")
        if row.revoked_at is not None:
            self._event(row.id, "rejected", "已撤销", client_ip)
            await self.session.commit()
            raise Forbidden("分享链接已撤销")
        expires = _as_utc(row.expires_at)
        if expires is not None and expires <= utcnow():
            self._event(row.id, "rejected", "已过期", client_ip)
            await self.session.commit()
            raise Forbidden("分享链接已过期")
        row.last_used_at = utcnow()
        row.use_count = int(row.use_count or 0) + 1
        if event:
            self._event(row.id, event, detail, client_ip)
        await self.session.commit()
        return row

    @staticmethod
    def _in_scope(row: TeardownShareLink, item: CreativeItemOut) -> bool:
        # 「全部」范围与列表视图一致：只包含有拆解报告的素材，未拆解条目不对外可见/可改
        if (row.scope_type or "all") == "all":
            return item.report_count > 0
        return item.id in set(row.scope_item_ids or [])

    async def shared_view(self, token: str, client_ip: str = "") -> TeardownSharedViewOut:
        row = await self._active_link(token, client_ip=client_ip)
        service = TeardownService(self.session)
        all_items = await service.list_items()
        if (row.scope_type or "all") == "all":
            items = [i for i in all_items if i.report_count > 0]
        else:
            wanted = list(dict.fromkeys(str(i) for i in (row.scope_item_ids or [])))
            by_id = {i.id: i for i in all_items}
            items = [by_id[i] for i in wanted if i in by_id]
        return TeardownSharedViewOut(
            link_id=row.id,
            label=row.label or "",
            scope_type=row.scope_type or "all",
            writable=bool(row.writable),
            expires_at=_as_utc(row.expires_at),
            items=items,
        )

    async def shared_item(self, token: str, item_id: str, client_ip: str = "") -> CreativeItemOut:
        row = await self._active_link(token, client_ip=client_ip)
        item = await TeardownService(self.session).get_item(item_id)
        if not self._in_scope(row, item):
            raise Forbidden("该素材不在分享范围内")
        return item

    async def shared_classify(
        self,
        token: str,
        item_id: str,
        payload: ClassificationIn,
        client_ip: str = "",
    ) -> TeardownShareClassifyOut:
        row = await self._active_link(token, client_ip=client_ip, event="")
        if not row.writable:
            raise Forbidden("该分享链接为只读")
        service = TeardownService(self.session)
        item = await service.get_item(item_id)
        if not self._in_scope(row, item):
            raise Forbidden("该素材不在分享范围内")
        updated = await service.classify_item(item_id, payload)
        self._event(row.id, "write", f"classify {item_id}", client_ip)
        await self.session.commit()
        return TeardownShareClassifyOut(item=updated)
