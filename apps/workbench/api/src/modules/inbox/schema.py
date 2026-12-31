"""站内信模块出入参（camelCase 自动转换）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

InboxKind = Literal["system", "direct"]
InboxChannel = Literal["inbox", "feishu_urgent"]


class InboxMessageOut(CamelModel):
    id: str = Field(description="消息 ID")
    kind: InboxKind = Field(default="system", description="消息类型：system / direct")
    sender_id: str | None = Field(
        default=None, description="发件人用户 ID；系统通知为 null"
    )
    sender_name: str = Field(default="", description="发件人显示名")
    title: str = Field(description="标题")
    body: str = Field(default="", description="正文")
    source: str = Field(default="", description="来源产品：workbench / creative 等")
    link_url: str | None = Field(
        default=None, description="点击消息要打开的站内链接（可选）"
    )
    created_at: UtcDateTime = Field(description="发送时间（UTC）")
    read_at: UtcDateTime | None = Field(
        default=None, description="已读时间；未读为 null"
    )


class InboxUnreadCountOut(CamelModel):
    count: int = Field(default=0, description="未读消息数")


class InboxReadAllOut(CamelModel):
    updated: int = Field(default=0, description="本次标记为已读的条数")


class InboxNotificationIn(CamelModel):
    recipient_ids: list[str] = Field(
        min_length=1, max_length=500, description="收件人用户 ID 列表（自动去重）"
    )
    title: str = Field(min_length=1, max_length=200, description="标题")
    body: str = Field(default="", max_length=4000, description="正文")
    link_url: str | None = Field(
        default=None, max_length=512, description="点击消息要打开的站内链接（可选）"
    )
    source: str = Field(default="", max_length=32, description="来源产品：workbench / creative 等")
    kind: InboxKind = Field(default="system", description="消息类型，默认 system")
    sender_id: str | None = Field(
        default=None, max_length=32, description="发件人用户 ID（服务间调用可选）"
    )
    sender_name: str = Field(
        default="", max_length=64, description="发件人显示名（服务间调用可选）"
    )
    channels: list[InboxChannel] = Field(
        default_factory=lambda: ["inbox"],
        max_length=2,
        description=(
            "通知渠道：inbox=站内信（默认；收件箱是权威记录，始终落库）；"
            "feishu_urgent=额外发飞书应用内加急（未绑定飞书的收件人跳过）"
        ),
    )


class InboxFeishuUrgentOut(CamelModel):
    requested: int = Field(default=0, description="选择飞书加急的收件人数")
    delivered: int = Field(default=0, description="飞书加急成功人数")
    skipped: int = Field(default=0, description="未绑定飞书账号而跳过的人数")
    failed: int = Field(default=0, description="发送或加急失败的人数")
    errors: list[str] = Field(default_factory=list, description="失败原因摘要（最多 5 条）")


class InboxNotificationOut(CamelModel):
    message_id: str = Field(description="创建的消息 ID")
    delivered: int = Field(default=0, description="实际投递的收件人数（去重后）")
    feishu_urgent: InboxFeishuUrgentOut | None = Field(
        default=None, description="飞书加急投递结果；未选该渠道时为 null"
    )
