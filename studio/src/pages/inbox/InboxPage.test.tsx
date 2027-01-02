import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccessProvider } from '@/shared/access/AccessProvider';
import { createRegistry, defineModule } from '@/shared/registry';
import { RegistryProvider } from '@/shared/registry/RegistryProvider';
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
    lastRecipientParams: undefined as unknown,
    lastRecipientEnabled: undefined as boolean | undefined,
    lastRolesEnabled: undefined as boolean | undefined,
    recipients: {
      data: { items: [] as unknown[], total: 0, page: 1, pageSize: 20 },
      isLoading: false,
      isError: false,
      error: null as unknown,
      isFetching: false,
      refetch: vi.fn(),
    },
    recipientRoles: { data: [] as unknown[] },
    sendMessage: { mutateAsync: vi.fn(), isPending: false },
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
  useInboxRecipients: (params: unknown, enabled?: boolean) => {
    state.lastRecipientParams = params;
    state.lastRecipientEnabled = enabled;
    return state.recipients;
  },
  useInboxRecipientRoles: (enabled?: boolean) => {
    state.lastRolesEnabled = enabled;
    return state.recipientRoles;
  },
  useSendInboxMessage: () => state.sendMessage,
}));

vi.mock('@/shared/lib/toast', () => ({ toast: vi.fn() }));

function LocationProbe() {
  const location = useLocation();
  return <div>{location.pathname + location.search}</div>;
}

const stubLoad = () => Promise.resolve({ default: () => null });
const TEST_REGISTRY = createRegistry(
  [
    defineModule({
      id: 'inbox',
      routes: [{ path: 'messages', load: stubLoad }],
    }),
    defineModule({
      id: 'teardown',
      product: 'teardown',
      routes: [
        { path: 'teardown/compliance', load: stubLoad },
        { path: 'teardown/work-orders/:workOrderId', load: stubLoad },
        { path: 'teardown/scripts/:scriptId', load: stubLoad },
      ],
    }),
  ],
  [
    { id: 'ai', label: 'AI 工作台', home: '/tasks', order: 1 },
    { id: 'teardown', label: '创意拆解', home: '/teardown/compliance', order: 2 },
  ],
);

function renderPage(
  initialEntry = '/messages',
  permissions: string[] = ['page:inbox', 'inbox:read'],
) {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AccessProvider subject={{ id: 'u_001', name: '老大', roles: ['admin'], permissions }}>
        <RegistryProvider registry={TEST_REGISTRY}>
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
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </RegistryProvider>
      </AccessProvider>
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
    state.lastRecipientParams = undefined;
    state.lastRecipientEnabled = undefined;
    state.lastRolesEnabled = undefined;
    state.recipients = {
      data: { items: [], total: 0, page: 1, pageSize: 20 },
      isLoading: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: vi.fn(),
    };
    state.recipientRoles = { data: [] };
    state.sendMessage = { mutateAsync: vi.fn(), isPending: false };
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
    // 没有 inbox:send 权限：不显示发布入口，也不请求选人数据
    expect(screen.queryByRole('button', { name: '发布消息' })).not.toBeInTheDocument();
    expect(state.lastRecipientEnabled).toBeUndefined();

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

  it('有 inbox:send 权限时可发布消息：选人、角色筛选、填写内容与飞书加急', async () => {
    const user = userEvent.setup();
    state.recipients.data = {
      items: [
        {
          id: 'u_002',
          username: 'xiaolin',
          displayName: '小林',
          jobRoles: ['editor'],
          roleNames: ['内容编辑'],
        },
      ],
      total: 1,
      page: 1,
      pageSize: 20,
    };
    state.recipientRoles.data = [{ id: 'r_editor', code: 'editor', name: '内容编辑' }];
    state.sendMessage.mutateAsync = vi.fn().mockResolvedValue({
      messageId: 'm_new',
      delivered: 1,
      feishuUrgent: { requested: 1, delivered: 1, skipped: 0, failed: 0, errors: [] },
    });
    renderPage('/messages', ['page:inbox', 'inbox:read', 'inbox:send']);

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(state.lastRecipientEnabled).toBeUndefined();
    await user.click(screen.getByRole('button', { name: '发布消息' }));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(state.lastRolesEnabled).toBe(true);
    expect(state.lastRecipientEnabled).toBe(true);
    expect(state.lastRecipientParams).toMatchObject({ page: 1, pageSize: 20 });

    await user.click(await screen.findByRole('checkbox', { name: /小林/ }));
    expect(screen.getByText('已选 1 人')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('按角色筛选'), 'r_editor');
    expect(state.lastRecipientParams).toMatchObject({ roleId: 'r_editor', page: 1 });

    await user.type(screen.getByLabelText(/标题/), '明天下午三点开会');
    await user.type(screen.getByLabelText('正文'), '请准时参加');
    await user.click(screen.getByRole('checkbox', { name: /飞书应用内加急/ }));
    await user.click(screen.getByRole('button', { name: '发布' }));

    expect(state.sendMessage.mutateAsync).toHaveBeenCalledWith({
      recipientIds: ['u_002'],
      title: '明天下午三点开会',
      body: '请准时参加',
      feishuUrgent: true,
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('消息展开后：linkUrl 命中已注册路由时显示查看详情并跳转', async () => {
    const user = userEvent.setup();
    state.messages.data = {
      items: [{ ...MESSAGE_UNREAD, linkUrl: '/teardown/scripts/s-1' }, MESSAGE_READ],
      total: 2,
      page: 1,
      pageSize: 10,
    };
    renderPage();
    await user.click(screen.getByRole('button', { name: /任务单已完成：春季新品/ }));
    const open = screen.getByRole('button', { name: '查看详情' });
    expect(open).toBeInTheDocument();
    await user.click(open);
    expect(await screen.findByText('/teardown/scripts/s-1')).toBeInTheDocument();
  });

  it('消息 linkUrl 未命中已注册路由（任务单旧链接）时不显示查看详情', async () => {
    const user = userEvent.setup();
    state.messages.data = {
      items: [MESSAGE_UNREAD],
      total: 1,
      page: 1,
      pageSize: 10,
    };
    renderPage();
    await user.click(screen.getByRole('button', { name: /任务单已完成：春季新品/ }));
    expect(screen.queryByRole('button', { name: '查看详情' })).not.toBeInTheDocument();
    expect(screen.getByText('/messages')).toBeInTheDocument();
  });

  it('消息没有 linkUrl 时展开不显示查看详情', async () => {
    const user = userEvent.setup();
    state.messages.data = { items: [MESSAGE_READ], total: 1, page: 1, pageSize: 10 };
    renderPage();
    await user.click(screen.getByRole('button', { name: /已读的旧消息/ }));
    expect(screen.queryByRole('button', { name: '查看详情' })).not.toBeInTheDocument();
  });

  it('待办有 linkUrl 时显示去处理并跳到对应站内页', async () => {
    const user = userEvent.setup();
    state.todos.data = {
      items: [
        {
          id: 't_link',
          title: '卡审待处理 · 通勤外套',
          body: '送审单 Q0001 已提交',
          source: 'teardown',
          linkUrl: '/teardown/compliance',
          status: 'pending',
          createdAt: new Date(Date.now() - 60_000).toISOString(),
          doneAt: null,
        },
      ],
      total: 1,
      page: 1,
      pageSize: 10,
    };
    renderPage('/messages?tab=todos');
    await user.click(screen.getByRole('button', { name: '去处理' }));
    expect(await screen.findByText('/teardown/compliance')).toBeInTheDocument();
    expect(state.completeTodo.mutate).not.toHaveBeenCalled();
  });

  it('待办 linkUrl 未命中已注册路由（任务单旧链接）时不显示去处理', () => {
    state.todos.data = {
      items: [
        {
          id: 't_legacy',
          title: '处理任务单步骤',
          body: '',
          source: 'task_order',
          linkUrl: '/task-orders/o_1',
          status: 'pending',
          createdAt: new Date(Date.now() - 60_000).toISOString(),
          doneAt: null,
        },
      ],
      total: 1,
      page: 1,
      pageSize: 10,
    };
    renderPage('/messages?tab=todos');
    expect(screen.getByText('处理任务单步骤')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '去处理' })).not.toBeInTheDocument();
  });
});
