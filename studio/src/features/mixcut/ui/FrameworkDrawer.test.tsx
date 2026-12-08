import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutCategoryOut, MixcutFrameworkOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { FrameworkDrawer } from './FrameworkDrawer';

/**
 * 框架保存/新建/删除的错误必须走统一翻译：后端把具体秒数放在 `details.reason`，
 * 只显示 `error.message` 时用户看不到「全局 90 秒、自己填了 120 秒」。
 */
const h = vi.hoisted(() => ({
  list: { current: {} as Record<string, unknown> },
  listRefetch: vi.fn(),
  createMutate: vi.fn(),
  updateMutate: vi.fn(),
  removeMutate: vi.fn(),
  toastMock: vi.fn(),
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutFrameworks: () => h.list.current,
  useSaveMixcutFramework: () => ({
    create: { mutate: h.createMutate, isPending: false },
    update: { mutate: h.updateMutate, isPending: false },
    remove: { mutate: h.removeMutate, isPending: false },
  }),
}));
vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@/shared/lib/toast', () => ({ toast: h.toastMock }));
// 框架弹窗本任务只验错误翻译：段编辑器另有测试，替换掉省掉一层查询
vi.mock('./SegmentEditor', () => ({ SegmentEditor: () => null }));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 2, frameworkCount: 0 },
];

const FRAMEWORK: MixcutFrameworkOut = {
  id: 'fw_1',
  name: '日常配方',
  ownerId: 'u1',
  config: {
    schemaVersion: 2,
    segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
    limits: { assetMaxUsesPerOrder: 1 },
  },
  createdAt: '2026-12-01T00:00:00Z',
  updatedAt: '2026-12-01T00:00:00Z',
  lastUsedAt: null,
};

const LIMIT_ERROR = new ApiError('成片时长上限不能超过运维全局上限', 40006, {
  reason: '这一单要 120 秒，运维全局上限是 90 秒',
  cutMaxDurationSec: 120,
  globalCutMaxDurationSec: 90,
});

function renderDrawer() {
  return render(
    <FrameworkDrawer
      open
      categories={CATEGORIES}
      tags={[]}
      onClose={vi.fn()}
    />,
  );
}

beforeEach(() => {
  h.createMutate.mockReset();
  h.updateMutate.mockReset();
  h.removeMutate.mockReset();
  h.toastMock.mockReset();
  h.list.current = { data: [], isLoading: false, isError: false, error: null };
});

describe('框架管理 · 错误翻译', () => {
  it('新建失败时显示具体秒数', async () => {
    const user = userEvent.setup();
    renderDrawer();

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '新配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    const options = h.createMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });

  it('更新失败时显示具体秒数', async () => {
    const user = userEvent.setup();
    h.list.current = { data: [FRAMEWORK], isLoading: false, isError: false, error: null };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    const options = h.updateMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });

  it('删除失败时显示具体秒数', async () => {
    const user = userEvent.setup();
    h.list.current = { data: [FRAMEWORK], isLoading: false, isError: false, error: null };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    await user.click(screen.getByRole('button', { name: '删除' }));
    const deletes = screen.getAllByRole('button', { name: '删除' });
    fireEvent.click(deletes[deletes.length - 1]);

    const options = h.removeMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });
});
describe('框架管理 · 数值输入夹紧', () => {
  beforeEach(() => {
    h.createMutate.mockReset();
    h.updateMutate.mockReset();
    h.removeMutate.mockReset();
    h.toastMock.mockReset();
    h.list.current = { data: [], isLoading: false, isError: false, error: null };
  });

  it('同一素材最多用夹到 [1,50] 并取整，保存 body 与输入一致', async () => {
    const user = userEvent.setup();
    renderDrawer();

    const input = screen.getByLabelText('框架同一素材全单最多使用次数');
    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    fireEvent.change(input, { target: { value: '1.9' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '0' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '夹紧配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    expect(h.createMutate).toHaveBeenCalledTimes(1);
    expect(h.createMutate.mock.calls[0][0]).toMatchObject({
      config: { limits: { assetMaxUsesPerOrder: 50 } },
    });
  });
});

describe('框架管理 · 列表加载状态', () => {
  beforeEach(() => {
    h.createMutate.mockReset();
    h.updateMutate.mockReset();
    h.removeMutate.mockReset();
    h.toastMock.mockReset();
    h.listRefetch.mockReset();
    h.list.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: h.listRefetch,
    };
  });

  it('加载中显示「正在读取框架…」，不显示空态', () => {
    h.list.current = {
      data: [],
      isLoading: true,
      isError: false,
      error: null,
      refetch: h.listRefetch,
    };
    renderDrawer();

    expect(screen.getByText('正在读取框架…')).toBeInTheDocument();
    expect(screen.queryByText('还没有框架')).not.toBeInTheDocument();
  });

  it('加载失败显示错误与重试，不显示空态', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [],
      isLoading: false,
      isError: true,
      error: new Error('框架 503'),
      refetch: h.listRefetch,
    };
    renderDrawer();

    expect(screen.getByText('框架加载失败')).toBeInTheDocument();
    expect(screen.getByText(/框架 503/)).toBeInTheDocument();
    expect(screen.queryByText('还没有框架')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.listRefetch).toHaveBeenCalledTimes(1);
  });

  it('有缓存 + 失败：错误条在、缓存框架仍在、重试可用', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: true,
      error: new Error('框架 503'),
      refetch: h.listRefetch,
    };
    renderDrawer();

    expect(screen.getByText('框架加载失败')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /日常配方/ })).toBeInTheDocument();
    expect(screen.queryByText('还没有框架')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.listRefetch).toHaveBeenCalledTimes(1);
  });

  it('成功且为空时显示「还没有框架」', () => {
    renderDrawer();
    expect(screen.getByText('还没有框架')).toBeInTheDocument();
  });
});
