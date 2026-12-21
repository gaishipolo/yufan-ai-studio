import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutCategoryOut,
  MixcutOrderOut,
  MixcutVoiceoverStatusOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { EditDraftModal } from './EditDraftModal';

/**
 * 草稿编辑：产品/目录查询状态、保存前的预估门禁、条数夹紧。
 * 段编辑器替换为空组件，只保留需要验证的输入与按钮。
 */
const h = vi.hoisted(() => ({
  products: { current: {} as Record<string, unknown> },
  folders: { current: {} as Record<string, unknown> },
  reviewers: { current: {} as Record<string, unknown> },
  estimate: { current: {} as Record<string, unknown> },
  estimateMutate: vi.fn(),
  prepareMutate: vi.fn(),
  updateMutate: vi.fn(),
  productsRefetch: vi.fn(),
  foldersRefetch: vi.fn(),
  toastMock: vi.fn(),
  segmentProps: { current: null as Record<string, unknown> | null },
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useUpdateMixcutDraft: () => ({ mutate: h.updateMutate, isPending: false }),
  useEstimateMixcutOrder: () => ({ ...h.estimate.current, mutate: h.estimateMutate }),
  usePrepareMixcutVoiceover: () => ({ mutate: h.prepareMutate, isPending: false }),
  useMixcutProducts: () => h.products.current,
  useMixcutFolders: () => h.folders.current,
  useMixcutReviewers: () => h.reviewers.current,
}));
vi.mock('@/shared/lib/toast', () => ({ toast: h.toastMock }));
vi.mock('./SegmentEditor', () => ({
  SegmentEditor: (props: Record<string, unknown>) => {
    h.segmentProps.current = props;
    return null;
  },
}));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 2, frameworkCount: 0 },
];

const ORDER: MixcutOrderOut = {
  id: 'o1',
  title: '旧工单',
  ownerId: 'u1',
  reviewerId: '',
  frameworkId: '',
  productId: 'prod_1',
  status: 'draft',
  cutCount: 1,
  config: {
    schemaVersion: 2,
    segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
  },
  createdAt: '2026-12-01T00:00:00Z',
};

type PrepareOptions = {
  onSuccess: (data: MixcutVoiceoverStatusOut) => void;
  onError: (error: unknown) => void;
};

const VOICEOVER_READY: MixcutVoiceoverStatusOut = {
  enabled: true,
  model: 'demo-asr',
  modelVersion: 'demo-v1',
  language: 'zh',
  total: 1,
  succeeded: 1,
  pending: 0,
  running: 0,
  failed: 0,
  noAudio: 0,
  ready: true,
  enqueued: 0,
  failedAssetIds: [],
  failedTruncated: false,
};

const VOICEOVER_NOT_READY: MixcutVoiceoverStatusOut = {
  ...VOICEOVER_READY,
  succeeded: 0,
  pending: 1,
  ready: false,
};

const ORDER_WITH_LIMITS: MixcutOrderOut = {
  ...ORDER,
  config: {
    ...ORDER.config,
    limits: { assetMaxUsesPerOrder: 3, cutMaxDurationSec: 45 },
  },
};

function estimateOf(overrides: Record<string, unknown> = {}) {
  return {
    isPending: false,
    isError: false,
    error: null,
    data: { maxCuts: 1, previewSeed: 'seed-1', segments: [], globalCutMaxDurationSec: 90 },
    ...overrides,
  };
}

function renderModal(order: MixcutOrderOut | null = ORDER) {
  return render(
    <EditDraftModal
      open
      order={order}
      categories={CATEGORIES}
      tags={[]}
      onClose={vi.fn()}
    />,
  );
}

beforeEach(() => {
  h.estimateMutate.mockReset();
  h.prepareMutate.mockReset();
  h.updateMutate.mockReset();
  h.productsRefetch.mockReset();
  h.foldersRefetch.mockReset();
  h.toastMock.mockReset();
  h.segmentProps.current = null;
  h.products.current = {
    data: [{ id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 1 }],
    isLoading: false,
    isError: false,
    error: null,
    refetch: h.productsRefetch,
  };
  h.folders.current = {
    data: [],
    isLoading: false,
    isError: false,
    error: null,
    refetch: h.foldersRefetch,
  };
  h.reviewers.current = { data: [], isLoading: false, isError: false, error: null };
  h.estimate.current = estimateOf();
});

describe('草稿编辑 · 产品与目录查询状态', () => {
  it('产品加载中显示提示，不把失败/加载伪装成「未选择」', () => {
    h.products.current = {
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: h.productsRefetch,
    };
    renderModal();

    expect(screen.getByText(/产品加载中/)).toBeInTheDocument();
    expect(screen.queryByText(/产品：未选择/)).not.toBeInTheDocument();
  });

  it('产品加载失败显示错误与重试，不显示「未选择」', async () => {
    const user = userEvent.setup();
    h.products.current = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error('产品 503'),
      refetch: h.productsRefetch,
    };
    renderModal();

    expect(screen.getByText('产品加载失败')).toBeInTheDocument();
    expect(screen.queryByText(/产品：未选择/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.productsRefetch).toHaveBeenCalledTimes(1);
  });

  it('产品有缓存 + 失败：显示缓存名称，错误条仍在', async () => {
    const user = userEvent.setup();
    h.products.current = {
      data: [{ id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 1 }],
      isLoading: false,
      isError: true,
      error: new Error('产品 503'),
      refetch: h.productsRefetch,
    };
    renderModal();

    expect(screen.getByText(/产品：春装/)).toBeInTheDocument();
    expect(screen.queryByText(/产品：读取失败/)).not.toBeInTheDocument();
    expect(screen.getByText('产品加载失败')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.productsRefetch).toHaveBeenCalledTimes(1);
  });

  it('产品成功为空时仍是「未选择」（真空与失败分开）', () => {
    h.products.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: h.productsRefetch,
    };
    renderModal();

    expect(screen.getByText(/产品：未选择/)).toBeInTheDocument();
  });

  it('目录加载失败：错误可重试，且传给段编辑器的是 undefined', async () => {
    const user = userEvent.setup();
    h.folders.current = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error('目录 503'),
      refetch: h.foldersRefetch,
    };
    renderModal();

    expect(screen.getByText('目录加载失败')).toBeInTheDocument();
    expect(h.segmentProps.current?.folders).toBeUndefined();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.foldersRefetch).toHaveBeenCalledTimes(1);
  });

  it('目录有缓存 + 失败：传给段编辑器的仍是缓存目录，错误条仍在', async () => {
    const user = userEvent.setup();
    const cached = [
      {
        id: 'f_root',
        productId: 'prod_1',
        parentId: '',
        name: '缓存目录',
        sortOrder: 1,
        assetCount: 2,
      },
    ];
    h.folders.current = {
      data: cached,
      isLoading: false,
      isError: true,
      error: new Error('目录 503'),
      refetch: h.foldersRefetch,
    };
    renderModal();

    expect(screen.getByText('目录加载失败')).toBeInTheDocument();
    expect(h.segmentProps.current?.folders).toEqual(cached);

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.foldersRefetch).toHaveBeenCalledTimes(1);
  });

  it('目录加载中传 undefined；成功为空传空数组', () => {
    h.folders.current = {
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: h.foldersRefetch,
    };
    const view = renderModal();
    expect(screen.getByText(/目录加载中/)).toBeInTheDocument();
    expect(h.segmentProps.current?.folders).toBeUndefined();

    h.folders.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: h.foldersRefetch,
    };
    view.rerender(
      <EditDraftModal open order={ORDER} categories={CATEGORIES} tags={[]} onClose={vi.fn()} />,
    );
    expect(h.segmentProps.current?.folders).toEqual([]);
  });
});

describe('草稿编辑 · 保存前的预估门禁', () => {
  it('预估中不可保存，点击不发更新请求', async () => {
    const user = userEvent.setup();
    h.estimate.current = estimateOf({ isPending: true, data: undefined });
    renderModal();

    const save = screen.getByRole('button', { name: '保存草稿' });
    expect(save).toBeDisabled();
    expect(screen.getByText('正在预估…')).toBeInTheDocument();

    await user.click(save);
    expect(h.updateMutate).not.toHaveBeenCalled();
  });

  it('预估失败不可保存，显示原因与「重试预估」', async () => {
    const user = userEvent.setup();
    h.estimate.current = estimateOf({
      isError: true,
      error: new ApiError('预估 503', 50300),
      data: undefined,
    });
    renderModal();

    const save = screen.getByRole('button', { name: '保存草稿' });
    expect(save).toBeDisabled();
    expect(screen.getByText(/预估失败/)).toBeInTheDocument();

    const beforeRetry = h.estimateMutate.mock.calls.length;
    await user.click(screen.getByRole('button', { name: '重试预估' }));
    expect(h.estimateMutate.mock.calls.length).toBe(beforeRetry + 1);

    await user.click(save);
    expect(h.updateMutate).not.toHaveBeenCalled();
  });

  it('没有预估结果时不可保存', async () => {
    const user = userEvent.setup();
    h.estimate.current = estimateOf({ data: undefined });
    renderModal();

    expect(screen.getByText('还没有预估结果')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate).not.toHaveBeenCalled();
  });

  it('maxCuts 缺失时不按 0 处理，也不显示「最多可出 0 条」', () => {
    h.estimate.current = estimateOf({
      data: { maxCuts: null, previewSeed: 'seed-1', segments: [] },
    });
    renderModal();

    expect(screen.getByText('还没有可用条数')).toBeInTheDocument();
    expect(screen.queryByText(/最多可出 0 条/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled();
  });

  it('可用条数不足时不可保存，原因带两个数字', async () => {
    const user = userEvent.setup();
    h.estimate.current = estimateOf({
      data: { maxCuts: 2, previewSeed: 'seed-1', segments: [] },
    });
    renderModal({ ...ORDER, cutCount: 3 });

    expect(screen.getByText(/最多可出 2 条/)).toBeInTheDocument();
    expect(screen.getByText(/3 条/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate).not.toHaveBeenCalled();
  });

  it('预估足够时正常保存', async () => {
    const user = userEvent.setup();
    h.estimate.current = estimateOf({
      data: { maxCuts: 3, previewSeed: 'seed-1', segments: [] },
    });
    renderModal({ ...ORDER, cutCount: 3 });

    const save = screen.getByRole('button', { name: '保存草稿' });
    expect(save).toBeEnabled();
    await user.click(save);

    expect(h.updateMutate).toHaveBeenCalledTimes(1);
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      id: 'o1',
      body: { cutCount: 3 },
    });
  });

  it('order 为空时不可保存（既有行为）', () => {
    renderModal(null);
    expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled();
  });
});

describe('草稿编辑 · 条数夹紧', () => {
  it('51/1.9/0/空/7.9 → 50/1/1/1/7，保存 body 与输入一致', async () => {
    const user = userEvent.setup();
    h.estimate.current = estimateOf({
      data: { maxCuts: 50, previewSeed: 'seed-1', segments: [] },
    });
    renderModal();

    const input = screen.getByRole('spinbutton', { name: '出几条成片' });
    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    fireEvent.change(input, { target: { value: '1.9' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '0' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '7.9' } });
    expect(input).toHaveValue(7);

    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({ body: { cutCount: 50 } });
  });
});

describe('草稿编辑 · 两个上限输入', () => {
  it('成片上限的上界只取预估响应的全局值：全局 90，输入 120 夹到 90 并写进保存 body', async () => {
    const user = userEvent.setup();
    renderModal();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '120' } });
    expect(input).toHaveValue(90);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { limits: { cutMaxDurationSec: 90 } } },
    });
  });

  it('防棘轮：全局 120，先填 60、响应生效值 60，再填 80 不被夹成 60', () => {
    h.estimate.current = estimateOf({
      data: {
        maxCuts: 1,
        previewSeed: 'seed-1',
        segments: [],
        cutMaxDurationSec: 120,
        globalCutMaxDurationSec: 120,
      },
    });
    const view = renderModal();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '60' } });
    expect(input).toHaveValue(60);

    // 后端回包：这一单生效 60，运维全局仍是 120
    h.estimate.current = estimateOf({
      data: {
        maxCuts: 1,
        previewSeed: 'seed-1',
        segments: [],
        cutMaxDurationSec: 60,
        globalCutMaxDurationSec: 120,
      },
    });
    view.rerender(
      <EditDraftModal open order={ORDER} categories={CATEGORIES} tags={[]} onClose={vi.fn()} />,
    );

    fireEvent.change(input, { target: { value: '80' } });
    // 把生效值 60 当上界就会在这里变回 60（棘轮）
    expect(input).toHaveValue(80);
  });

  it('全局值缺失：不夹上界、不抛错，显示中性提示', () => {
    h.estimate.current = estimateOf({
      data: { maxCuts: 1, previewSeed: 'seed-1', segments: [], globalCutMaxDurationSec: null },
    });
    renderModal();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '500' } });
    expect(input).toHaveValue(500);
    expect(screen.getByText(/暂时拿不到全局上限/)).toBeInTheDocument();
  });

  it('预估失败时不拿上一次回包的全局值当上界', () => {
    h.estimate.current = estimateOf({
      isError: true,
      error: new Error('预估 503'),
      data: {
        maxCuts: 1,
        previewSeed: 'seed-1',
        segments: [],
        globalCutMaxDurationSec: 90,
      },
    });
    renderModal();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '500' } });
    expect(input).toHaveValue(500);
    expect(screen.getByText(/暂时拿不到全局上限/)).toBeInTheDocument();
  });

  it('同一素材最多用夹到 [0,50] 并取整，0 表示不限，保存 body 与显示一致', async () => {
    const user = userEvent.setup();
    renderModal();

    const input = screen.getByLabelText('同一素材全单最多使用次数');
    expect(input).toHaveValue(0);
    expect(screen.getByText(/0 = 不限/)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    fireEvent.change(input, { target: { value: '1.9' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue(0);

    fireEvent.change(input, { target: { value: '7.9' } });
    expect(input).toHaveValue(7);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { limits: { assetMaxUsesPerOrder: 7 } } },
    });
  });

  it('历史草稿没有 limits：不动输入直接保存，不悄悄补写 limits 键', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { schemaVersion: 2 } },
    });
    expect(
      (h.updateMutate.mock.calls[0][0] as { body: { config: { limits?: unknown } } }).body
        .config.limits,
    ).toBeUndefined();
  });

  it('已有 limits：不动输入直接保存，原值逐字回传', async () => {
    const user = userEvent.setup();
    renderModal(ORDER_WITH_LIMITS);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { limits: { assetMaxUsesPerOrder: 3, cutMaxDurationSec: 45 } } },
    });
  });
});

describe('草稿编辑 · 视觉扰动档位', () => {
  it('旧草稿没有 dedupe：显示「无」、无画面扰动开关，保存写显式 none', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);

    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.queryByRole('checkbox', { name: /画面扰动/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    expect(h.updateMutate).toHaveBeenCalledTimes(1);
    const body = h.updateMutate.mock.calls[0][0] as {
      body: { config: { dedupe?: unknown } };
    };
    expect(body.body.config.dedupe).toEqual({
      overlap: 'none',
      visual: false,
      visualLevel: 'none',
      voiceover: 'off',
    });
  });

  it('选择档位后保存 body 带 visualLevel，旧字段清零，并显示 cap=0 不限', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);

    await user.click(screen.getByRole('radio', { name: '强' }));
    expect(screen.getByText(/同一素材使用次数：不限/)).toBeInTheDocument();
    expect(screen.getByText(/最强档的 80%/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: {
        config: {
          dedupe: {
            visualLevel: 'strong',
            visual: false,
            overlap: 'none',
          },
        },
      },
    });
  });

  it('旧草稿 visual=true 映射为最强，直接保存也写 strongest', async () => {
    const user = userEvent.setup();
    const legacy: MixcutOrderOut = {
      ...ORDER,
      config: {
        ...ORDER.config,
        dedupe: { overlap: 'strong', visual: true },
      },
    };
    renderModal(legacy);

    expect(screen.getByRole('radio', { name: '最强' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { dedupe: { visualLevel: 'strongest', visual: false } } },
    });
  });

  it('最强档文案严格，低档显示按比例减弱', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);

    await user.click(screen.getByRole('radio', { name: '最强' }));
    const hint = screen.getByText(/放大 7–10%/);
    expect(hint.textContent).toContain('旋转 0.3–0.6°');
    expect(hint.textContent).toContain('调色');
    expect(hint.textContent).toContain('提速 2–3%');
    expect(hint.textContent).toContain('重试不换参数');

    await user.click(screen.getByRole('radio', { name: '最弱' }));
    expect(screen.getByText(/最强档的 20%/)).toBeInTheDocument();
    expect(screen.queryByText(/放大 7–10%/)).not.toBeInTheDocument();
  });
});

describe('草稿编辑 · 口播自动准备', () => {
  it('旧草稿未动口播时保存写 voiceover=off（随新 dedupe 显式落盘）', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    expect(h.updateMutate).toHaveBeenCalledTimes(1);
    const body = h.updateMutate.mock.calls[0][0].body as {
      config: { dedupe?: { voiceover?: string } };
    };
    expect(body.config.dedupe?.voiceover).toBe('off');
  });

  it('无手动准备按钮；选标准后自动触发 prepare 一次并可保存 standard', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);

    const group = screen.getByRole('radiogroup', { name: '口播去重档位' });
    expect(
      within(group).getByRole('radio', { name: '关闭' }),
    ).toHaveAttribute('aria-checked', 'true');
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();

    await user.click(within(group).getByRole('radio', { name: '标准' }));
    await waitFor(() => expect(h.prepareMutate).toHaveBeenCalledTimes(1));
    expect(h.prepareMutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
      config: { dedupe: { voiceover: 'standard' } },
    });
    expect(screen.queryByText(/尚未准备.*语音转写/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { dedupe: { voiceover: 'standard' } } },
    });
  });

  it('自动转写失败显示错误 Notice，重试在 failed>0 时带 retryFailed=true', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);
    let lastOptions: PrepareOptions | null = null;
    h.prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });

    await user.click(
      within(screen.getByRole('radiogroup', { name: '口播去重档位' })).getByRole(
        'radio',
        { name: '标准' },
      ),
    );
    await waitFor(() => expect(h.prepareMutate).toHaveBeenCalledTimes(1));

    act(() =>
      lastOptions!.onSuccess({
        ...VOICEOVER_READY,
        succeeded: 0,
        pending: 0,
        running: 0,
        failed: 2,
        ready: false,
        failedAssetIds: ['a1', 'a2'],
      }),
    );
    expect(screen.getByText('有 2 条素材语音转写失败')).toBeInTheDocument();
    expect(h.prepareMutate).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.prepareMutate).toHaveBeenCalledTimes(2);
    expect(
      (h.prepareMutate.mock.calls[1][0] as { retryFailed?: boolean }).retryFailed,
    ).toBe(true);
  });

  it('自动转写完成后重新触发 estimate', async () => {
    const user = userEvent.setup();
    renderModal(ORDER);
    const before = h.estimateMutate.mock.calls.length;
    h.prepareMutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onSuccess(VOICEOVER_READY);
    });

    await user.click(
      within(screen.getByRole('radiogroup', { name: '口播去重档位' })).getByRole(
        'radio',
        { name: '标准' },
      ),
    );

    await waitFor(() => expect(h.prepareMutate).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(h.estimateMutate.mock.calls.length).toBeGreaterThan(before),
    );
    expect(
      (h.estimateMutate.mock.calls.at(-1)?.[0] as { config?: { dedupe?: { voiceover?: string } } })
        .config?.dedupe?.voiceover,
    ).toBe('standard');
  });

  it('未就绪且 estimate 有缺口时禁用保存并显示进度', async () => {
    h.estimate.current = estimateOf({
      data: {
        maxCuts: 0,
        previewSeed: 'seed-1',
        segments: [],
        globalCutMaxDurationSec: 90,
        voiceover: VOICEOVER_NOT_READY,
        shortages: [
          {
            segmentKey: 's1',
            available: 0,
            missing: 1,
            reason: '语音转写未完成：待转写 1 条',
          },
        ],
      },
    });
    renderModal({
      ...ORDER,
      config: { ...ORDER.config, dedupe: { voiceover: 'standard' } },
    });

    await waitFor(() => expect(h.prepareMutate).toHaveBeenCalledTimes(1));
    expect(screen.getByText('正在自动转写语音…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled();
    expect(screen.getByText(/语音转写未完成/)).toBeInTheDocument();
  });
});

describe('草稿编辑 · 预估提示', () => {
  it('「预估仅供参考」无条件常驻：预估中与预估失败时都恰好一条', () => {
    h.estimate.current = estimateOf({ isPending: true, data: undefined });
    const view = renderModal();

    expect(screen.getAllByText('预估仅供参考，以提交时素材为准')).toHaveLength(1);

    h.estimate.current = estimateOf({
      isError: true,
      error: new Error('预估 503'),
      data: undefined,
    });
    view.rerender(
      <EditDraftModal open order={ORDER} categories={CATEGORIES} tags={[]} onClose={vi.fn()} />,
    );
    expect(screen.getAllByText('预估仅供参考，以提交时素材为准')).toHaveLength(1);
  });
});
describe('草稿编辑 · 片段时长映射', () => {
  it('已有片段时长原样回传；段编辑保留该字段', async () => {
    const user = userEvent.setup();
    renderModal({
      ...ORDER,
      config: {
        ...ORDER.config,
        segments: [
          { key: 's1', categoryId: 'cat_front', tagIds: [], clipDurationSec: 4.5 },
        ],
      },
    });

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { segments: [{ clipDurationSec: 4.5 }] } },
    });
  });

  it('段编辑器写回的片段时长进入保存 body', async () => {
    const user = userEvent.setup();
    renderModal();

    const onChange = h.segmentProps.current?.onChange as (
      rows: Array<Record<string, unknown>>,
    ) => void;
    onChange([
      {
        key: 's1',
        categoryId: 'cat_front',
        tagIds: [],
        clipDurationSec: 6,
      },
    ]);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { segments: [{ clipDurationSec: 6 }] } },
    });
  });

  it('没有片段时长时保存 body 不含该键', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    const body = h.updateMutate.mock.calls[0][0] as {
      body: { config: { segments: Array<Record<string, unknown>> } };
    };
    expect(body.body.config.segments[0]).not.toHaveProperty('clipDurationSec');
  });
});

describe('草稿编辑 · 倍速/音量/转场映射', () => {
  it('段编辑器写回的三个字段进入保存 body；默认不写', async () => {
    const user = userEvent.setup();
    renderModal();
    const onChange = h.segmentProps.current?.onChange as (
      rows: Array<Record<string, unknown>>,
    ) => void;
    onChange([
      {
        key: 's1',
        categoryId: 'cat_front',
        tagIds: [],
        speed: 2,
        volume: 0.5,
        transition: 'flash',
      },
    ]);

    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: {
        config: {
          segments: [{ speed: 2, volume: 0.5, transition: 'flash' }],
        },
      },
    });
  });
});

vi.mock('@/entities/library/ui/LibraryPicker', () => ({
  LibraryPicker: ({
    open,
    onConfirm,
  }: {
    open: boolean;
    onConfirm: (assets: Array<{ id: string; name: string }>) => void;
  }) =>
    open ? (
      <button type="button" onClick={() => onConfirm([{ id: 'audio_1', name: 'BGM.mp3' }])}>
        挑选音频
      </button>
    ) : null,
}));

describe('草稿编辑 · 字幕与配乐', () => {
  it('已有旧人工字幕原样回传且可移除（无上传入口）', async () => {
    const user = userEvent.setup();
    const subtitle = {
      format: 'srt' as const,
      content: '1\n00:00:00,000 --> 00:00:01,000\nhi',
      name: 'a.srt',
    };
    renderModal({
      ...ORDER,
      config: {
        ...ORDER.config,
        subtitle,
        music: { assetId: 'audio_1', name: 'BGM', volume: 0.3 },
      },
    });

    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(
      screen.getByText(`已有人工字幕：a.srt（SRT，${subtitle.content.length} 字符）`),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '移除字幕' }));
    fireEvent.change(screen.getByLabelText('配乐音量（%）'), {
      target: { value: '60' },
    });
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: {
        config: {
          subtitle: null,
          music: { assetId: 'audio_1', volume: 0.6 },
        },
      },
    });
  });

  it('未触碰旧人工字幕时保存仍原样回传', async () => {
    const user = userEvent.setup();
    const subtitle = {
      format: 'srt' as const,
      content: '1\n00:00:00,000 --> 00:00:01,000\nhi',
      name: 'old.srt',
    };
    renderModal({
      ...ORDER,
      config: { ...ORDER.config, subtitle },
    });

    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { subtitle } },
    });
  });

  it('已有自动字幕草稿显示开关开', () => {
    renderModal({
      ...ORDER,
      config: { ...ORDER.config, subtitle: { mode: 'auto' } },
    });

    expect(
      screen.getByRole('checkbox', { name: '自动字幕（语音识别）' }),
    ).toBeChecked();
    expect(document.querySelector('input[type="file"]')).toBeNull();
  });

  it('口播关 + 自动字幕时自动触发 prepare 并显示进度，无手动准备按钮', async () => {
    renderModal({
      ...ORDER,
      config: { ...ORDER.config, subtitle: { mode: 'auto' } },
    });

    await waitFor(() => expect(h.prepareMutate).toHaveBeenCalledTimes(1));
    expect(h.prepareMutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
    });
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();
    expect(screen.getByText('正在自动转写语音…')).toBeInTheDocument();
  });
});
