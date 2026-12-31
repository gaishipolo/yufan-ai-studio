import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import InboxPage from './InboxPage';

const { state } = vi.hoisted(() => ({
  state: {
    summaryData: { count: 0, unreadMessages: 0, pendingTodos: 0 } as {
      count: number;
      unreadMessages: number;
      pendingTodos: number;
    },
    lastMessageParams: undefined as unknown,
    lastTodoParams: undefined as unknown,
    lastMessageEnabled: undefined as boolean | undefined,
    lastTodoEnabled: undefined as boolean | undefined,
    messages: {
      data: { items: [] as unknown[], total: 0, page: 1, pageSize: 10 },
      isLoading: false,
      isError: false,
      error: null as unknown,
      isFetching: false,
      refetch: vi.fn(),
    },
    todos: {
      data: { items: [] as unknown[], total: 0, page: 1, pageSize: 10 },
      isLoading: false,
      isError: false,
      error: null as unknown,
      isFetching: false,
      refetch: vi.fn(),
    },
    markRead: { mutate: vi.fn(), error: null as unknown },
    markAllRead: { mutate: vi.fn(), error: null as unknown, isPending: false },
    completeTodo: { mutate: vi.fn(), error: null as unknown, isPending: false, variables: undefined as string | undefined },
    reopenTodo: { mutate: vi.fn(), error: null as unknown, isPending: false, variables: undefined as string | undefined },
  },
}));

vi.mock('@/entities/inbox/api/inbox.queries', () => ({
  useInboxSummary: () => ({ data: state.summaryData }),
  useInboxMessages: (params: unknown, enabled?: boolean) => {
    state.lastMessageParams = params;
    state.lastMessageEnabled = enabled;
    return state.messages;
  },
  useInboxTodos: (params: unknown, enabled?: boolean) => {
    state.lastTodoParams = params;
    state.lastTodoEnabled = enabled;
    return state.todos;
  },
  useMarkMessageRead: () => state.markRead,
  useMarkAllMessagesRead: () => state.markAllRead,
  useCompleteTodo: () => state.completeTodo,
  useReopenTodo: () => state.reopenTodo,
}));

function LocationProbe() {
  const location = useLocation();
  return <div>{location.search}</div>;
}

function renderPage(initialEntry = '/messages') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route
          path="/messages"
          element={
            <>
              <InboxPage />
              <LocationProbe />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

const MESSAGE_READ = {
  id: 'm_read',
  kind: 'system',
  title: '已读的旧消息',
  body: '旧消息正文',
  source: 'workbench',
  linkUrl: null,
  createdAt: new Date(Date.now() - 3_600_000).toISOString(),
  readAt: new Date(Date.now() - 1_800_000).toISOString(),
};

const MESSAGE_UNREAD = {
  id: 'm_unread',
  kind: 'system',
  title: '任务单已完成：春季新品',
  body: '点击查看详情正文',
  source: 'workbench',
  linkUrl: '/task-orders/o_1',
  createdAt: new Date(Date.now() - 60_000).toISOString(),
  readAt: null,
};

describe('InboxPage', () => {
  beforeEach(() => {
    state.summaryData = { count: 2, unreadMessages: 1, pendingTodos: 1 };
    state.lastMessageParams = undefined;
    state.lastTodoParams = undefined;
    state.lastMessageEnabled = undefined;
    state.lastTodoEnabled = undefined;
    state.messages = {
      data: { items: [], total: 0, page: 1, pageSize: 10 },
      isLoading: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: vi.fn(),
    };
    state.todos = {
      data: { items: [], total: 0, page: 1, pageSize: 10 },
      isLoading: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: vi.fn(),
    };
    state.markRead = { mutate: vi.fn(), error: null };
    state.markAllRead = { mutate: vi.fn(), error: null, isPending: false };
    state.completeTodo = { mutate: vi.fn(), error: null, isPending: false, variables: undefined };
    state.reopenTodo = { mutate: vi.fn(), error: null, isPending: false, variables: undefined };
  });

  it('默认在消息页签：展示未读/待办计数、消息列表与全部已读', async () => {
    const user = userEvent.setup();
    state.messages.data = { items: [MESSAGE_UNREAD, MESSAGE_READ], total: 2, page: 1, pageSize: 10 };
    renderPage();

    expect(screen.getByRole('heading', { name: '消息与待办' })).toBeInTheDocument();
    const messagesTab = screen.getByRole('button', { name: /^消息/ });
    expect(messagesTab).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /^待办/ })).toBeInTheDocument();
    expect(screen.getByText('任务单已完成：春季新品')).toBeInTheDocument();
    expect(screen.getByText('已读的旧消息')).toBeInTheDocument();
    // 消息页签只请求消息，不请求待办
    expect(state.lastMessageEnabled).toBe(true);
    expect(state.lastTodoEnabled).toBe(false);

    await user.click(screen.getByRole('button', { name: '全部已读' }));
    expect(state.markAllRead.mutate).toHaveBeenCalledTimes(1);

    // 点未读消息：标记已读并展开正文
    await user.click(screen.getByRole('button', { name: /任务单已完成：春季新品/ }));
    expect(state.markRead.mutate).toHaveBeenCalledWith('m_unread');
    // 点已读消息不重复标记
    await user.click(screen.getByRole('button', { name: /已读的旧消息/ }));
    expect(state.markRead.mutate).toHaveBeenCalledTimes(1);
  });

  it('没有未读消息时「全部已读」按钮不可点', () => {
    state.summaryData = { count: 0, unreadMessages: 0, pendingTodos: 0 };
    state.messages.data = { items: [MESSAGE_READ], total: 1, page: 1, pageSize: 10 };
    renderPage();
    expect(screen.getByRole('button', { name: '全部已读' })).toBeDisabled();
  });

  it('切到待办页签：完成待办、切已完成后再重新打开', async () => {
    const user = userEvent.setup();
    const pendingTodo = {
      id: 't_pending',
      title: '写脚本：春季新品',
      body: '按脚本流程推进',
      source: 'task_order',
      taskOrderId: 'o_1',
      stepId: 's_1',
      status: 'pending',
      createdAt: new Date(Date.now() - 60_000).toISOString(),
      doneAt: null,
    };
    const doneTodo = {
      ...pendingTodo,
      id: 't_done',
      title: '已完成的剪辑',
      status: 'done',
      doneAt: new Date(Date.now() - 600_000).toISOString(),
    };
    state.todos.data = { items: [pendingTodo], total: 1, page: 1, pageSize: 10 };
    renderPage();

    await user.click(screen.getByRole('button', { name: /^待办/ }));
    expect(screen.getByText('写脚本：春季新品')).toBeInTheDocument();
    expect(state.lastTodoParams).toMatchObject({ page: 1, pageSize: 10, status: 'pending' });

    await user.click(screen.getByRole('button', { name: /完成/ }));
    expect(state.completeTodo.mutate).toHaveBeenCalledWith('t_pending');

    // 切到已完成后，列表按 status=done 取数
    state.todos.data = { items: [doneTodo], total: 1, page: 1, pageSize: 10 };
    await user.click(screen.getByRole('radio', { name: '已完成' }));
    expect(state.lastTodoParams).toMatchObject({ status: 'done' });
    expect(screen.getByText('已完成的剪辑')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重新打开' }));
    expect(state.reopenTodo.mutate).toHaveBeenCalledWith('t_done');
  });

  it('?tab=todos 直接打开待办页签；空列表给出空状态', () => {
    renderPage('/messages?tab=todos');
    expect(screen.getByRole('button', { name: /^待办/ })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('没有待处理待办')).toBeInTheDocument();
    expect(state.lastTodoParams).toMatchObject({ status: 'pending' });
    expect(state.lastTodoEnabled).toBe(true);
    expect(state.lastMessageEnabled).toBe(false);
  });
});
