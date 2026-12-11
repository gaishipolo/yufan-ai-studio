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
const TAGS = [
  { id: 'tag_front', categoryId: 'cat_front', name: '开场', sortOrder: 1, assetCount: 0 },
  { id: 'tag_mid', categoryId: 'cat_mid', name: '转场', sortOrder: 1, assetCount: 0 },
];

describe('加入剪辑素材库 · 暂不分类', () => {
  it('选「暂不分类」后标签不可选，确认时不带类别', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        assets={[ASSET]}
        categories={[
          { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 },
          { id: 'cat_mid', name: '中段', sortOrder: 2, assetCount: 0 },
        ]}
        tags={TAGS}
        products={PRODUCTS}
        folders={FOLDERS}
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText('开场')).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('类别'), '');

    expect(screen.queryByText('开场')).not.toBeInTheDocument();
    expect(screen.getByText(/之后可以在剪辑素材库里手动补类别/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '加入' }));

    expect(onConfirm).toHaveBeenCalledWith('', [], '', '');
  });

  it('标签只列当前类别下的，换类别会清空已选标签', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        assets={[ASSET]}
        categories={[
          { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 },
          { id: 'cat_mid', name: '中段', sortOrder: 2, assetCount: 0 },
        ]}
        tags={TAGS}
        products={PRODUCTS}
        folders={FOLDERS}
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    // 默认第一个类别：只看到它自己的标签
    expect(screen.getByText('开场')).toBeInTheDocument();
    expect(screen.queryByText('转场')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '开场' }));
    await user.selectOptions(screen.getByLabelText('类别'), 'cat_mid');

    expect(screen.queryByText('开场')).not.toBeInTheDocument();
    expect(screen.getByText('转场')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '加入' }));

    expect(onConfirm).toHaveBeenCalledWith('cat_mid', [], '', '');
  });
});

/* 落点前置：第一步只选位置，第二步才是素材选择器，第三步回到这里锁位置确认分类。 */
describe('加入剪辑素材库 · 位置步骤与锁定', () => {
  it('location 模式只渲染产品/目录，确认交出位置、不带类别/标签', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        mode="location"
        assets={[]}
        categories={[{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 }]}
        tags={TAGS}
        products={PRODUCTS}
        folders={FOLDERS}
        initialProductId="prod_1"
        initialFolderId="f_a"
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.queryByLabelText('类别')).not.toBeInTheDocument();
    expect(screen.queryByText(/已选 \d+ 条素材/)).not.toBeInTheDocument();
    expect(screen.queryByText('开场')).not.toBeInTheDocument();
    expect(screen.getByLabelText('产品')).toHaveValue('prod_1');
    expect(screen.getByLabelText('目录')).toHaveValue('f_a');

    await user.click(screen.getByRole('button', { name: '下一步：选择素材' }));

    expect(onConfirm).toHaveBeenCalledWith('', [], 'prod_1', 'f_a');
  });

  it('location 模式允许「未归属产品 + 未归档」的组合', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        mode="location"
        assets={[]}
        categories={[]}
        tags={[]}
        products={PRODUCTS}
        folders={FOLDERS}
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByLabelText('目录')).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '下一步：选择素材' }));

    expect(onConfirm).toHaveBeenCalledWith('', [], '', '');
  });

  it('full + lockLocation：位置只读、类别/标签仍可改，确认仍带锁定位置', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <AddToMixcutModal
        open
        mode="full"
        lockLocation
        assets={[ASSET]}
        categories={[
          { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 },
          { id: 'cat_mid', name: '中段', sortOrder: 2, assetCount: 0 },
        ]}
        tags={TAGS}
        products={PRODUCTS}
        folders={FOLDERS}
        initialProductId="prod_1"
        initialFolderId="f_a"
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.queryByLabelText('产品')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('目录')).not.toBeInTheDocument();
    expect(screen.getByText('春装 / 外套')).toBeInTheDocument();
    expect(screen.getByLabelText('类别')).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('类别'), 'cat_mid');
    await user.click(screen.getByRole('button', { name: '转场' }));
    await user.click(screen.getByRole('button', { name: '加入' }));

    expect(onConfirm).toHaveBeenCalledWith('cat_mid', ['tag_mid'], 'prod_1', 'f_a');
  });

  it('full + lockLocation：未归属产品/未归档也说清楚', () => {
    render(
      <AddToMixcutModal
        open
        mode="full"
        lockLocation
        assets={[ASSET]}
        categories={[{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 }]}
        tags={[]}
        products={PRODUCTS}
        folders={FOLDERS}
        initialProductId=""
        initialFolderId=""
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getByText('未归属产品 / 未归档（产品根目录）')).toBeInTheDocument();
  });
});
