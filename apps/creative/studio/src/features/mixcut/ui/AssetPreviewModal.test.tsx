import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AssetPreviewModal } from './AssetPreviewModal';

const { detailMock, videoMock } = vi.hoisted(() => ({
  detailMock: vi.fn(),
  videoMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutAssetDetail: detailMock,
  useMixcutAssetVideo: videoMock,
}));

function asset(overrides: Record<string, unknown> = {}) {
  return {
    id: 'ref_1',
    libraryAssetId: 'lib_1',
    productId: 'prod_1',
    folderId: '',
    name: '片段.mp4',
    kind: 'video',
    categoryId: 'cat_front',
    tagIds: [],
    valid: true,
    coverUrl: 'https://example.com/cover.png',
    streamUrl: '/api/stream',
    durationSec: 8,
    createdAt: '2026-12-01T00:00:00Z',
    ...overrides,
  };
}

describe('素材预览弹窗', () => {
  beforeEach(() => {
    detailMock.mockReset();
    videoMock.mockReset();
  });

  it('视频素材点击后直接播放，不进入编辑表单', () => {
    detailMock.mockReturnValue({ data: asset(), isLoading: false });
    videoMock.mockReturnValue({ url: 'blob:video', isLoading: false });

    render(<AssetPreviewModal open referenceId="ref_1" onClose={vi.fn()} />);

    const video = document.querySelector('video');
    expect(video).not.toBeNull();
    expect(video).toHaveAttribute('src', 'blob:video');
    expect(video).toHaveAttribute('controls');
    expect(video).toHaveAttribute('autoplay');
    // 自动播放必须静音，否则浏览器会拦截并留下一个不动的首帧。
    expect((video as HTMLVideoElement).muted).toBe(true);
    expect(screen.queryByLabelText('类别')).not.toBeInTheDocument();
  });

  it('图片素材点击后显示大图预览', () => {
    detailMock.mockReturnValue({
      data: asset({ kind: 'image', name: '图片.png', streamUrl: undefined, durationSec: 0 }),
      isLoading: false,
    });
    videoMock.mockReturnValue({ url: null, isLoading: false });

    render(<AssetPreviewModal open referenceId="ref_1" onClose={vi.fn()} />);

    expect(screen.getByRole('img', { name: '图片.png' })).toHaveAttribute(
      'src',
      'https://example.com/cover.png',
    );
    expect(document.querySelector('video')).toBeNull();
  });

  it('请求失败时给出失败原因，不再显示加载中', () => {
    detailMock.mockReturnValue({
      data: undefined,
      isError: true,
      error: new Error('原片已删除'),
    });
    videoMock.mockReturnValue({ url: null, isLoading: false });

    render(<AssetPreviewModal open referenceId="ref_1" onClose={vi.fn()} />);

    expect(screen.getByText('素材读取失败')).toBeInTheDocument();
    expect(screen.getByText('原片已删除')).toBeInTheDocument();
    expect(screen.queryByText('加载中…')).toBeNull();
  });
});