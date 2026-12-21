import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MixcutCreateOrderPage from './CreateOrderPage';

/**
 * 建单页的三种首屏状态：类别加载中 / 加载失败 / 确实没有类别。
 * 失败态必须有重试入口，不能永远停在「类别加载中…」。
 */
const h = vi.hoisted(() => ({
  taxonomy: { current: {} as Record<string, unknown> },
  frameworks: { current: {} as Record<string, unknown> },
  reuse: { current: {} as Record<string, unknown> },
  refetch: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => h.taxonomy.current,
  useMixcutFrameworks: () => h.frameworks.current,
  useMixcutOrderReuse: () => h.reuse.current,
}));

vi.mock('@app/features/mixcut/ui/CustomOrderPanel', () => ({
  CustomOrderPanel: (props: { preset?: { title?: string } }) => (
    <div>
      <span>建单面板</span>
      {props.preset?.title ? <span>复用标题:{props.preset.title}</span> : null}
    </div>
  ),
}));
vi.mock('@app/features/mixcut/ui/FrameworkDrawer', () => ({
  FrameworkDrawer: () => null,
}));

const CATEGORIES = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 2, frameworkCount: 0 },
];

function renderPage(entry = '/mixcut/create') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <MixcutCreateOrderPage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  h.refetch.mockReset();
  h.taxonomy.current = {
    data: { categories: CATEGORIES, tags: [], unclassified: 0 },
    isPending: false,
    isError: false,
    error: null,
    refetch: h.refetch,
  };
  h.frameworks.current = {
    data: [],
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
  h.reuse.current = {
    data: undefined,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
});

describe('创建工单页 · 类别加载状态', () => {
  it('类别加载失败时显示错误与重试入口，不停在「类别加载中…」', () => {
    h.taxonomy.current = {
      data: undefined,
      isPending: false,
      isError: true,
      error: new Error('taxonomy 503'),
      refetch: h.refetch,
    };
    renderPage();

    expect(screen.getByText('类别加载失败')).toBeInTheDocument();
    expect(screen.getByText(/taxonomy 503/)).toBeInTheDocument();
    expect(screen.queryByText('类别加载中…')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });

  it('加载中显示「类别加载中…」', () => {
    h.taxonomy.current = {
      data: undefined,
      isPending: true,
      isError: false,
      error: null,
      refetch: h.refetch,
    };
    renderPage();

    expect(screen.getByText('类别加载中…')).toBeInTheDocument();
  });

  it('确实没有类别时说明是空态，不再显示「加载中」', () => {
    h.taxonomy.current = {
      data: { categories: [], tags: [], unclassified: 0 },
      isPending: false,
      isError: false,
      error: null,
      refetch: h.refetch,
    };
    renderPage();

    expect(screen.getByText('还没有类别')).toBeInTheDocument();
    expect(screen.queryByText('类别加载中…')).not.toBeInTheDocument();
    expect(screen.queryByText('建单面板')).not.toBeInTheDocument();
  });

  it('类别正常时渲染建单面板', () => {
    renderPage();
    expect(screen.getByText('建单面板')).toBeInTheDocument();
  });
});

describe('创建工单页 · 复用预填状态', () => {
  it('类别加载失败时复用路径也显示类别错误，不停在「正在读取原工单…」', () => {
    h.taxonomy.current = {
      data: undefined,
      isPending: false,
      isError: true,
      error: new Error('taxonomy 503'),
      refetch: h.refetch,
    };
    h.reuse.current = {
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    renderPage('/mixcut/create?reuse=order_1');

    expect(screen.getByText('类别加载失败')).toBeInTheDocument();
    expect(screen.queryByText('正在读取原工单…')).not.toBeInTheDocument();
  });

  it('原工单读取中显示「正在读取原工单…」', () => {
    h.reuse.current = {
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    renderPage('/mixcut/create?reuse=order_1');

    expect(screen.getByText('正在读取原工单…')).toBeInTheDocument();
  });

  it('原工单读取失败显示原因，不渲染面板', () => {
    h.reuse.current = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error('原工单已删除'),
      refetch: vi.fn(),
    };
    renderPage('/mixcut/create?reuse=order_1');

    expect(screen.getByText('无法复用这张工单')).toBeInTheDocument();
    expect(screen.getByText(/原工单已删除/)).toBeInTheDocument();
    expect(screen.queryByText('建单面板')).not.toBeInTheDocument();
  });
});

describe('创建工单页 · 单页框架预设', () => {
  it('普通新建只渲染一个面板，没有建单方式 Tab/按钮', () => {
    renderPage();

    expect(screen.getAllByText('建单面板')).toHaveLength(1);
    expect(screen.queryByRole('group', { name: '建单方式' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '用框架' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '自定义' })).not.toBeInTheDocument();
  });

  it('复用路径同样只有一个面板，保留预填内容', () => {
    h.reuse.current = {
      data: {
        title: '旧工单',
        productId: 'prod_1',
        config: { schemaVersion: 2, segments: [] },
        cutCount: 1,
        reviewerId: '',
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    renderPage('/mixcut/create?reuse=order_1');

    expect(screen.getAllByText('建单面板')).toHaveLength(1);
    expect(screen.getByText('复用标题:旧工单')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '用框架' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '自定义' })).not.toBeInTheDocument();
  });

  it('类别错误/加载/无类别时不渲染建单方式入口', () => {
    h.taxonomy.current = {
      data: undefined,
      isPending: false,
      isError: true,
      error: new Error('taxonomy 503'),
      refetch: h.refetch,
    };
    const errored = renderPage();
    expect(screen.queryByRole('button', { name: '用框架' })).not.toBeInTheDocument();
    errored.unmount();

    h.taxonomy.current = {
      data: undefined,
      isPending: true,
      isError: false,
      error: null,
      refetch: h.refetch,
    };
    const loading = renderPage();
    expect(screen.queryByRole('button', { name: '用框架' })).not.toBeInTheDocument();
    loading.unmount();

    h.taxonomy.current = {
      data: { categories: [], tags: [], unclassified: 0 },
      isPending: false,
      isError: false,
      error: null,
      refetch: h.refetch,
    };
    renderPage();
    expect(screen.queryByRole('button', { name: '用框架' })).not.toBeInTheDocument();
  });
});
