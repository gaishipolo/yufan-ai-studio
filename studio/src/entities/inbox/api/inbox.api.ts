import { api } from '@/shared/api/http';
import type { Page } from '@/shared/api/schema';
import type {
  InboxMessage,
  InboxMessageListParams,
  InboxReadAll,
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

export const inboxApi = {
  /** 我的收件箱（分页；unreadOnly 只看未读） */
  messages: (params: InboxMessageListParams = {}) =>
    api.get<Page<InboxMessage>>(messagesBase, params as Record<string, unknown>),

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
