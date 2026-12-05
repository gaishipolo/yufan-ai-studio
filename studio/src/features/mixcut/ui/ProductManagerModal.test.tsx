import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutProductOut } from '@/shared/api/schema';
import { ProductManagerModal } from './ProductManagerModal';

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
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