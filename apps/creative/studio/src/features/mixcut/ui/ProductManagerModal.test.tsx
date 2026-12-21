import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutProductOut } from '@/shared/api/schema';
import { ProductManagerModal } from './ProductManagerModal';

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useProductMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: vi.fn() }));

const PRODUCTS: MixcutProductOut[] = [
  {
    id: 'prod_b',
    name: 'B产品',
    sortOrder: 12,
    createdAt: '2026-12-01T00:00:00Z',
    assetCount: 1,
    folderCount: 0,
  },
  {
    id: 'prod_a',
    name: 'A产品',
    sortOrder: 3,
    createdAt: '2026-12-03T00:00:00Z',
    assetCount: 2,
    folderCount: 1,
  },
];

function rowNames() {
  return screen
    .getAllByRole('listitem')
    .map((item) => item.querySelector('span')?.textContent?.trim() ?? '');
}

describe('产品管理排序', () => {
  it('可以按创建顺序或名称排序，不再使用数字排序框', async () => {
    const user = userEvent.setup();
    render(<ProductManagerModal open products={PRODUCTS} onClose={vi.fn()} />);

    expect(rowNames()).toEqual(['B产品', 'A产品']);
    expect(screen.queryByLabelText('B产品 排序')).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('产品排序'), 'name');
    expect(rowNames()).toEqual(['A产品', 'B产品']);
  });
});

describe('产品管理 · 读取中与读取失败', () => {
  it('读取中且列表为空时铺三行骨架，不说「还没有产品」', () => {
    render(<ProductManagerModal open products={[]} loading onClose={vi.fn()} />);

    const placeholder = screen.getByLabelText('正在读取产品');
    expect(placeholder).toHaveAttribute('aria-busy', 'true');
    expect(placeholder.children).toHaveLength(3);
    expect(screen.queryByText('还没有产品')).not.toBeInTheDocument();
  });

  it('骨架、空态与单行列表保持同一最小高度，弹窗不因数据到达收高', () => {
    const view = render(<ProductManagerModal open products={[]} loading onClose={vi.fn()} />);
    expect(screen.getByLabelText('正在读取产品')).toHaveClass('min-h-[88px]');

    view.rerender(<ProductManagerModal open products={[]} onClose={vi.fn()} />);
    expect(screen.getByText('还没有产品')).toHaveClass('min-h-[88px]');

    view.rerender(
      <ProductManagerModal open products={PRODUCTS.slice(0, 1)} onClose={vi.fn()} />,
    );
    expect(screen.getByRole('list')).toHaveClass('min-h-[88px]');
  });

  it('读取失败时只显示接口错误，不说「还没有产品」', () => {
    render(
      <ProductManagerModal
        open
        products={[]}
        error="读取产品失败：网关超时"
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('读取产品失败：网关超时');
    expect(screen.queryByText('还没有产品')).not.toBeInTheDocument();
  });

  it('刷新中保留已有列表，不清空也不铺骨架', () => {
    render(<ProductManagerModal open products={PRODUCTS} loading onClose={vi.fn()} />);

    expect(rowNames()).toEqual(['B产品', 'A产品']);
    expect(screen.queryByLabelText('正在读取产品')).not.toBeInTheDocument();
  });

  it('既不读取中也不失败、确实为空时才说「还没有产品」', () => {
    render(<ProductManagerModal open products={[]} onClose={vi.fn()} />);

    expect(screen.getByText('还没有产品')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});