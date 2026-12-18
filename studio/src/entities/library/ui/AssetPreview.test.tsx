import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AssetPreview } from './AssetPreview';

const { detailMock, mediaMock, largeMock } = vi.hoisted(() => ({
  detailMock: vi.fn(),
  mediaMock: vi.fn(),
  largeMock: vi.fn(),
}));

vi.mock('@/entities/library/api/library.queries', () => ({
  useLibraryDetail: detailMock,
  useLibraryMedia: mediaMock,
  useLibraryLargePreview: largeMock,
}));

beforeEach(() => {
  detailMock.mockReturnValue({
    data: { id: 'a1', kind: 'video', coverUrl: 'https://cdn/cover.jpg', width: 16, height: 9 },
  });
  mediaMock.mockReturnValue({ url: undefined, isPending: false, isError: true });
  largeMock.mockReturnValue({ url: undefined, isError: false });
});

describe('AssetPreview · 封面走同源，不直连对象存储', () => {
  it('同源大图就绪时用它当封面，不用 S3 直链', () => {
    /* 局域网其他主机连不上 S3 内网直链（9000），只有后端那台能解析。
       封面必须由后端带鉴权取字节再转 object URL，任何主机都能显示。 */
    largeMock.mockReturnValue({ url: 'blob:same-origin-cover' });
    render(<AssetPreview assetId="a1" />);
    const img = screen.getByAltText('展示案例') as HTMLImageElement;
    expect(img.src).toContain('blob:');
    expect(img.src).not.toContain('cdn/cover.jpg');
  });

  it('视频大图还没回来时不拿旧首帧封面顶上，避免首帧→代表帧跳一下', () => {
    render(<AssetPreview assetId="a1" />);
    expect(screen.queryByAltText('展示案例')).not.toBeInTheDocument();
  });

  it('视频大图明确失败时才回退详情的 coverUrl 兜底', () => {
    largeMock.mockReturnValue({ url: undefined, isError: true });
    render(<AssetPreview assetId="a1" />);
    expect((screen.getByAltText('展示案例') as HTMLImageElement).src).toContain(
      'cdn/cover.jpg',
    );
  });

  it('图片资产的大图与缩略图是同一画面，未就绪时直接回退 coverUrl 不留空', () => {
    detailMock.mockReturnValue({
      data: { id: 'i1', kind: 'image', coverUrl: 'https://cdn/cover.jpg', width: 4, height: 3 },
    });
    render(<AssetPreview assetId="i1" />);
    expect((screen.getByAltText('展示案例') as HTMLImageElement).src).toContain(
      'cdn/cover.jpg',
    );
  });
});

describe('AssetPreview · 悬停 1 秒后才取流', () => {
  it('悬停不满 1 秒不取流，满 1 秒才启用取流；下载期间显示「加载中…」', () => {
    vi.useFakeTimers();
    try {
      mediaMock.mockImplementation((_id: string, enabled: boolean) => ({
        url: undefined,
        isPending: enabled,
        isFetching: enabled,
        isError: false,
      }));
      const { container } = render(<AssetPreview assetId="a1" hoverPlay />);
      const root = container.firstElementChild as HTMLElement;

      fireEvent.mouseEnter(root);
      act(() => {
        vi.advanceTimersByTime(999);
      });
      expect(mediaMock).toHaveBeenLastCalledWith('a1', false, 'video');
      expect(screen.queryByText('加载中…')).not.toBeInTheDocument();

      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(mediaMock).toHaveBeenLastCalledWith('a1', true, 'video');
      expect(screen.getByText('加载中…')).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('悬停不到 1 秒就移开，不会取流', () => {
    vi.useFakeTimers();
    try {
      mediaMock.mockImplementation(() => ({
        url: undefined,
        isPending: false,
        isFetching: false,
        isError: false,
      }));
      const { container } = render(<AssetPreview assetId="a1" hoverPlay />);
      const root = container.firstElementChild as HTMLElement;

      fireEvent.mouseEnter(root);
      act(() => {
        vi.advanceTimersByTime(500);
      });
      fireEvent.mouseLeave(root);
      act(() => {
        vi.advanceTimersByTime(1000);
      });
      expect(mediaMock).not.toHaveBeenCalledWith('a1', true, 'video');
      expect(screen.queryByText('加载中…')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('AssetPreview · 取流失败不是「正在读取」', () => {
  it('取流失败时显示「视频暂时读不出来」，不再永远停在「正在读取视频…」', async () => {
    const user = userEvent.setup();
    render(<AssetPreview assetId="a1" />);

    await user.click(screen.getByRole('button', { name: '播放案例视频' }));

    expect(screen.queryByText('正在读取视频…')).not.toBeInTheDocument();
    expect(screen.getByText('视频暂时读不出来')).toBeInTheDocument();
  });

  it('取流进行中仍然是「正在读取视频…」', async () => {
    mediaMock.mockReturnValue({ url: undefined, isPending: true, isError: false });
    const user = userEvent.setup();
    render(<AssetPreview assetId="a1" />);

    await user.click(screen.getByRole('button', { name: '播放案例视频' }));

    expect(screen.getByText('正在读取视频…')).toBeInTheDocument();
  });
});
