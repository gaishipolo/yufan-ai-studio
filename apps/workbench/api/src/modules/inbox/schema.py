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
    count: int = Field(default=0, description="未读总数 = 未读消息 + 待处理待办")
    messages: int = Field(default=0, description="未读消息数")
    todos: int = Field(default=0, description="待处理待办数")


InboxTodoStatus = Literal["pending", "done", "cancelled"]
InboxRecentKind = Literal["message", "todo"]


class InboxTodoOut(CamelModel):
    id: str = Field(description="待办 ID")
    title: str = Field(description="待办标题")
    body: str = Field(default="", description="说明")
    link_url: str | None = Field(default=None, description="点击跳转的站内路径")
    source: str = Field(default="", description="来源：task_order 等")
    task_order_id: str | None = Field(default=None, description="关联任务单 ID")
    step_id: str | None = Field(default=None, description="关联任务单步骤 ID")
    status: InboxTodoStatus = Field(default="pending", description="pending / done / cancelled")
    created_at: UtcDateTime = Field(description="创建时间（UTC）")
    done_at: UtcDateTime | None = Field(default=None, description="完成时间；未完成为 null")


class InboxRecentItemOut(CamelModel):
    kind: InboxRecentKind = Field(description="条目类型：message 未读消息 / todo 待处理待办")
    id: str = Field(description="消息或待办的 ID")
    title: str = Field(description="标题")
    source: str = Field(default="", description="来源")
    created_at: UtcDateTime = Field(description="创建时间（UTC）")
    link_url: str | None = Field(default=None, description="点击跳转的站内路径（可选）")


class InboxSummaryOut(CamelModel):
    count: int = Field(default=0, description="未读总数 = 未读消息 + 待处理待办")
    unread_messages: int = Field(default=0, description="未读消息数")
    pending_todos: int = Field(default=0, description="待处理待办数")
    recent: list[InboxRecentItemOut] = Field(
        default_factory=list,
        description="最近 3 条未读（未读消息 + 待处理待办，按时间倒序）",
    )


class InboxReadAllOut(CamelModel):
    updated: int = Field(default=0, description="本次标记为已读的条数")


class InboxSendIn(CamelModel):
    recipient_ids: list[str] = Field(
        min_length=1, max_length=500, description="接收人用户 ID 列表（自动去重）"
    )
    title: str = Field(min_length=1, max_length=200, description="标题")
    body: str = Field(default="", max_length=4000, description="正文")
    feishu_urgent: bool = Field(
        default=False, description="是否同时发飞书应用内加急（未绑定飞书的收件人自动跳过）"
    )


class InboxRecipientOut(CamelModel):
    id: str = Field(description="用户 ID")
    username: str = Field(description="登录账号")
    display_name: str = Field(description="显示名")
    job_roles: list[str] = Field(default_factory=list, description="岗位")
    role_names: list[str] = Field(default_factory=list, description="所属角色名")


class InboxRecipientRoleOut(CamelModel):
    id: str = Field(description="角色 ID")
    code: str = Field(description="角色标识")
    name: str = Field(description="角色名")


def _default_channels() -> list[InboxChannel]:
    return ["inbox"]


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
        default_factory=_default_channels,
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


class InboxServiceTodoIn(CamelModel):
    user_id: str = Field(min_length=1, max_length=32, description="收件人用户 ID")
    title: str = Field(min_length=1, max_length=200, description="待办标题")
    body: str = Field(default="", max_length=4000, description="说明")
    link_url: str | None = Field(
        default=None, max_length=512, description="点击跳转的站内路径"
    )
    source: str = Field(default="", max_length=32, description="来源：teardown 等")
    ref_key: str = Field(
        min_length=1,
        max_length=80,
        description="业务幂等/关闭键：同 source + ref_key + user_id 为同一条待办",
    )


class InboxServiceTodoOut(CamelModel):
    id: str = Field(description="待办 ID")


class InboxServiceTodoCloseIn(CamelModel):
    todo_id: str | None = Field(
        default=None, max_length=32, description="按待办 ID 关闭（与 source+refKey 二选一）"
    )
    source: str = Field(default="", max_length=32, description="来源")
    ref_key: str = Field(default="", max_length=80, description="业务幂等/关闭键")
    user_id: str | None = Field(
        default=None, max_length=32, description="可选：只关闭该用户的待办"
    )
    cancelled: bool = Field(
        default=False, description="true=取消（流程撤销），false=完成"
    )


class InboxServiceTodoCloseOut(CamelModel):
    closed: int = Field(default=0, description="本次关闭的待办条数")


class InboxServiceRecipientsIn(CamelModel):
    permission_codes: list[str] = Field(
        default_factory=list, max_length=20, description="按权限码取启用用户（任一命中）"
    )
    names: list[str] = Field(
        default_factory=list, max_length=100, description="按姓名/账号精确匹配启用用户"
    )
    exclude_user_ids: list[str] = Field(
        default_factory=list, max_length=100, description="排除的用户 ID"
    )


class InboxRecipientRefOut(CamelModel):
    id: str = Field(description="用户 ID")
    name: str = Field(default="", description="显示名或账号")
    username: str = Field(default="", description="登录账号（按名字解析时返回）")


class InboxServiceRecipientsOut(CamelModel):
    items: list[InboxRecipientRefOut] = Field(default_factory=list)
