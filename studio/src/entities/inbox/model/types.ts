import type {
  InboxMessageOut,
  InboxNotificationOut,
  InboxReadAllOut,
  InboxRecentItemOut,
  InboxRecipientOut,
  InboxRecipientRoleOut,
  InboxSendIn,
  InboxSummaryOut,
  InboxTodoOut,
  InboxUnreadCountOut,
} from '@/shared/api/schema';

/** 站内信与待办（实体层）：类型一律取自生成的契约，不在这里重抄字段 */

export type InboxMessage = InboxMessageOut;
export type InboxTodo = InboxTodoOut;
export type InboxRecentItem = InboxRecentItemOut;
export type InboxSummary = InboxSummaryOut;
export type InboxUnreadCount = InboxUnreadCountOut;
export type InboxReadAll = InboxReadAllOut;
export type InboxNotification = InboxNotificationOut;
export type InboxSendPayload = InboxSendIn;
export type InboxRecipient = InboxRecipientOut;
export type InboxRecipientRole = InboxRecipientRoleOut;

/** 待办筛选：pending 待处理 / done 已完成 */
export type InboxTodoFilter = 'pending' | 'done';

export interface InboxMessageListParams {
  page?: number;
  pageSize?: number;
  unreadOnly?: boolean;
}

export interface InboxTodoListParams {
  page?: number;
  pageSize?: number;
  status?: InboxTodoFilter;
}

export interface InboxRecipientListParams {
  keyword?: string;
  roleId?: string;
  page?: number;
  pageSize?: number;
}
