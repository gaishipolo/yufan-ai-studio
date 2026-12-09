import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderOut } from '@/shared/api/schema';
import MixcutReviewPage from './ReviewPage';

/**
 * 审片页：列表/详情、通过/驳回（原因必填、remake/discard）、一键通过、审核记录。
 * 视频与 toast 用占位；数据全部来自 mock，专注交互契约。
 */
const h = vi.hoisted(() => ({
  orders: { current: { data: [] as MixcutOrderOut[], isLoading: false } },
  detail: { current: {} as Record<string, unknown> },
  reviewMutate: vi.fn(),
  approveAllMutate: vi.fn(),
  toastMock: vi.fn(),
  canReadAsset: { current: true },
  taxonomyOptions: { current: null as { enabled?: boolean } | null },
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutReviewOrders: () => h.orders.current,
  useMixcutReviewDetail: (id: string | null) =>
    id ? { ...h.detail.current } : { data: undefined },
  useMixcutTaxonomy: (_params: unknown, options?: { enabled?: boolean }) => {
    h.taxonomyOptions.current = options ?? null;
    return {
      data: {
        categories: [
          { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1, frameworkCount: 0 },
          { id: 'cat_back', name: '后段', sortOrder: 2, assetCount: 1, frameworkCount: 0 },
        ],
        tags: [],
        unclassified: 0,
      },
    };
  },
  useReviewMixcutCut: () => ({
    mutate: h.reviewMutate,
    isPending: false,
    variables: undefined,
  }),
  useApproveAllMixcutCuts: () => ({
    mutate: h.approveAllMutate,
    isPending: false,
  }),
}));

vi.mock('@/shared/access/use-access', () => ({
  useSubject: () => ({ id: 'u1' }),
  useCan: (code: string) =>
    code === 'mixcut:asset:read' ? h.canReadAsset.current : true,
}));

vi.mock('@/shared/lib/toast', () => ({ toast: h.toastMock }));
vi.mock('@/features/mixcut/ui/RenderVideo', () => ({
  RenderVideo: () => <div>视频占位</div>,
}));

function orderOf(overrides: Partial<MixcutOrderOut> = {}): MixcutOrderOut {
  return {
    id: 'o1',
    title: '审片工单',
    ownerId: 'u2',
    reviewerId: 'u1',
    frameworkId: '',
    productId: 'p1',
    status: 'pending_review',
    cutCount: 2,
    config: { schemaVersion: 2, segments: [] },
    createdAt: '2026-12-09T00:00:00Z',
    cuts: [
      {
        id: 'cut1',
        index: 0,
        status: 'pending_review',
        picks: [
          { segmentKey: 's_1', categoryId: 'cat_front', assetId: 'a1', name: '前段素材.mp4', durationSec: 3 },
          { segmentKey: 's_2', categoryId: 'cat_back', assetId: 'a2', name: '后段素材.mp4', durationSec: 2 },
        ],
        render: {
          id: 'r1',
          attempt: 1,
          status: 'succeeded',
          progress: 100,
          videoUrl: 'blob:video',
        },
      },
      {
        id: 'cut2',
        index: 1,
        status: 'approved',
        picks: [],
        render: { id: 'r2', attempt: 1, status: 'succeeded', progress: 100, libraryAssetId: 'lib_2' },
      },
    ],
    ...overrides,
  };
}

function detailOf(order: MixcutOrderOut, reviews: unknown[] = []) {
  return {
    data: {
      order,
      reviews,
      approvedCount: 1,
      rejectedCount: 0,
      pendingCount: 1,
    },
  };
}

function renderPage(entry = '/mixcut/review') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <MixcutReviewPage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  h.orders.current = { data: [], isLoading: false };
  h.detail.current = { data: undefined };
  h.reviewMutate.mockReset();
  h.approveAllMutate.mockReset();
  h.toastMock.mockReset();
  h.canReadAsset.current = true;
  h.taxonomyOptions.current = null;
});

describe('审片 · 列表与详情', () => {
  it('列表空态；带 ?order 但详情未到时显示加载中', () => {
    renderPage();
    expect(screen.getByText('没有待审的成片')).toBeInTheDocument();

    h.orders.current = { data: [orderOf()], isLoading: false };
    renderPage('/mixcut/review?order=o1');
    expect(screen.getByText('审片数据加载中…')).toBeInTheDocument();
  });

  it('选中工单显示统计、过滤与逐条素材/时长', () => {
    const order = orderOf();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    expect(
      screen.getByText('已通过 1 · 已驳回 0 · 待审 1 · 生成人 其他用户'),
    ).toBeInTheDocument();
    expect(screen.getAllByText('待审').length).toBeGreaterThan(0);
    expect(screen.getByText('视频占位')).toBeInTheDocument();
    expect(screen.getByText('前段素材.mp4')).toBeInTheDocument();
    expect(screen.getByText('后段素材.mp4')).toBeInTheDocument();
    expect(screen.getAllByText(/前段/).length).toBeGreaterThan(0);
  });

  it('重做中的 cut 计入「重做中 N」而不是待审', () => {
    const order = orderOf({
      status: 'rendering',
      cuts: [
        {
          id: 'cut1',
          index: 0,
          status: 'queued',
          picks: [],
          render: { id: 'r1', attempt: 2, status: 'queued', progress: 0 },
        },
      ],
    });
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    expect(
      screen.getByText('已通过 0 · 已驳回 0 · 待审 0 · 重做中 1 · 生成人 其他用户'),
    ).toBeInTheDocument();
  });
});

describe('审片 · 通过', () => {
  it('逐条通过发送 approve 并提示入库', () => {
    const order = orderOf();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    fireEvent.click(screen.getByRole('button', { name: '通过' }));

    const [variables, options] = h.reviewMutate.mock.calls[0];
    expect(variables).toEqual({ id: 'cut1', body: { decision: 'approve' } });
    options.onSuccess();
    expect(h.toastMock).toHaveBeenCalledWith('已通过并入库');
  });
});

describe('审片 · 驳回', () => {
  it('原因必填；选择废弃这条后发送 reject/discard', () => {
    const order = orderOf();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    fireEvent.click(screen.getByRole('button', { name: '驳回' }));
    const confirm = screen.getByRole('button', { name: '确认驳回' });
    expect(confirm).toBeDisabled();

    fireEvent.change(screen.getByRole('textbox'), { target: { value: '画面不合格' } });
    fireEvent.click(screen.getByLabelText('废弃这条'));
    fireEvent.click(confirm);

    const [variables, options] = h.reviewMutate.mock.calls[0];
    expect(variables).toEqual({
      id: 'cut1',
      body: { decision: 'reject', reason: '画面不合格', onReject: 'discard' },
    });
    options.onSuccess();
    expect(h.toastMock).toHaveBeenCalledWith('已废弃');
  });
});

describe('审片 · 一键通过', () => {
  it('部分失败与全部成功给不同文案', () => {
    const order = orderOf();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    fireEvent.click(screen.getByRole('button', { name: '一键全部通过' }));
    fireEvent.click(screen.getByRole('button', { name: '确认' }));

    const [orderId, options] = h.approveAllMutate.mock.calls[0];
    expect(orderId).toBe('o1');
    options.onSuccess({ results: [{ ok: true }, { ok: false }] });
    expect(h.toastMock).toHaveBeenCalledWith('通过完成，1 条失败');
  });

  it('全部成功时提示已全部通过', () => {
    const order = orderOf();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    fireEvent.click(screen.getByRole('button', { name: '一键全部通过' }));
    fireEvent.click(screen.getByRole('button', { name: '确认' }));
    h.approveAllMutate.mock.calls[0][1].onSuccess({ results: [{ ok: true }] });
    expect(h.toastMock).toHaveBeenCalledWith('剩余成片已全部通过');
  });
});

describe('审片 · 审核记录', () => {
  it('显示通过与驳回的原因', () => {
    const order = orderOf();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order, [
      {
        id: 'rev1',
        orderId: 'o1',
        cutId: 'cut1',
        renderId: 'r1',
        reviewerId: 'u1',
        decision: 'approve',
        reason: '',
        createdAt: '2026-12-09T00:00:00Z',
      },
      {
        id: 'rev2',
        orderId: 'o1',
        cutId: 'cut2',
        renderId: 'r2',
        reviewerId: 'u1',
        decision: 'reject',
        reason: '画面不合格',
        createdAt: '2026-12-09T00:01:00Z',
      },
    ]);
    renderPage('/mixcut/review?order=o1');

    expect(screen.getByText('审核记录')).toBeInTheDocument();
    expect(screen.getAllByText(/通过/).length).toBeGreaterThan(0);
    expect(screen.getByText(/驳回 · 画面不合格/)).toBeInTheDocument();
  });
});
describe('审片 · 媒体信息', () => {
  it('展示真实字幕/配乐信息，不再出现「后续支持」占位', () => {
    const order = orderOf({
      config: {
        schemaVersion: 2,
        segments: [],
        subtitle: { format: 'srt', content: '正文不展示', name: '字幕.srt' },
        music: { assetId: 'a1', name: 'BGM.mp3', volume: 0.4 },
      },
    });
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    expect(screen.getByText(/字幕：字幕\.srt（SRT）/)).toBeInTheDocument();
    expect(screen.getByText(/配乐：BGM\.mp3 · 音量 40%/)).toBeInTheDocument();
    expect(screen.queryByText(/后续支持/)).not.toBeInTheDocument();
    expect(screen.queryByText('正文不展示')).not.toBeInTheDocument();
  });
});

describe('审片 · 生成人与类别上下文', () => {
  it('优先使用后端返回的 ownerName 与 pick.categoryName（审片人无素材库词表）', () => {
    const order = orderOf({
      ownerName: '张三',
      cuts: [
        {
          id: 'cut1',
          index: 0,
          status: 'pending_review',
          picks: [
            {
              segmentKey: 's_1',
              categoryId: 'cat_unknown',
              categoryName: '外部类别',
              assetId: 'a1',
              name: '素材.mp4',
              durationSec: 3,
            },
          ],
          render: {
            id: 'r1',
            attempt: 1,
            status: 'succeeded',
            progress: 100,
            videoUrl: 'blob:video',
          },
        },
      ],
    });
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);
    renderPage('/mixcut/review?order=o1');

    expect(screen.getByText(/生成人 张三/)).toBeInTheDocument();
    expect(screen.getByText(/外部类别/)).toBeInTheDocument();
  });
});

describe('审片 · 分类词表按权限请求', () => {
  function orderWithBackendCategory(): MixcutOrderOut {
    return orderOf({
      ownerName: '张三',
      cuts: [
        {
          id: 'cut1',
          index: 0,
          status: 'pending_review',
          picks: [
            {
              segmentKey: 's_1',
              categoryId: 'cat_unreachable',
              categoryName: '后端类别',
              assetId: 'a1',
              name: '素材.mp4',
              durationSec: 3,
            },
          ],
          render: {
            id: 'r1',
            attempt: 1,
            status: 'succeeded',
            progress: 100,
            videoUrl: 'blob:video',
          },
        },
      ],
    });
  }

  it('审片人无 asset:read：不请求词表，仍显示后端类别名与生成人', () => {
    h.canReadAsset.current = false;
    const order = orderWithBackendCategory();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);

    renderPage('/mixcut/review?order=o1');

    expect(h.taxonomyOptions.current).toMatchObject({ enabled: false });
    expect(screen.getByText(/后端类别/)).toBeInTheDocument();
    expect(screen.getByText(/生成人 张三/)).toBeInTheDocument();
  });

  it('有 asset:read 时仍请求词表', () => {
    h.canReadAsset.current = true;
    const order = orderWithBackendCategory();
    h.orders.current = { data: [order], isLoading: false };
    h.detail.current = detailOf(order);

    renderPage('/mixcut/review?order=o1');

    expect(h.taxonomyOptions.current).toMatchObject({ enabled: true });
  });
});
