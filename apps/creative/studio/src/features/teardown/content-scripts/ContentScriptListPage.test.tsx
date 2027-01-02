import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ContentScriptOut } from '@/shared/api/schema';
import ContentScriptListPage from './ContentScriptListPage';

const spies = vi.hoisted(() => ({
  items: { current: [] as ContentScriptOut[] },
  params: { current: {} as Record<string, unknown> },
  createMutateAsync: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => spies.navigate };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useContentScripts: (params: Record<string, unknown>) => {
    spies.params.current = params;
    return {
      data: {
        items: spies.items.current,
        total: spies.items.current.length,
        page: 1,
        pageSize: 20,
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useCreateContentScript: () => ({ mutateAsync: spies.createMutateAsync, isPending: false }),
}));

function script(over: Partial<ContentScriptOut> = {}): ContentScriptOut {
  return {
    id: 's-1',
    title: '通勤外套 · 按段脚本',
    ownerId: 'u-1',
    ownerName: '崔晓丹',
    frameworkCode: 'A+C+D',
    currentVersionId: 'v-2',
    currentVersionNo: 2,
    status: 'draft',
    createdAt: '2027-01-01T00:00:00Z',
    updatedAt: '2027-01-02T08:00:00Z',
    ...over,
  };
}

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions }}>
      <MemoryRouter>
        <ContentScriptListPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.items.current = [];
  spies.params.current = {};
  spies.createMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
});

describe('创意脚本列表', () => {
  it('展示脚本标题、版本、框架与归属；点一行进入写作台', () => {
    spies.items.current = [script()];
    renderPage();
    expect(screen.getByText('通勤外套 · 按段脚本')).toBeInTheDocument();
    expect(screen.getByText('v2')).toBeInTheDocument();
    expect(screen.getByText('A+C+D')).toBeInTheDocument();
    expect(screen.getByText('崔晓丹')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /通勤外套 · 按段脚本/ }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-1');
  });

  it('新建脚本：填标题后创建带默认 A/C/D 空段的脚本并进入写作台', async () => {
    spies.createMutateAsync.mockResolvedValue({ id: 's-new' });
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: '新建脚本' })[0]);
    fireEvent.change(screen.getByRole('textbox', { name: /^脚本标题/ }), { target: { value: '新脚本' } });
    fireEvent.click(screen.getByRole('button', { name: '创建并开始写' }));
    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalledTimes(1));
    const payload = spies.createMutateAsync.mock.calls[0][0] as {
      title: string;
      segments: { key: string }[];
    };
    expect(payload.title).toBe('新脚本');
    expect(payload.segments.map((seg) => seg.key)).toEqual(['A', 'C', 'D']);
    await waitFor(() => expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-new'));
  });

  it('没有写权限时禁用新建脚本', () => {
    renderPage(['teardown:read', 'page:teardown-scripts']);
    expect(screen.getByRole('button', { name: '新建脚本' })).toBeDisabled();
  });
});
