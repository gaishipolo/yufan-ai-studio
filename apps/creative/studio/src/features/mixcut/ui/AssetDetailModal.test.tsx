import { render, screen } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import { AssetDetailModal } from './AssetDetailModal';

const { detailMock, navigateMock, patchMock } = vi.hoisted(() => ({
  detailMock: vi.fn(),
  navigateMock: vi.fn(),
  patchMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutAssetDetail: detailMock,
  useMixcutAssetVideo: () => ({ url: null }),
  usePatchMixcutAsset: () => ({ mutate: patchMock, isPending: false }),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => navigateMock };
});

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_spring', name: '春装', sortOrder: 1, assetCount: 1 },
];

const TAGS: MixcutTagOut[] = [
  { id: 'tag_front', name: '口播', categoryId: 'cat_spring', sortOrder: 1, assetCount: 1 },
];

const ASSET: MixcutAssetOut = {
  id: 'ref_1',
  libraryAssetId: 'lib_1',
  productId: 'p1',
  folderId: 'f_2',
  name: '春装主推.mp4',
  kind: 'video',
  durationSec: 12,
  width: 1080,
  height: 1920,
  hasAudio: true,
  coverUrl: '/cover.jpg',
  streamUrl: null,
  categoryId: 'cat_spring',
  tagIds: ['tag_front'],
  valid: true,
  createdAt: '2026-12-01T00:00:00Z',
};

function renderModal(location?: string) {
  return render(
    <AssetDetailModal
      open
      referenceId={ASSET.id}
      categories={CATEGORIES}
      tags={TAGS}
      canManage={false}
      onClose={vi.fn()}
      location={location}
    />,
  );
}

describe('素材详情 · 位置展示', () => {
  beforeEach(() => {
    detailMock.mockReset().mockReturnValue({ data: ASSET, isError: false });
    navigateMock.mockReset();
    patchMock.mockReset();
  });

  it('传入 location 时在素材名/时长下方显示位置', async () => {
    renderModal('春装 / F2');

    expect(await screen.findByText(ASSET.name)).toBeInTheDocument();
    // 位置与素材名/时长同区：读屏与肉眼都能在详情里直接看到它在哪
    expect(screen.getByText('位置：春装 / F2')).toBeInTheDocument();
  });

  it('没有 location 时不渲染位置行', async () => {
    renderModal();

    expect(await screen.findByText(ASSET.name)).toBeInTheDocument();
    expect(screen.queryByText(/位置：/)).toBeNull();
  });
});

describe('素材详情 · 读取失败', () => {
  beforeEach(() => {
    navigateMock.mockReset();
    patchMock.mockReset();
  });

  it('请求失败时给出失败原因，不再显示加载中', () => {
    detailMock.mockReset().mockReturnValue({
      data: undefined,
      isError: true,
      error: new Error('原片已删除'),
    });

    renderModal();

    expect(screen.getByText('素材读取失败')).toBeInTheDocument();
    expect(screen.getByText('原片已删除')).toBeInTheDocument();
    expect(screen.queryByText('加载中…')).toBeNull();
  });
});