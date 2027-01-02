import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccessProvider } from '@/shared/access/AccessProvider';
import { createRegistry, defineModule } from '@/shared/registry';
import { RegistryProvider } from '@/shared/registry/RegistryProvider';
import { NotificationBell } from './NotificationBell';

const { state } = vi.hoisted(() => ({
  state: {
    summary: { data: undefined as unknown },
    enabled: false,
    markRead: vi.fn(),
  },
}));

vi.mock('@/entities/inbox/api/inbox.queries', () => ({
  useInboxSummary: (enabled: boolean) => {
    state.enabled = enabled;
    return { data: state.summary.data };
  },
  useMarkMessageRead: () => ({ mutate: state.markRead }),
}));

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
        { path: 'teardown/work-orders/:workOrderId', load: stubLoad },
        { path: 'teardown/scripts/:scriptId', load: stubLoad },
      ],
    }),
  ],
  [
    { id: 'ai', label: 'AI 工作台', home: '/tasks', order: 1 },
    { id: 'teardown', label: '创意拆解', home: '/teardown/work-orders', order: 2 },
  ],
);

function renderBell(permissions: string[] = ['inbox:read']) {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <AccessProvider
        subject={{ id: 'u_1', name: '老大', roles: ['admin'], permissions }}
      >
        <RegistryProvider registry={TEST_REGISTRY}>
          <Routes>
            <Route path="/" element={<NotificationBell />} />
            <Route path="/messages" element={<LocationProbe />} />
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </RegistryProvider>
      </AccessProvider>
    </MemoryRouter>,
  );
}

const RECENT = [
  {
    kind: 'todo' as const,
    id: 't_1',
    title: '写脚本：春季新品',
    source: 'task_order',
    createdAt: new Date(Date.now() - 5 * 60_000).toISOString(),
    linkUrl: '/task-orders/o_1',
  },
  {
    kind: 'message' as const,
    id: 'm_1',
    title: '任务单已完成：春季新品',
    source: 'workbench',
    createdAt: new Date(Date.now() - 10 * 60_000).toISOString(),
    linkUrl: null,
  },
];

describe('NotificationBell', () => {
  beforeEach(() => {
    state.summary.data = undefined;
    state.enabled = false;
    state.markRead.mockReset();
  });

  it('没有 inbox:read 权限时不渲染也不请求汇总', () => {
    renderBell([]);
    expect(screen.queryByRole('button', { name: /消息与待办/ })).not.toBeInTheDocument();
    expect(state.enabled).toBe(false);
  });

  it('未读数显示在红色角标里，超过 9 条显示 9+', () => {
    state.summary.data = { count: 3, unreadMessages: 2, pendingTodos: 1, recent: [] };
    const { rerender } = renderBell();
    const trigger = screen.getByRole('button', { name: '消息与待办，3 条未读' });
    expect(within(trigger).getByText('3')).toBeInTheDocument();
    expect(state.enabled).toBe(true);

    state.summary.data = { count: 12, unreadMessages: 12, pendingTodos: 0, recent: [] };
    rerender(
      <MemoryRouter initialEntries={['/']}>
        <AccessProvider subject={{ id: 'u_1', name: '老大', roles: ['admin'], permissions: ['inbox:read'] }}>
          <NotificationBell />
        </AccessProvider>
      </MemoryRouter>,
    );
    expect(
      within(screen.getByRole('button', { name: '消息与待办，12 条未读' })).getByText('9+'),
    ).toBeInTheDocument();
  });

  it('没有未读时不显示角标，按钮名不带数量', () => {
    state.summary.data = { count: 0, unreadMessages: 0, pendingTodos: 0, recent: [] };
    renderBell();
    expect(screen.getByRole('button', { name: '消息与待办' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
  });

  it('点击展开最近未读，点消息条目标记已读并进入消息页', async () => {
    const user = userEvent.setup();
    state.summary.data = { count: 2, unreadMessages: 1, pendingTodos: 1, recent: RECENT };
    renderBell();

    await user.click(screen.getByRole('button', { name: /消息与待办/ }));

    expect(screen.getByText('2 条未读')).toBeInTheDocument();
    expect(screen.getByText('写脚本：春季新品')).toBeInTheDocument();
    expect(screen.getByText('任务单已完成：春季新品')).toBeInTheDocument();
    expect(screen.getByText('待办')).toBeInTheDocument();
    expect(screen.getByText('消息')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /任务单已完成：春季新品/ }));

    expect(state.markRead).toHaveBeenCalledWith('m_1');
    expect(await screen.findByText('/messages')).toBeInTheDocument();
  });

  it('点未命中已注册路由的待办 linkUrl 时回落到消息页待办页签，且不标记已读', async () => {
    const user = userEvent.setup();
    state.summary.data = { count: 2, unreadMessages: 1, pendingTodos: 1, recent: RECENT };
    renderBell();

    await user.click(screen.getByRole('button', { name: /消息与待办/ }));
    await user.click(screen.getByRole('button', { name: /写脚本：春季新品/ }));

    expect(state.markRead).not.toHaveBeenCalled();
    expect(await screen.findByText('/messages?tab=todos')).toBeInTheDocument();
  });

  it('点命中已注册路由的待办 linkUrl 时直达目标页，且不标记已读', async () => {
    const user = userEvent.setup();
    state.summary.data = {
      count: 1,
      unreadMessages: 0,
      pendingTodos: 1,
      recent: [{ ...RECENT[0], linkUrl: '/teardown/work-orders/w-1' }],
    };
    renderBell();

    await user.click(screen.getByRole('button', { name: /消息与待办/ }));
    await user.click(screen.getByRole('button', { name: /写脚本：春季新品/ }));

    expect(state.markRead).not.toHaveBeenCalled();
    expect(await screen.findByText('/teardown/work-orders/w-1')).toBeInTheDocument();
  });

  it('待办条目没有 linkUrl 时进入消息页待办页签', async () => {
    const user = userEvent.setup();
    state.summary.data = {
      count: 1,
      unreadMessages: 0,
      pendingTodos: 1,
      recent: [{ ...RECENT[0], linkUrl: null }],
    };
    renderBell();

    await user.click(screen.getByRole('button', { name: /消息与待办/ }));
    await user.click(screen.getByRole('button', { name: /写脚本：春季新品/ }));

    expect(await screen.findByText('/messages?tab=todos')).toBeInTheDocument();
  });

  it('消息条目带 linkUrl 时标记已读并优先跳链接', async () => {
    const user = userEvent.setup();
    state.summary.data = {
      count: 1,
      unreadMessages: 1,
      pendingTodos: 0,
      recent: [
        { ...RECENT[1], linkUrl: '/teardown/scripts/s-1' },
      ],
    };
    renderBell();

    await user.click(screen.getByRole('button', { name: /消息与待办/ }));
    await user.click(screen.getByRole('button', { name: /任务单已完成：春季新品/ }));

    expect(state.markRead).toHaveBeenCalledWith('m_1');
    expect(await screen.findByText('/teardown/scripts/s-1')).toBeInTheDocument();
  });

  it('查看全部进入消息页；Esc 收起下拉', async () => {
    const user = userEvent.setup();
    state.summary.data = { count: 0, unreadMessages: 0, pendingTodos: 0, recent: [] };
    renderBell();

    const trigger = screen.getByRole('button', { name: '消息与待办' });
    await user.click(trigger);
    expect(screen.getByText('暂无未读')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '查看全部' })).toBeInTheDocument();

    await user.keyboard('{Escape}');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('暂无未读')).not.toBeInTheDocument();

    await user.click(trigger);
    await user.click(screen.getByRole('button', { name: '查看全部' }));
    expect(await screen.findByText('/messages')).toBeInTheDocument();
  });
});
