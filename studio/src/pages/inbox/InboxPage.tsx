import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Bell, Check, ListTodo, RotateCcw, Send } from 'lucide-react';
import { SendMessageModal } from '@/features/inbox/SendMessageModal';
import {
  useCompleteTodo,
  useInboxMessages,
  useInboxSummary,
  useInboxTodos,
  useMarkAllMessagesRead,
  useMarkMessageRead,
  useReopenTodo,
} from '@/entities/inbox/api/inbox.queries';
import type { InboxMessage, InboxTodo, InboxTodoFilter } from '@/entities/inbox/model/types';
import { useCan } from '@/shared/access/use-access';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { isKnownRoutePath } from '@/shared/registry/products';
import { useOptionalRegistry } from '@/shared/registry/use-registry';
import {
  Button,
  EmptyState,
  ErrorState,
  Notice,
  PageHeader,
  Pager,
  Segmented,
  Skeleton,
  Tabs,
} from '@/shared/ui';

const PAGE_SIZE = 10;

type InboxTab = 'messages' | 'todos';

/**
 * 消息与待办：站内信 + 待办统一收件箱。
 *
 * - 消息页签：收件箱分页列表，点未读消息即标记已读并展开正文；右上角「全部已读」。
 * - 待办页签：按「待处理 / 已完成」筛选，可直接完成或重新打开。
 * 入口在顶栏铃铛（「查看全部」以及最近未读条目），因此不占侧栏导航。
 */
export default function InboxPage() {
  const navigate = useNavigate();
  const registry = useOptionalRegistry();
  const [searchParams, setSearchParams] = useSearchParams();
  const resolveLink = (url: string | null | undefined): string | undefined =>
    registry && url && isKnownRoutePath(registry.routes, url) ? url : undefined;
  const tab: InboxTab = searchParams.get('tab') === 'todos' ? 'todos' : 'messages';

  const [messagePage, setMessagePage] = useState(1);
  const [todoPage, setTodoPage] = useState(1);
  const [todoStatus, setTodoStatus] = useState<InboxTodoFilter>('pending');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [sendOpen, setSendOpen] = useState(false);
  const canSend = useCan('inbox:send');

  const summary = useInboxSummary(true);
  const messagesQuery = useInboxMessages(
    { page: messagePage, pageSize: PAGE_SIZE },
    tab === 'messages',
  );
  const todosQuery = useInboxTodos(
    { page: todoPage, pageSize: PAGE_SIZE, status: todoStatus },
    tab === 'todos',
  );

  const markRead = useMarkMessageRead();
  const markAllRead = useMarkAllMessagesRead();
  const completeTodo = useCompleteTodo();
  const reopenTodo = useReopenTodo();

  const unreadMessages = summary.data?.unreadMessages ?? 0;
  const pendingTodos = summary.data?.pendingTodos ?? 0;

  const changeTab = (next: InboxTab) => {
    setSearchParams(next === 'todos' ? { tab: 'todos' } : {});
  };

  const changeTodoStatus = (next: InboxTodoFilter) => {
    setTodoStatus(next);
    setTodoPage(1);
  };

  const toggleMessage = (message: InboxMessage) => {
    setExpandedId((current) => (current === message.id ? null : message.id));
    if (!message.readAt) markRead.mutate(message.id);
  };

  const actionError =
    markRead.error ?? markAllRead.error ?? completeTodo.error ?? reopenTodo.error;

  return (
    <>
      <PageHeader
        title="消息与待办"
        actions={
          canSend || tab === 'messages' ? (
            <>
              {canSend && (
                <Button
                  size="sm"
                  variant="secondary"
                  icon={<Send size={13} aria-hidden />}
                  onClick={() => setSendOpen(true)}
                >
                  发布消息
                </Button>
              )}
              {tab === 'messages' && (
                <Button
                  size="sm"
                  variant="secondary"
                  loading={markAllRead.isPending}
                  disabled={unreadMessages === 0 || markAllRead.isPending}
                  onClick={() => markAllRead.mutate()}
                >
                  全部已读
                </Button>
              )}
            </>
          ) : undefined
        }
      />

      <Tabs<InboxTab>
        items={[
          { value: 'messages', label: '消息', count: unreadMessages },
          { value: 'todos', label: '待办', count: pendingTodos },
        ]}
        value={tab}
        onChange={changeTab}
        className="mb-4 mt-4"
      />

      {actionError && (
        <Notice tone="error" className="mb-3">
          {actionError instanceof Error ? actionError.message : '操作失败，请稍后重试'}
        </Notice>
      )}

      {tab === 'messages' ? (
        <section
          aria-label="消息列表"
          className="overflow-hidden rounded-card border border-line-soft bg-panel"
        >
          {messagesQuery.isLoading ? (
            <div className="space-y-3 p-4">
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-4 w-3/5" />
            </div>
          ) : messagesQuery.isError ? (
            <ErrorState
              title="消息加载失败"
              error={messagesQuery.error}
              onRetry={() => void messagesQuery.refetch()}
              retrying={messagesQuery.isFetching}
            />
          ) : (messagesQuery.data?.items.length ?? 0) === 0 ? (
            <EmptyState icon={<Bell size={22} aria-hidden />} title="暂无消息" />
          ) : (
            <ul className="divide-y divide-line-soft">
              {(messagesQuery.data?.items ?? []).map((message) => {
                const target = resolveLink(message.linkUrl);
                return (
                  <li key={message.id}>
                    <MessageRow
                      message={message}
                      expanded={expandedId === message.id}
                      onToggle={() => toggleMessage(message)}
                      onOpen={target ? () => navigate(target) : undefined}
                    />
                  </li>
                );
              })}
            </ul>
          )}
          <Pager
            page={messagesQuery.data?.page ?? 1}
            totalPages={Math.ceil((messagesQuery.data?.total ?? 0) / PAGE_SIZE)}
            busy={messagesQuery.isFetching}
            onChange={setMessagePage}
          />
        </section>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-center">
            <Segmented<InboxTodoFilter>
              className="max-sm:w-full"
              aria-label="待办状态"
              options={[
                { value: 'pending', label: '待处理' },
                { value: 'done', label: '已完成' },
              ]}
              value={todoStatus}
              onChange={changeTodoStatus}
            />
          </div>
          <section
            aria-label="待办列表"
            className="overflow-hidden rounded-card border border-line-soft bg-panel"
          >
            {todosQuery.isLoading ? (
              <div className="space-y-3 p-4">
                <Skeleton className="h-4 w-1/2" />
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-4 w-2/5" />
              </div>
            ) : todosQuery.isError ? (
              <ErrorState
                title="待办加载失败"
                error={todosQuery.error}
                onRetry={() => void todosQuery.refetch()}
                retrying={todosQuery.isFetching}
              />
            ) : (todosQuery.data?.items.length ?? 0) === 0 ? (
              <EmptyState
                icon={<ListTodo size={22} aria-hidden />}
                title={todoStatus === 'pending' ? '没有待处理待办' : '还没有已完成的待办'}
              />
            ) : (
              <ul className="divide-y divide-line-soft">
                {(todosQuery.data?.items ?? []).map((todo) => {
                  const target = resolveLink(todo.linkUrl);
                  return (
                    <TodoRow
                      key={todo.id}
                      todo={todo}
                      completing={completeTodo.isPending && completeTodo.variables === todo.id}
                      reopening={reopenTodo.isPending && reopenTodo.variables === todo.id}
                      onComplete={() => completeTodo.mutate(todo.id)}
                      onReopen={() => reopenTodo.mutate(todo.id)}
                      onOpen={target ? () => navigate(target) : undefined}
                    />
                  );
                })}
              </ul>
            )}
            <Pager
              page={todosQuery.data?.page ?? 1}
              totalPages={Math.ceil((todosQuery.data?.total ?? 0) / PAGE_SIZE)}
              busy={todosQuery.isFetching}
              onChange={setTodoPage}
            />
          </section>
        </>
      )}

      {sendOpen && <SendMessageModal onClose={() => setSendOpen(false)} />}
    </>
  );
}

function MessageRow({
  message,
  expanded,
  onToggle,
  onOpen,
}: {
  message: InboxMessage;
  expanded: boolean;
  onToggle: () => void;
  onOpen?: () => void;
}) {
  const unread = !message.readAt;
  return (
    <div>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="flex w-full items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-panel-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/70"
      >
        <span
          aria-hidden
          className={cn(
            'mt-1.5 h-2 w-2 shrink-0 rounded-full',
            unread ? 'bg-danger' : 'bg-transparent',
          )}
        />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-3">
            <span
              className={cn(
                'min-w-0 truncate text-body text-ink',
                unread ? 'font-semibold' : 'font-normal',
              )}
            >
              {message.title}
            </span>
            <span className="shrink-0 text-micro tabular-nums text-ink-mute">
              {formatDateTime(message.createdAt)}
            </span>
          </span>
          {message.body && (
            <span
              className={cn(
                'mt-1 block text-meta leading-relaxed text-ink-soft',
                expanded ? 'whitespace-pre-wrap break-words' : 'line-clamp-1 text-ink-mute',
              )}
            >
              {message.body}
            </span>
          )}
        </span>
      </button>
      {expanded && message.linkUrl && onOpen && (
        <div className="px-4 pb-3 pl-9">
          <Button size="sm" variant="secondary" onClick={onOpen}>
            查看详情
          </Button>
        </div>
      )}
    </div>
  );
}

function TodoRow({
  todo,
  completing,
  reopening,
  onComplete,
  onReopen,
  onOpen,
}: {
  todo: InboxTodo;
  completing: boolean;
  reopening: boolean;
  onComplete: () => void;
  onReopen: () => void;
  onOpen?: () => void;
}) {
  const done = todo.status === 'done';
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className={cn('text-body text-ink', done && 'text-ink-mute')}>{todo.title}</p>
        {todo.body && (
          <p className="mt-0.5 whitespace-pre-wrap break-words text-meta text-ink-mute">
            {todo.body}
          </p>
        )}
        <p className="mt-1 text-micro tabular-nums text-ink-mute">
          {done && todo.doneAt
            ? `完成于 ${formatDateTime(todo.doneAt)}`
            : `创建于 ${formatDateTime(todo.createdAt)}`}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {todo.linkUrl && onOpen && (
          <Button size="sm" variant="ghost" onClick={onOpen}>
            去处理
          </Button>
        )}
        {done ? (
          <Button
            size="sm"
            variant="ghost"
            icon={<RotateCcw size={13} aria-hidden />}
            loading={reopening}
            disabled={reopening}
            onClick={onReopen}
          >
            重新打开
          </Button>
        ) : (
          <Button
            size="sm"
            variant="secondary"
            icon={<Check size={13} aria-hidden />}
            loading={completing}
            disabled={completing}
            onClick={onComplete}
          >
            完成
          </Button>
        )}
      </div>
    </li>
  );
}
