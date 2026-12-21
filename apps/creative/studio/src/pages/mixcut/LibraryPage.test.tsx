import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutLibraryCutOut } from '@/shared/api/schema';
import MixcutLibraryPage from './LibraryPage';

const h = vi.hoisted(() => ({
  list: { current: {} as Record<string, unknown> },
  lastParams: { current: null as Record<string, unknown> | null },
  refetch: vi.fn(),
  cutVideo: vi.fn(),
  saveBlob: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/task', () => ({
  useMixcutLibraryCuts: (params: Record<string, unknown>) => {
    h.lastParams.current = params;
    return { ...h.list.current, refetch: h.refetch };
  },
}));

vi.mock('@app/entities/mixcut/api/mixcut.api', () => ({
  mixcutApi: { cutVideo: h.cutVideo },
}));

vi.mock('@app/features/mixcut/ui/RenderVideo', () => ({
  RenderVideo: ({ cutId }: { cutId?: string | null }) => (
    <div>成片播放器:{cutId}</div>
  ),
}));

vi.mock('@/shared/lib/download', () => ({
  saveBlob: h.saveBlob,
}));

function cutOf(overrides: Partial<MixcutLibraryCutOut> = {}): MixcutLibraryCutOut {
  return {
    cutId: 'c1',
    orderId: 'o1',
    orderTitle: '工单甲',
    cutIndex: 0,
    productId: 'p1',
    productName: '产品甲',
    generatedAt: '2026-12-18T02:00:00Z',
    durationSec: 12,
    sizeBytes: 2048,
    coverUrl: null,
    ...overrides,
  };
}

function listOf(
  items: MixcutLibraryCutOut[],
  total = items.length,
  products: { id: string; name: string }[] = [],
) {
  return {
    data: { items, total, page: 1, pageSize: 12, products },
    isPending: false,
    isFetching: false,
    isError: false,
    error: null,
  };
}

beforeEach(() => {
  h.list.current = listOf([]);
  h.lastParams.current = null;
  h.refetch.mockReset();
  h.cutVideo.mockReset();
  h.saveBlob.mockReset();
});

describe('混剪成片库', () => {
  it('空态说明成片来源', () => {
    render(<MixcutLibraryPage />);
    expect(screen.getByText('成片库还是空的')).toBeInTheDocument();
    expect(screen.getByText('审片通过后的成片会出现在这里。')).toBeInTheDocument();
  });

  it('搜索按关键词重置到第一页', () => {
    render(<MixcutLibraryPage />);
    fireEvent.change(screen.getByLabelText('搜索成片'), {
      target: { value: ' 新品 ' },
    });
    expect(h.lastParams.current).toMatchObject({ keyword: '新品', page: 1 });
  });

  it('卡片展示工单名与条数，点开弹窗播放，下载走成片通道', async () => {
    h.list.current = listOf([cutOf()]);
    h.cutVideo.mockResolvedValue(new Blob(['video'], { type: 'video/mp4' }));
    render(<MixcutLibraryPage />);

    const title = screen.getByRole('button', { name: '工单甲' });
    expect(screen.getByText('成片')).toBeInTheDocument();
    expect(screen.getByText(/第 1 条/)).toBeInTheDocument();
    fireEvent.click(title);
    expect(screen.getByText('成片播放器:c1')).toBeInTheDocument();

    // 弹窗内也有下载按钮（卡片上是图标按钮）：点弹窗里那个
    const downloadButtons = screen.getAllByRole('button', { name: '下载成片' });
    fireEvent.click(downloadButtons[downloadButtons.length - 1]);
    await waitFor(() => expect(h.cutVideo).toHaveBeenCalledWith('c1'));
    await waitFor(() =>
      expect(h.saveBlob).toHaveBeenCalledWith(expect.any(Blob), '工单甲-第1条.mp4'),
    );
  });

  it('按产品、日期筛选与排序都会下发接口，并可一键清空', () => {
    h.list.current = listOf([cutOf()], 1, [{ id: 'p1', name: '产品甲' }]);
    render(<MixcutLibraryPage />);

    const card = screen.getByRole('button', { name: '工单甲' }).closest('article');
    expect(card).toHaveTextContent('产品甲');

    fireEvent.change(screen.getByLabelText('按产品筛选'), {
      target: { value: 'p1' },
    });
    expect(h.lastParams.current).toMatchObject({ productId: 'p1', page: 1 });

    fireEvent.change(screen.getByLabelText('开始日期'), {
      target: { value: '2026-12-01' },
    });
    fireEvent.change(screen.getByLabelText('结束日期'), {
      target: { value: '2026-12-03' },
    });
    expect(h.lastParams.current).toMatchObject({
      dateFrom: new Date(2026, 11, 1, 0, 0, 0).toISOString(),
      dateTo: new Date(2026, 11, 4, 0, 0, 0).toISOString(),
      page: 1,
    });

    fireEvent.change(screen.getByLabelText('排序'), {
      target: { value: 'duration_desc' },
    });
    expect(h.lastParams.current).toMatchObject({ sort: 'duration_desc', page: 1 });

    fireEvent.click(screen.getByRole('button', { name: '清空筛选' }));
    expect(h.lastParams.current).toMatchObject({
      keyword: undefined,
      productId: undefined,
      dateFrom: undefined,
      dateTo: undefined,
      page: 1,
    });
  });

  it('加载失败给错误态与重试', () => {
    h.list.current = {
      isPending: false,
      isFetching: false,
      isError: true,
      error: new Error('boom'),
      data: undefined,
    };
    render(<MixcutLibraryPage />);
    expect(screen.getByText('成片加载失败')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /重试/ }));
    expect(h.refetch).toHaveBeenCalled();
  });
});
