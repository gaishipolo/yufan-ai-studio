import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutCutSubtitleOut,
  MixcutOrderOut,
  MixcutOrderSummaryOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import MixcutReviewPage from './ReviewPage';

/**
 * 审片页：列表/详情、通过/驳回（原因必填、remake/discard）、一键通过、审核记录。
 * 视频与 toast 用占位；数据全部来自 mock，专注交互契约。
 */
const h = vi.hoisted(() => ({
  orders: { current: {} as Record<string, unknown> },
  detail: { current: {} as Record<string, unknown> },
  subtitle: { current: {} as Record<string, unknown> },
  subtitleCutId: { current: null as string | null },
  updateSubtitleMutateAsync: vi.fn(),
  updateSubtitlePending: { current: false },
  reviewMutate: vi.fn(),
  approveAllMutate: vi.fn(),
  retryMutate: vi.fn(),
  toastMock: vi.fn(),
  canReadAsset: { current: true },
  canReview: { current: true },
  taxonomyOptions: { current: null as { enabled?: boolean } | null },
}));

vi.mock('@app/entities/mixcut/api/task', () => ({
  useMixcutReviewSummaries: () => h.orders.current,
  useMixcutReviewDetail: (id: string | null) =>
    id
      ? { ...h.detail.current }
      : { data: undefined, isPending: false, isError: false, error: null, refetch: vi.fn() },
  useMixcutCutSubtitle: (cutId: string | null) => {
    h.subtitleCutId.current = cutId;
    return h.subtitle.current;
  },
  useUpdateMixcutCutSubtitle: () => ({
    mutateAsync: h.updateSubtitleMutateAsync,
    isPending: h.updateSubtitlePending.current,
  }),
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
  useRetryMixcutCut: () => ({
    mutate: h.retryMutate,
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
  useCan: (code: string) => {
    if (code === 'mixcut:asset:read') return h.canReadAsset.current;
    if (code === 'mixcut:review') return h.canReview.current;
    return true;
  },
}));

vi.mock('@/shared/lib/toast', () => ({ toast: h.toastMock }));
vi.mock('@app/features/mixcut/ui/RenderVideo', () => ({
  RenderVideo: () => <div>视频占位</div>,
}));
vi.mock('@app/features/mixcut/ui/ApprovedCutsDialog', () => ({
  ApprovedCutsDialog: (props: { open: boolean; initialCutId?: string }) =>
    props.open ? <div>成片弹窗:{props.initialCutId}</div> : null,
}));
vi.mock('@app/features/mixcut/ui/RenderErrorDialog', () => ({
  RenderErrorDialog: (props: { open: boolean; canRetry: boolean }) =>
    props.open ? (
      <div>错误日志弹窗 {props.canRetry ? 'owner' : '只读'}</div>
    ) : null,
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

function summaryOf(
  order: MixcutOrderOut,
  phase: MixcutOrderSummaryOut['phase'] = 'pending_review',
): MixcutOrderSummaryOut {
  return {
    id: order.id,
    title: order.title,
    ownerId: order.ownerId,
    ownerName: order.ownerName ?? '其他用户',
    reviewerId: order.reviewerId,
    reviewerName: '我',
    status: order.status,
    phase,
    cutCount: order.cutCount,
    pendingCount: (order.cuts ?? []).filter((cut) => cut.status === 'pending_review').length,
    approvedCount: (order.cuts ?? []).filter((cut) => cut.status === 'approved').length,
    rejectedCount: (order.cuts ?? []).filter((cut) => cut.status === 'discarded').length,
    createdAt: order.createdAt,
  };
}

function listOf(items: MixcutOrderSummaryOut[]) {
  return {
    data: items,
    isPending: false,
    isFetching: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
}

function detailLoaded(order: MixcutOrderOut, reviews: unknown[] = []) {
  return { ...detailOf(order, reviews), isPending: false, isError: false, error: null, isFetching: false, refetch: vi.fn() };
}

function orderWithAutoSubtitle(overrides: Partial<MixcutOrderOut> = {}): MixcutOrderOut {
  const base = orderOf(overrides);
  return {
    ...base,
    config: { ...base.config, subtitle: { mode: 'auto' } },
  };
}

function subtitleOf(overrides: Partial<MixcutCutSubtitleOut> = {}) {
  const data: MixcutCutSubtitleOut = {
    cutId: 'cut1',
    orderId: 'o1',
    mode: 'auto',
    editable: true,
    version: 0,
    editedBy: '',
    editedAt: null,
    cues: [
      { startSec: 0, endSec: 1.5, text: '第一句' },
      { startSec: 1.5, endSec: 3, text: '第二句' },
    ],
    ...overrides,
  };
  return {
    data,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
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
  h.orders.current = listOf([]);
  h.detail.current = {
    data: undefined,
    isPending: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: vi.fn(),
  };
  h.subtitle.current = {
    data: undefined,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
  h.subtitleCutId.current = null;
  h.updateSubtitleMutateAsync.mockReset();
  h.updateSubtitlePending.current = false;
  h.reviewMutate.mockReset();
  h.approveAllMutate.mockReset();
  h.toastMock.mockReset();
  h.canReadAsset.current = true;
  h.canReview.current = true;
  h.taxonomyOptions.current = null;
});

describe('审片 · 列表与详情', () => {
  it('列表空态；带 ?order 但详情未到时显示加载中', () => {
    renderPage();
    expect(screen.getByText('没有待审的成片')).toBeInTheDocument();

    h.orders.current = listOf([summaryOf(orderOf())]);
    h.detail.current = {
      data: undefined,
      isPending: true,
      isError: false,
      error: null,
      isFetching: true,
      refetch: vi.fn(),
    };
    renderPage('/mixcut/review?order=o1');
    // 头部统计/操作占位 + Tabs 占位 + 详情网格：与真实态等高，避免 44px 下推
    expect(screen.getByTestId('review-detail-tabs-skeleton')).toBeInTheDocument();
    expect(screen.getByTestId('review-detail-skeleton')).toBeInTheDocument();
    // 容器自适应：中栏按视频 16:9 + 37px 头部推导高度，覆盖 1280–1440 全区间
    const video = screen.getByTestId('review-detail-video-skeleton');
    expect(video).toHaveClass('aspect-video');
    expect(screen.getByTestId('review-detail-video-header')).toHaveClass('h-[43px]');
    expect(screen.getByTestId('review-detail-skeleton')).toHaveClass('xl:items-stretch');
    expect(screen.queryByText('审片数据加载中…')).not.toBeInTheDocument();
  });

  it('选中工单显示统计、过滤与逐条素材/时长', () => {
    const order = orderOf();
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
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

  it('重做/重试/烧录中的 cut 计入「处理中 N」而不是待审', () => {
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    expect(
      screen.getByText('已通过 0 · 已驳回 0 · 待审 0 · 处理中 1 · 生成人 其他用户'),
    ).toBeInTheDocument();
  });
});

describe('审片 · 已通过成片弹窗', () => {
  it('已通过那条的“查看成片”打开当前页弹窗，不跳资产库', () => {
    const order = orderOf();
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    fireEvent.click(screen.getByRole('button', { name: /^通过\s*1$/ }));
    fireEvent.click(screen.getByRole('button', { name: '查看成片' }));
    expect(screen.getByText('成片弹窗:cut2')).toBeInTheDocument();
  });
});

describe('审片 · 通过', () => {
  it('逐条通过发送 approve 并提示入库', () => {
    const order = orderOf();
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order, [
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    expect(screen.getByText(/字幕：字幕\.srt（SRT）/)).toBeInTheDocument();
    expect(screen.getByText(/配乐：BGM\.mp3 · 音量 40%/)).toBeInTheDocument();
    expect(screen.queryByText(/后续支持/)).not.toBeInTheDocument();
    expect(screen.queryByText('正文不展示')).not.toBeInTheDocument();
  });

  it('自动字幕显示「字幕：自动字幕（语音识别）· 审片通过后烧录」', () => {
    const order = orderOf({
      config: {
        schemaVersion: 2,
        segments: [],
        subtitle: { mode: 'auto', format: 'srt', content: null, name: '' },
      },
    });
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    expect(
      screen.getByText('字幕：自动字幕（语音识别）· 审片通过后烧录'),
    ).toBeInTheDocument();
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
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
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);

    renderPage('/mixcut/review?order=o1');

    expect(h.taxonomyOptions.current).toMatchObject({ enabled: false });
    expect(screen.getByText(/后端类别/)).toBeInTheDocument();
    expect(screen.getByText(/生成人 张三/)).toBeInTheDocument();
  });

  it('有 asset:read 时仍请求词表', () => {
    h.canReadAsset.current = true;
    const order = orderWithBackendCategory();
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);

    renderPage('/mixcut/review?order=o1');

    expect(h.taxonomyOptions.current).toMatchObject({ enabled: true });
  });
});

describe('审片 · 错误态与骨架', () => {
  it('列表失败显示错误态与重试，不伪装空态', () => {
    const reload = vi.fn();
    h.orders.current = {
      data: undefined,
      isPending: false,
      isFetching: false,
      isError: true,
      error: new Error('网络中断'),
      refetch: reload,
    };
    renderPage();

    expect(screen.getByText('待审队列加载失败')).toBeInTheDocument();
    expect(screen.queryByText('没有待审的成片')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('列表加载中显示固定尺寸骨架', () => {
    h.orders.current = {
      data: undefined,
      isPending: true,
      isFetching: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    renderPage();

    expect(screen.getAllByTestId('mixcut-order-card-skeleton')).toHaveLength(6);
    // 审片卡没有操作条：骨架不能带 footer（保持 224px）
    expect(
      screen.queryAllByTestId('mixcut-order-card-skeleton-actions'),
    ).toHaveLength(0);
    expect(screen.queryByText('没有待审的成片')).not.toBeInTheDocument();
  });

  it('详情失败显示错误态与重试', () => {
    const reload = vi.fn();
    h.detail.current = {
      data: undefined,
      isPending: false,
      isError: true,
      error: new Error('没有审片权限'),
      isFetching: false,
      refetch: reload,
    };
    renderPage('/mixcut/review?order=o1');

    expect(screen.getByText('审片数据加载失败')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(reload).toHaveBeenCalledTimes(1);
  });
});


describe('审片 · 失败 cut 的错误日志入口', () => {
  it('失败 cut 可查看错误日志；非 owner 不显示重试', () => {
    const order = orderOf({
      status: 'failed',
      cuts: [
        {
          id: 'cut_failed',
          index: 0,
          status: 'failed',
          picks: [],
          render: {
            id: 'render_1',
            attempt: 2,
            status: 'failed',
            progress: 0,
            error: '渲染失败，请重试',
          },
        },
      ],
    });
    h.orders.current = listOf([summaryOf(order, 'failed')]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    expect(screen.queryByRole('button', { name: '重试' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看错误日志' }));
    expect(screen.getByText('错误日志弹窗 只读')).toBeInTheDocument();
  });
});

describe('审片 · 识别文本编辑与烧录', () => {
  function renderAuto(
    order: MixcutOrderOut,
    subtitle: Record<string, unknown> = subtitleOf(),
  ) {
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
    h.subtitle.current = subtitle;
    return renderPage('/mixcut/review?order=o1');
  }

  it('自动字幕待审成片展示时间与可编辑文本，保存只改文字', async () => {
    const order = orderWithAutoSubtitle();
    h.updateSubtitleMutateAsync.mockResolvedValue({});
    renderAuto(order);

    expect(h.subtitleCutId.current).toBe('cut1');
    const time = screen.getByText('00:00.0 – 00:01.5');
    expect(time.tagName).toBe('SPAN');
    expect(screen.queryByDisplayValue('00:00.0 – 00:01.5')).not.toBeInTheDocument();
    expect(screen.getByLabelText('第 1 句字幕')).toHaveValue('第一句');
    const second = screen.getByLabelText('第 2 句字幕');
    expect(second).toHaveValue('第二句');

    fireEvent.change(second, { target: { value: '改后第二句' } });
    expect(screen.getByText('有未保存的修改')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '保存文本' }));

    await waitFor(() =>
      expect(h.updateSubtitleMutateAsync).toHaveBeenCalledWith({
        cutId: 'cut1',
        body: { expectedVersion: 0, texts: ['第一句', '改后第二句'] },
      }),
    );
    await waitFor(() =>
      expect(h.toastMock).toHaveBeenCalledWith('字幕文本已保存'),
    );
    expect(screen.getByText('00:00.0 – 00:01.5').tagName).toBe('SPAN');
  });

  it('有未保存修改时点击通过先保存再审批', async () => {
    const order = orderWithAutoSubtitle();
    h.updateSubtitleMutateAsync.mockResolvedValue({});
    renderAuto(order);

    fireEvent.change(screen.getByLabelText('第 1 句字幕'), {
      target: { value: '改后第一句' },
    });
    fireEvent.click(screen.getByRole('button', { name: '通过' }));

    await waitFor(() =>
      expect(h.updateSubtitleMutateAsync).toHaveBeenCalledWith({
        cutId: 'cut1',
        body: { expectedVersion: 0, texts: ['改后第一句', '第二句'] },
      }),
    );
    await waitFor(() =>
      expect(h.reviewMutate).toHaveBeenCalledWith(
        { id: 'cut1', body: { decision: 'approve' } },
        expect.any(Object),
      ),
    );
    expect(
      h.updateSubtitleMutateAsync.mock.invocationCallOrder[0],
    ).toBeLessThan(h.reviewMutate.mock.invocationCallOrder[0]);
  });

  it('保存失败时阻断通过', async () => {
    const order = orderWithAutoSubtitle();
    h.updateSubtitleMutateAsync.mockRejectedValue(new Error('保存失败'));
    renderAuto(order);

    fireEvent.change(screen.getByLabelText('第 1 句字幕'), {
      target: { value: '改后第一句' },
    });
    fireEvent.click(screen.getByRole('button', { name: '通过' }));

    await waitFor(() => expect(h.toastMock).toHaveBeenCalledWith('保存失败'));
    expect(h.updateSubtitleMutateAsync).toHaveBeenCalledTimes(1);
    expect(h.reviewMutate).not.toHaveBeenCalled();
  });

  it('版本冲突提示刷新并重取字幕', async () => {
    const order = orderWithAutoSubtitle();
    const subtitle = subtitleOf();
    h.updateSubtitleMutateAsync.mockRejectedValue(
      new ApiError('字幕文本已被更新，请刷新后重试', 40996, {
        reason: '字幕文本已被更新，请刷新后重试',
      }),
    );
    renderAuto(order, subtitle);

    fireEvent.change(screen.getByLabelText('第 1 句字幕'), {
      target: { value: '改后第一句' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存文本' }));

    await waitFor(() =>
      expect(h.toastMock).toHaveBeenCalledWith(
        expect.stringContaining('刷新'),
      ),
    );
    expect(subtitle.refetch).toHaveBeenCalledTimes(1);
  });

  it('只读态展示时间与文本，不显示输入框和保存按钮', () => {
    const order = orderWithAutoSubtitle();
    renderAuto(order, subtitleOf({ editable: false }));

    expect(screen.getByText('00:00.0 – 00:01.5')).toBeInTheDocument();
    expect(screen.getByText('第一句')).toBeInTheDocument();
    expect(screen.queryByLabelText('第 1 句字幕')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存文本' })).not.toBeInTheDocument();
  });

  it('旧版 auto 无识别文本显示不可编辑提示', () => {
    const order = orderWithAutoSubtitle();
    renderAuto(order, subtitleOf({ editable: false, cues: [] }));

    expect(
      screen.getByText('这条成片为旧版渲染，无识别文本可编辑'),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('第 1 句字幕')).not.toBeInTheDocument();
  });

  it('空识别结果提示没有识别到语音文本，不出输入框', () => {
    const order = orderWithAutoSubtitle();
    renderAuto(order, subtitleOf({ editable: true, cues: [] }));

    expect(screen.getByText('这条成片没有识别到语音文本')).toBeInTheDocument();
    expect(screen.queryByLabelText('第 1 句字幕')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存文本' })).not.toBeInTheDocument();
  });

  it('手动字幕不请求也不渲染识别文本区', () => {
    const order = orderOf({
      config: {
        schemaVersion: 2,
        segments: [],
        subtitle: {
          mode: 'manual',
          format: 'srt',
          content: '1\n00:00:00,000 --> 00:00:01,000\nhi',
          name: 'a.srt',
        },
      },
    });
    h.orders.current = listOf([summaryOf(order)]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    expect(h.subtitleCutId.current).toBeNull();
    expect(screen.queryByText('识别文本')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('第 1 句字幕')).not.toBeInTheDocument();
  });

  it('通过后进入烧录中：显示文案且不出现通过/驳回按钮', () => {
    const order = orderWithAutoSubtitle({
      status: 'rendering',
      cuts: [
        {
          id: 'cut1',
          index: 0,
          status: 'queued',
          picks: [],
          render: { id: 'r2', attempt: 2, kind: 'final', status: 'queued', progress: 20 },
        },
      ],
    });
    h.orders.current = listOf([summaryOf(order, 'rendering')]);
    h.detail.current = detailLoaded(order);
    renderPage('/mixcut/review?order=o1');

    expect(screen.getByText('正在烧录字幕…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '通过' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '驳回' })).not.toBeInTheDocument();
  });

  it('字幕文本加载中禁用通过', () => {
    const order = orderWithAutoSubtitle();
    renderAuto(order, {
      data: undefined,
      isPending: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    });

    expect(screen.getByText('正在读取识别文本…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '通过' })).toBeDisabled();
  });

  it('owner 无 mixcut:review 权限也按后端 editable 显示可编辑输入', () => {
    h.canReview.current = false;
    const order = orderWithAutoSubtitle();
    renderAuto(order, subtitleOf({ editable: true }));

    expect(screen.getByLabelText('第 1 句字幕')).toBeEnabled();
    expect(screen.getByRole('button', { name: '保存文本' })).toBeInTheDocument();
  });
});
