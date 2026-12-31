import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { inboxApi } from './inbox.api';
import type {
  InboxMessageListParams,
  InboxRecipientListParams,
  InboxSendPayload,
  InboxTodoListParams,
} from '../model/types';

/** 查询键：`inbox` 命名空间，任何写操作整体失效即可（消息、待办、汇总互相关联） */
export const inboxKeys = {
  all: ['inbox'] as const,
  summary: ['inbox', 'summary'] as const,
  messages: (params: InboxMessageListParams) => ['inbox', 'messages', params] as const,
  todos: (params: InboxTodoListParams) => ['inbox', 'todos', params] as const,
  recipients: (params: InboxRecipientListParams) => ['inbox', 'recipients', params] as const,
  recipientRoles: ['inbox', 'recipient-roles'] as const,
};

const POLL_INTERVAL_MS = 30_000;

/**
 * 铃铛汇总（未读总数 + 最近 3 条）。
 *
 * 顶栏常驻，30 秒轮询一次；切回窗口也会刷新。权限不足时不请求（enabled 由调用方按 inbox:read 传入）。
 */
export function useInboxSummary(enabled = true) {
  return useQuery({
    queryKey: inboxKeys.summary,
    queryFn: () => inboxApi.summary(),
    enabled,
    staleTime: 10_000,
    refetchInterval: POLL_INTERVAL_MS,
  });
}

export function useInboxMessages(params: InboxMessageListParams, enabled = true) {
  return useQuery({
    queryKey: inboxKeys.messages(params),
    queryFn: () => inboxApi.messages(params),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 5_000,
  });
}

export function useInboxTodos(params: InboxTodoListParams, enabled = true) {
  return useQuery({
    queryKey: inboxKeys.todos(params),
    queryFn: () => inboxApi.todos(params),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 5_000,
  });
}

/** 可选接收人：只在发布弹窗打开时查询，搜索/切角色/翻页保留上一页数据 */
export function useInboxRecipients(params: InboxRecipientListParams, enabled = true) {
  return useQuery({
    queryKey: inboxKeys.recipients(params),
    queryFn: () => inboxApi.recipients(params),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });
}

/** 接收人角色筛选项：只在发布弹窗打开时查询 */
export function useInboxRecipientRoles(enabled = true) {
  return useQuery({
    queryKey: inboxKeys.recipientRoles,
    queryFn: () => inboxApi.recipientRoles(),
    enabled,
    staleTime: 60_000,
  });
}

/** 所有写操作成功后整体失效 inbox 命名空间：列表与铃铛计数同时刷新 */
function useInvalidateInbox() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: inboxKeys.all });
  };
}

export function useSendInboxMessage() {
  const invalidate = useInvalidateInbox();
  return useMutation({
    mutationFn: (payload: InboxSendPayload) => inboxApi.sendMessage(payload),
    onSuccess: invalidate,
  });
}

export function useMarkMessageRead() {
  const invalidate = useInvalidateInbox();
  return useMutation({
    mutationFn: (id: string) => inboxApi.markRead(id),
    onSuccess: invalidate,
  });
}

export function useMarkAllMessagesRead() {
  const invalidate = useInvalidateInbox();
  return useMutation({
    mutationFn: () => inboxApi.markAllRead(),
    onSuccess: invalidate,
  });
}

export function useCompleteTodo() {
  const invalidate = useInvalidateInbox();
  return useMutation({
    mutationFn: (id: string) => inboxApi.completeTodo(id),
    onSuccess: invalidate,
  });
}

export function useReopenTodo() {
  const invalidate = useInvalidateInbox();
  return useMutation({
    mutationFn: (id: string) => inboxApi.reopenTodo(id),
    onSuccess: invalidate,
  });
}
