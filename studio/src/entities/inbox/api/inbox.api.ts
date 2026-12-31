import { api } from '@/shared/api/http';
import type { Page } from '@/shared/api/schema';
import type {
  InboxMessage,
  InboxMessageListParams,
  InboxNotification,
  InboxReadAll,
  InboxRecipient,
  InboxRecipientListParams,
  InboxRecipientRole,
  InboxSendPayload,
  InboxSummary,
  InboxTodo,
  InboxTodoListParams,
} from '../model/types';

/**
 * 消息与待办接口（后端 `apps/workbench/api/src/modules/inbox/router.py`）。
 *
 * 收件箱类接口只作用于当前登录用户自己：云端是主库，创意服经远端代理转发到云端。
 * 基础路径按资源拆开声明（`/inbox` 本身不是端点），便于接口路径契约测试逐条比对。
 */
const messagesBase = '/inbox/messages';
const todosBase = '/inbox/todos';
const recipientsBase = '/inbox/recipients';

export const inboxApi = {
  /** 我的收件箱（分页；unreadOnly 只看未读） */
  messages: (params: InboxMessageListParams = {}) =>
    api.get<Page<InboxMessage>>(messagesBase, params as Record<string, unknown>),

  /** 发布消息通知（需 inbox:send；可选同时发飞书应用内加急） */
  sendMessage: (payload: InboxSendPayload) =>
    api.post<InboxNotification>(messagesBase, payload),

  /** 可选接收人（启用用户，分页，需 inbox:send） */
  recipients: (params: InboxRecipientListParams = {}) =>
    api.get<Page<InboxRecipient>>(recipientsBase, params as Record<string, unknown>),

  /** 接收人角色筛选项（需 inbox:send） */
  recipientRoles: () => api.get<InboxRecipientRole[]>('/inbox/recipient-roles'),

  /** 标记一条消息已读（幂等） */
  markRead: (id: string) => api.post<InboxMessage>(`${messagesBase}/${id}/read`),

  /** 全部消息标记已读 */
  markAllRead: () => api.post<InboxReadAll>(`${messagesBase}/read-all`),

  /** 铃铛汇总：未读总数（消息 + 待办）+ 最近 3 条未读 */
  summary: () => api.get<InboxSummary>('/inbox/summary'),

  /** 我的待办（分页；status 不传 = 全部，不含已取消） */
  todos: (params: InboxTodoListParams = {}) =>
    api.get<Page<InboxTodo>>(todosBase, params as Record<string, unknown>),

  /** 完成待办 */
  completeTodo: (id: string) => api.post<InboxTodo>(`${todosBase}/${id}/complete`),

  /** 重新打开待办 */
  reopenTodo: (id: string) => api.post<InboxTodo>(`${todosBase}/${id}/reopen`),
};
