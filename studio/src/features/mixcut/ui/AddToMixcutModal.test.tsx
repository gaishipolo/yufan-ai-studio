import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { LibraryAssetOut } from '@/shared/api/schema';
import { AddToMixcutModal } from './AddToMixcutModal';

const ASSET: LibraryAssetOut = {
  id: 'lib_1',
  name: '片段.png',
  kind: 'image',
  origin: 'upload',
  ownerId: 'u1',
  visibility: 'personal',
  state: 'active',
  createdAt: '2026-12-01T00:00:00Z',
};

const PRODUCTS = [
  { id: 'prod_1', name: '春装', sortOrder: 1 },
  { id: 'prod_2', name: '秋装', sortOrder: 2 },
];

const FOLDERS = [
  { id: 'f_a', productId: 'prod_1', parentId: '', name: '外套', sortOrder: 1, assetCount: 0 },
  { id: 'f_b', productId: 'prod_2', parentId: '', name: '风衣', sortOrder: 1, assetCount: 0 },
];

describe('加入剪辑素材库 · 产品与目录', () => {
  it('未选产品时目录不可选，选了产品只列出该产品的目录', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        assets={[ASSET]}
        categories={[{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 }]}
        tags={[]}
        products={PRODUCTS}
        folders={FOLDERS}
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    const folderSelect = screen.getByLabelText('目录');
    expect(folderSelect).toBeDisabled();

    await user.selectOptions(screen.getByLabelText('产品'), 'prod_1');

    expect(folderSelect).toBeEnabled();
    expect(screen.getByRole('option', { name: '外套' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: '风衣' })).not.toBeInTheDocument();

    await user.selectOptions(folderSelect, 'f_a');
    await user.click(screen.getByRole('button', { name: '加入' }));

    expect(onConfirm).toHaveBeenCalledWith('cat_front', [], 'prod_1', 'f_a');
  });

  it('换产品会清空已选目录，避免把旧产品的目录带过去', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        assets={[ASSET]}
        categories={[{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 }]}
        tags={[]}
        products={PRODUCTS}
        folders={FOLDERS}
        initialProductId="prod_1"
        initialFolderId="f_a"
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByLabelText('目录')).toHaveValue('f_a');

    await user.selectOptions(screen.getByLabelText('产品'), 'prod_2');

    expect(screen.getByLabelText('目录')).toHaveValue('');
    await user.click(screen.getByRole('button', { name: '加入' }));
    expect(onConfirm).toHaveBeenCalledWith('cat_front', [], 'prod_2', '');
  });
});