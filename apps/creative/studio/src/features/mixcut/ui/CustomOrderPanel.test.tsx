import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutCategoryOut,
  MixcutEstimateIn,
  MixcutEstimateOut,
  MixcutFrameworkOut,
  MixcutOrderIn,
  MixcutProductOut,
  MixcutTagOut,
  MixcutVoiceoverStatusOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { asFrameworkConfig, asOrderConfig } from '../model/defaults';
import { CustomOrderPanel } from './CustomOrderPanel';

/**
 * 两段估算：s1 够用、s2 差一条 —— 用来同时验候选数与缺口。
 * `vi.hoisted` 里建好，因为 mock 工厂在模块求值前就会被调用。
 */
const {
  productsMock,
  foldersMock,
  frameworksState,
  frameworksRefetch,
  productsRefetch,
  foldersRefetch,
  estimateMutate,
  createMutate,
  prepareMutate,
  saveFrameworkCreate,
  manageFrameworks,
  toastMock,
  estimateRef,
  estimateErrorRef,
  ESTIMATE,
} = vi.hoisted(
  () => ({
    productsMock: vi.fn(),
    foldersMock: vi.fn(),
    frameworksState: {
      current: {
        data: [] as unknown[],
        isLoading: false,
        isError: false,
        error: null as unknown,
        refetch: vi.fn(),
      },
    },
    frameworksRefetch: vi.fn(),
    productsRefetch: vi.fn(),
    foldersRefetch: vi.fn(),
    estimateMutate: vi.fn(),
    createMutate: vi.fn(),
    prepareMutate: vi.fn(),
    saveFrameworkCreate: vi.fn(),
    manageFrameworks: vi.fn(),
    toastMock: vi.fn(),
    // 估算结果可临时替换：有的用例要「有时长」的结果，有的要「说不准」的结果
    estimateRef: { current: null as MixcutEstimateOut | null },
    // 预估失败时用来验「不显示上一次的数字」
    estimateErrorRef: { current: false },
    ESTIMATE: {
      maxCuts: 1,
      previewSeed: 'seed-1',
      segments: [
        // key 与 `defaultOrderConfig` 生成的段 key（s_1 / s_2）对齐
        { segmentKey: 's_1', categoryId: 'cat_front', candidateCount: 3, maxCuts: 3, shortage: 0 },
        { segmentKey: 's_2', categoryId: 'cat_back', candidateCount: 1, maxCuts: 1, shortage: 1 },
      ],
      shortages: [{ segmentKey: 's_2', available: 1, missing: 1 }],
      // 生效的成片时长上限（工单没填就继承运维全局 90 秒）
      cutMaxDurationSec: 90,
      // 运维全局值：不随这一单的 override 变，输入框上界只认它
      globalCutMaxDurationSec: 90,
    },
  }),
);

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useMixcutFrameworks: () => frameworksState.current,
  useEstimateMixcutOrder: () => ({
    mutate: estimateMutate,
    isPending: false,
    isError: estimateErrorRef.current,
    data: estimateRef.current ?? ESTIMATE,
  }),
  useCreateMixcutOrder: () => ({ mutate: createMutate, isPending: false }),
  usePrepareMixcutVoiceover: () => ({ mutate: prepareMutate, isPending: false }),
  useSaveMixcutFramework: () => ({
    create: { mutate: saveFrameworkCreate, isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
  useMixcutReviewers: () => ({ data: [] }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 3, frameworkCount: 0 },
  { id: 'cat_back', name: '后段', sortOrder: 2, assetCount: 1, frameworkCount: 0 },
];
const TAGS: MixcutTagOut[] = [];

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

const PRODUCTS: MixcutProductOut[] = [
  { id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 4 },
  { id: 'prod_2', name: '秋装', sortOrder: 2, assetCount: 0 },
];

function productsOf(items: MixcutProductOut[]) {
  return {
    data: items,
    isLoading: false,
    isError: false,
    error: null,
    refetch: productsRefetch,
  };
}

function lastEstimateBody(): MixcutEstimateIn {
  const call = estimateMutate.mock.calls.at(-1);
  return call?.[0] as MixcutEstimateIn;
}

function lastCreateBody(): MixcutOrderIn {
  const call = createMutate.mock.calls.at(-1);
  return call?.[0] as MixcutOrderIn;
}

function renderPanel(preset?: Parameters<typeof CustomOrderPanel>[0]['preset']) {
  return render(
    <MemoryRouter>
      <CustomOrderPanel
        categories={CATEGORIES}
        tags={TAGS}
        preset={preset}
        onManageFrameworks={manageFrameworks}
      />
    </MemoryRouter>,
  );
}

describe('创建工单 · 选产品与段候选数', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf(PRODUCTS));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    frameworksState.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('只有一个产品时自动选中，并按产品请求估算', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    const body = lastEstimateBody();
    expect(body.productId).toBe('prod_1');
    expect(body.cutCount).toBe(1);
    expect(body.config?.segments.map((segment) => segment.categoryId)).toEqual([
      'cat_front',
      'cat_back',
    ]);
  });

  it('多个产品时不自动选中：先选产品才估算、才能提交', async () => {
    const user = userEvent.setup();
    renderPanel();

    // 产品是段池硬边界：多产品时替用户默认绑第一个会悄悄换掉候选池
    expect(estimateMutate).not.toHaveBeenCalled();
    expect(screen.getByLabelText('工单产品')).toHaveValue('');
    expect(screen.getByText('先选一个产品，再为每段圈范围。')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled();
    // 没选产品就没有「本产品的目录」：不能出现空的目录列
    expect(screen.queryByText('目录（可多选）')).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('工单产品'), 'prod_1');
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().productId).toBe('prod_1');

    // 「请选择产品」要能停留：改回空值后不能被 effect 又绑回首项
    const callsBefore = estimateMutate.mock.calls.length;
    await user.selectOptions(screen.getByLabelText('工单产品'), '');
    expect(screen.getByLabelText('工单产品')).toHaveValue('');
    expect(estimateMutate).toHaveBeenCalledTimes(callsBefore);
    expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled();
  });

  it('每段显示候选数，缺口单独提示', async () => {
    renderPanel();

    await waitFor(() => expect(screen.getByText('3 条可选')).toBeInTheDocument());
    expect(screen.getByText('1 条可选')).toBeInTheDocument();
    expect(screen.getByText('s_2 段差 1 条（候选 1）')).toBeInTheDocument();
  });

  it('口播字段默认关；选标准后 body=standard、选关闭后 body=off，全程没有手动准备按钮', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('off');
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('radio', { name: '标准' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('standard'),
    );
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('radio', { name: '关闭' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('off'),
    );
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();
    expect(prepareMutate).not.toHaveBeenCalled();
  });

  it('口播未就绪时自动触发一次 prepare，同一池签名不重复；池变化再触发且无手动准备面板', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(prepareMutate).not.toHaveBeenCalled();

    await user.click(screen.getByRole('radio', { name: '标准' }));
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    expect(prepareMutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
      config: { dedupe: { voiceover: 'standard' } },
    });
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/尚未准备.*语音转写/)).not.toBeInTheDocument();

    // 非池签名变化（视觉档位）不重复自动触发。
    await user.click(screen.getByRole('radio', { name: '强' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.visualLevel).toBe('strong'),
    );
    expect(prepareMutate).toHaveBeenCalledTimes(1);

    // 段范围变化 → 池签名变化 → 自动再触发一次。
    fireEvent.change(screen.getByLabelText('第 1 段类别'), {
      target: { value: 'cat_back' },
    });
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(2));
    expect(
      (prepareMutate.mock.calls[1][0] as MixcutEstimateIn).config?.segments[0]
        .categoryId,
    ).toBe('cat_back');
  });

  it('口播与字幕都关时不自动 prepare、不显示进度', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(prepareMutate).not.toHaveBeenCalled();
    expect(screen.queryByText(/正在自动转写语音/)).not.toBeInTheDocument();
    expect(screen.queryByText('语音转写失败')).not.toBeInTheDocument();
  });

  it('无产品时切到标准也不会自动 prepare', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(screen.getByRole('radio', { name: '标准' }));
    expect(prepareMutate).not.toHaveBeenCalled();
    expect(screen.queryByText(/正在自动转写语音/)).not.toBeInTheDocument();
  });

  it('自动转写完成后重新触发 estimate，参数是当前 config/cutCount', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    prepareMutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onSuccess(VOICEOVER_READY);
    });
    const before = estimateMutate.mock.calls.length;

    await user.click(screen.getByRole('radio', { name: '标准' }));

    await waitFor(() =>
      expect(estimateMutate.mock.calls.length).toBeGreaterThan(before),
    );
    expect(prepareMutate).toHaveBeenCalledTimes(1);
    expect(prepareMutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
      config: { dedupe: { voiceover: 'standard' } },
    });
    expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('standard');
    expect(lastEstimateBody().cutCount).toBe(1);
    expect(screen.queryByText(/正在自动转写语音/)).not.toBeInTheDocument();
  });

  it('默认请求体带 visualLevel=none 且旧字段清零；选档位后 estimate/create 都带上', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().config?.dedupe).toMatchObject({
      visualLevel: 'none',
      visual: false,
      overlap: 'none',
    });

    await user.click(screen.getByRole('radio', { name: '强' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.visualLevel).toBe('strong'),
    );

    await user.click(screen.getByRole('radio', { name: '最强' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.visualLevel).toBe('strongest'),
    );

    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(lastCreateBody().config?.dedupe).toMatchObject({
      visualLevel: 'strongest',
      visual: false,
      overlap: 'none',
    });
  });

  it('旧工单配置没有 dedupe：显示「无」，保存请求带显式 none', async () => {
    const user = userEvent.setup();
    renderPanel({
      title: '旧工单',
      productId: 'prod_1',
      config: {
        schemaVersion: 2,
        segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
      },
      cutCount: 1,
      reviewerId: '',
    });

    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.queryByRole('checkbox', { name: /画面扰动/ })).not.toBeInTheDocument();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(lastCreateBody().config?.dedupe).toMatchObject({
      visualLevel: 'none',
      visual: false,
      overlap: 'none',
    });
  });

  it('视觉扰动默认无；选档位后 estimate 与 create 都同步', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().config?.dedupe?.visualLevel).toBe('none');

    await user.click(screen.getByRole('radio', { name: '最弱' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.visualLevel).toBe('weakest'),
    );
    expect(screen.getByText(/最强档的 20%/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(lastCreateBody().config?.dedupe?.visualLevel).toBe('weakest');

    await user.click(screen.getByRole('radio', { name: '强' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.visualLevel).toBe('strong'),
    );
    expect(screen.getByText(/最强档的 80%/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(lastCreateBody().config?.dedupe?.visualLevel).toBe('strong');
  });

  it('同款再下单的旧 visual=true 映射为最强，保存写显式档位', async () => {
    renderPanel({
      title: '旧工单',
      productId: 'prod_1',
      config: {
        schemaVersion: 2,
        segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
        limits: { assetMaxUsesPerOrder: 1 },
        dedupe: { overlap: 'strong', visual: true },
      },
      cutCount: 1,
      reviewerId: '',
    });

    expect(screen.getByRole('radio', { name: '最强' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe).toMatchObject({
        visualLevel: 'strongest',
        visual: false,
        overlap: 'none',
      }),
    );
  });

  it('组合唯一提示常驻；cap=0 显示不限，改 2 后显示 2 次，提示区高度不变', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const comboLine = () =>
      screen.getByText(/同一工单内两条成片的素材集合不能相同/);
    expect(comboLine().className).toContain('min-h-10');
    expect(screen.getByText(/同一素材使用次数：不限/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('同一素材全单最多使用次数'), {
      target: { value: '2' },
    });
    await waitFor(() =>
      expect(screen.getByText(/同一素材全单最多用 2 次/)).toBeInTheDocument(),
    );
    expect(comboLine().className).toContain('min-h-10');

    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(lastCreateBody().config?.limits?.assetMaxUsesPerOrder).toBe(2);
  });

  it('建单 409 组合重复时 toast 带可读 reason', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('button', { name: '开始生成' }));
    const options = createMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(
      new ApiError('可出条数不足', 40995, {
        reason: '被去重限制（工单内已有相同素材组合），凑不出满足条件的组合',
        maxCuts: 0,
      }),
    );

    expect(toastMock).toHaveBeenCalledWith(
      expect.stringContaining('工单内已有相同素材组合'),
    );
  });

  it('没有产品时不估算，提交按钮不可用', () => {
    productsMock.mockReturnValue(productsOf([]));
    renderPanel();

    expect(screen.getByText('还没有产品')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled();
    expect(estimateMutate).not.toHaveBeenCalled();
  });

  it('复用换产品：清空目录与手选例外、保留类别/标签，并不再带来源工单', async () => {
    const user = userEvent.setup();
    renderPanel({
      title: '旧工单',
      productId: 'prod_1',
      config: {
        schemaVersion: 2,
        segments: [
          {
            key: 's1',
            categoryId: 'cat_front',
            tagIds: ['tag_a'],
            folderIds: ['f_root'],
            includeAssetIds: ['lib_out'],
            excludeAssetIds: ['lib_in'],
          },
          { key: 's2', categoryId: 'cat_back', tagIds: [], folderIds: [] },
        ],
      },
      cutCount: 1,
      reviewerId: '',
      reuseOrderId: 'order_1',
    });

    await waitFor(() => expect(lastEstimateBody().productId).toBe('prod_1'));
    expect(lastEstimateBody().config?.segments[0].folderIds).toEqual(['f_root']);
    expect(lastEstimateBody().config?.segments[0].includeAssetIds).toEqual(['lib_out']);
    expect(foldersMock).toHaveBeenLastCalledWith('prod_1', { enabled: true });

    await user.selectOptions(screen.getByLabelText('工单产品'), 'prod_2');
    await waitFor(() => expect(lastEstimateBody().productId).toBe('prod_2'));
    const segment = lastEstimateBody().config?.segments[0];
    expect(segment?.folderIds).toEqual([]);
    expect(segment?.includeAssetIds).toEqual([]);
    expect(segment?.excludeAssetIds).toEqual([]);
    expect(segment?.categoryId).toBe('cat_front');
    expect(segment?.tagIds).toEqual(['tag_a']);

    // 换了产品就是新范围：不能再拿旧工单当复用来源（归档产品只认同一产品的来源）
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(lastCreateBody().productId).toBe('prod_2');
    expect(lastCreateBody().reuseOrderId).toBeUndefined();
  });

  it('同款再下单：预填目录与手选例外，产品未改时把来源工单发给后端', async () => {
    const user = userEvent.setup();
    renderPanel({
      title: '旧工单',
      productId: 'prod_1',
      config: {
        schemaVersion: 2,
        segments: [
          {
            key: 's1',
            categoryId: 'cat_front',
            tagIds: ['tag_a'],
            folderIds: ['f_root'],
            includeAssetIds: ['lib_out'],
            excludeAssetIds: ['lib_in'],
          },
        ],
      },
      cutCount: 1,
      reviewerId: '',
      reuseOrderId: 'order_1',
    });

    expect(screen.getByLabelText('工单产品')).toHaveValue('prod_1');
    await waitFor(() => expect(lastEstimateBody().productId).toBe('prod_1'));
    const segment = lastEstimateBody().config?.segments[0];
    expect(segment?.folderIds).toEqual(['f_root']);
    expect(segment?.includeAssetIds).toEqual(['lib_out']);
    expect(segment?.excludeAssetIds).toEqual(['lib_in']);

    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(lastCreateBody().productId).toBe('prod_1');
    expect(lastCreateBody().reuseOrderId).toBe('order_1');
  });

  it('成片时长区间跟在预估后面；每段也各自显示自己的区间', async () => {
    // 只有一个产品才会自动选中并发起估算
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    estimateRef.current = {
      ...ESTIMATE,
      minDurationSec: 8,
      maxDurationSec: 20,
      // 两段给不同的区间，顺便验「每段显示自己的那份」
      segments: ESTIMATE.segments.map((segment, index) => ({
        ...segment,
        minDurationSec: index === 0 ? 4 : 2,
        maxDurationSec: index === 0 ? 10 : 6,
      })),
    };
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    const summary = screen.getByText(/预计最多可出 1 条/);
    expect(summary.textContent).toContain('成片约 8s');
    expect(summary.textContent).toContain('20s');
    expect(screen.getByText(/^约 4s/)).toBeInTheDocument();
    expect(screen.getByText(/^约 2s/)).toBeInTheDocument();
  });

  it('时长说不准时不显示成片时长，也不留悬空的半句', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    estimateRef.current = {
      ...ESTIMATE,
      minDurationSec: null,
      maxDurationSec: null,
    };
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    const summary = screen.getByText(/预计最多可出 1 条/);
    expect(summary.textContent).toContain('预计最多可出 1 条。');
    expect(summary.textContent).not.toContain('成片');
  });

  it('成片时长上限写进工单配置，并跟着发给后端', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('单条成片时长上限（秒）'), {
      target: { value: '30' },
    });
    await waitFor(() =>
      expect(lastEstimateBody().config?.limits?.cutMaxDurationSec).toBe(30),
    );
  });

  it('不填就继承运维全局：配置里不带这个字段，界面说明当前全局上限', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().config?.limits?.cutMaxDurationSec).toBeUndefined();
    expect(screen.getByText(/留空继承全局 90 秒/)).toBeInTheDocument();
  });

  it('预估失败时不显示上一次的候选数与时长', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCTS[0]]));
    estimateErrorRef.current = true;
    renderPanel();

    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(screen.getByText('预估失败，请调整范围')).toBeInTheDocument();
    expect(screen.queryByText('3 条可选')).not.toBeInTheDocument();
    // 上一次的缺口行也不能留着 —— 那是上一次的结果
    expect(screen.queryByText('s_2 段差 1 条（候选 1）')).not.toBeInTheDocument();
    // 预估没过就不能提交：拿上一次的 maxCuts 放行是错的
    expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled();
  });

  it('归档产品只在复用预填里出现，新建下拉不列其他归档产品', () => {
    productsMock.mockReturnValue(
      productsOf([
        PRODUCTS[0],
        { id: 'prod_old', name: '旧春装', sortOrder: 2, assetCount: 1, archived: true },
        { id: 'prod_dead', name: '已废弃', sortOrder: 3, assetCount: 0, archived: true },
      ]),
    );
    renderPanel({
      title: '旧工单',
      productId: 'prod_old',
      config: { schemaVersion: 2, segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }] },
      cutCount: 1,
      reviewerId: '',
      reuseOrderId: 'order_1',
    });

    const select = screen.getByLabelText('工单产品');
    expect(select).toHaveValue('prod_old');
    // 归档产品要能被预填：列表必须带归档一起取，再在选项里过滤
    expect(productsMock).toHaveBeenCalledWith({ includeArchived: true });
    const labels = screen.getAllByRole('option').map((option) => option.textContent);
    expect(labels).toContain('旧春装（已归档）');
    expect(labels).not.toContain('已废弃（已归档）');
  });
});

describe('创建工单 · 数值输入夹紧', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    saveFrameworkCreate.mockReset();
    toastMock.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('条数夹到 [1,50] 并取整；空/非法回到 1', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('出几条成片');
    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    fireEvent.change(input, { target: { value: '1.5' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '0' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '7.9' } });
    expect(input).toHaveValue(7);
    await waitFor(() => expect(lastEstimateBody().cutCount).toBe(7));
  });

  it('同一素材最多用夹到 [0,50] 并取整；0 表示不限', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('同一素材全单最多使用次数');
    expect(input).toHaveValue(0);
    expect(screen.getByText(/0 = 不限/)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);
    await waitFor(() =>
      expect(lastEstimateBody().config?.limits?.assetMaxUsesPerOrder).toBe(50),
    );

    fireEvent.change(input, { target: { value: '1.9' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue(0);

    fireEvent.change(input, { target: { value: '-3' } });
    expect(input).toHaveValue(0);
  });

  it('成片上限跟随预估返回的全局值：120 夹到 90，小数取整，并显示中性上限说明', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '120' } });
    expect(input).toHaveValue(90);
    await waitFor(() =>
      expect(lastEstimateBody().config?.limits?.cutMaxDurationSec).toBe(90),
    );

    fireEvent.change(input, { target: { value: '30.9' } });
    expect(input).toHaveValue(30);

    expect(screen.getByText(/当前全局上限 90 秒/)).toBeInTheDocument();
  });

  it('拿不到全局上限时不夹成 3600、不抛错，并给出中性提示', async () => {
    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: null,
      globalCutMaxDurationSec: null,
    };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '500' } });
    expect(input).toHaveValue(500);
    expect(screen.getByText(/暂时拿不到全局上限/)).toBeInTheDocument();
  });

  it('保存为框架失败时用统一错误翻译，带上具体秒数', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('button', { name: '保存为框架' }));
    await user.type(screen.getByPlaceholderText('框架名称'), '上限配方');
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(saveFrameworkCreate).toHaveBeenCalledTimes(1);
    const options = saveFrameworkCreate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(
      new ApiError('成片时长上限不能超过运维全局上限', 40006, {
        reason: '这一单要 120 秒，运维全局上限是 90 秒',
        cutMaxDurationSec: 120,
        globalCutMaxDurationSec: 90,
      }),
    );

    expect(toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });
});

describe('创建工单 · 全局上限反馈回路', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    saveFrameworkCreate.mockReset();
    toastMock.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  function rerenderPanel(view: ReturnType<typeof renderPanel>) {
    view.rerender(
      <MemoryRouter>
        <CustomOrderPanel categories={CATEGORIES} tags={TAGS} />
      </MemoryRouter>,
    );
  }

  it('全局 120：先填 60、响应生效值 60，再填 80 不会被夹成 60', async () => {
    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: 120,
      globalCutMaxDurationSec: 120,
    };
    const view = renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '60' } });
    expect(input).toHaveValue(60);
    await waitFor(() =>
      expect(lastEstimateBody().config?.limits?.cutMaxDurationSec).toBe(60),
    );

    // 后端回包：这一单生效 60，运维全局仍是 120
    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: 60,
      globalCutMaxDurationSec: 120,
    };
    rerenderPanel(view);

    fireEvent.change(input, { target: { value: '80' } });
    expect(input).toHaveValue(80);
    await waitFor(() =>
      expect(lastEstimateBody().config?.limits?.cutMaxDurationSec).toBe(80),
    );
  });

  it('全局值变化（120→90→60）不自动改写已填的 80，也不产生额外预估', async () => {
    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: 120,
      globalCutMaxDurationSec: 120,
    };
    const view = renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '80' } });
    await waitFor(() =>
      expect(lastEstimateBody().config?.limits?.cutMaxDurationSec).toBe(80),
    );
    const calls = estimateMutate.mock.calls.length;

    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: 80,
      globalCutMaxDurationSec: 90,
    };
    rerenderPanel(view);
    expect(input).toHaveValue(80);
    expect(estimateMutate.mock.calls.length).toBe(calls);
    expect(screen.getByText(/当前全局上限 90 秒/)).toBeInTheDocument();

    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: 60,
      globalCutMaxDurationSec: 60,
    };
    rerenderPanel(view);
    expect(input).toHaveValue(80);
    expect(estimateMutate.mock.calls.length).toBe(calls);
  });

  it('全局字段缺失时不回退到生效值：只夹下界', async () => {
    // 旧后端/滚动部署：只有生效值 60，没有全局字段
    estimateRef.current = {
      ...ESTIMATE,
      cutMaxDurationSec: 60,
      globalCutMaxDurationSec: null,
    };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '500' } });
    expect(input).toHaveValue(500);
    expect(screen.getByText(/暂时拿不到全局上限/)).toBeInTheDocument();
  });

  it('「预估仅供参考」无条件常驻：预估失败重渲染后仍在且只有一条', async () => {
    const view = renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(screen.getAllByText('预估仅供参考，以提交时素材为准')).toHaveLength(1);

    estimateErrorRef.current = true;
    rerenderPanel(view);
    expect(screen.getAllByText('预估仅供参考，以提交时素材为准')).toHaveLength(1);
  });
});

describe('创建工单 · 查询失败与被当成空数据区分', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: foldersRefetch,
    });
    frameworksState.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    productsRefetch.mockReset();
    foldersRefetch.mockReset();
    frameworksRefetch.mockReset();
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    saveFrameworkCreate.mockReset();
    toastMock.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('产品加载失败：显示错误与重试，不出现「还没有产品」', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error('产品 503'),
      refetch: productsRefetch,
    });
    renderPanel();

    expect(screen.getByText('产品加载失败')).toBeInTheDocument();
    expect(screen.getByText(/产品 503/)).toBeInTheDocument();
    expect(screen.queryByText('还没有产品')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(productsRefetch).toHaveBeenCalledTimes(1);
  });

  it('产品加载中不显示「还没有产品」的空态', () => {
    productsMock.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: productsRefetch,
    });
    renderPanel();

    expect(screen.queryByText('还没有产品')).not.toBeInTheDocument();
    expect(screen.getByText('正在读取产品…')).toBeInTheDocument();
  });

  it('产品失败但有缓存时只加错误条，不清空已有选项', () => {
    productsMock.mockReturnValue({
      data: [PRODUCTS[0]],
      isLoading: false,
      isError: true,
      error: new Error('产品 503'),
      refetch: productsRefetch,
    });
    renderPanel();

    expect(screen.getByText('产品加载失败')).toBeInTheDocument();
    expect(screen.getByRole('option', { name: '春装' })).toBeInTheDocument();
  });

  it('目录有缓存 + 失败：错误条在、缓存目录仍在、重试可用', async () => {
    const user = userEvent.setup();
    foldersMock.mockReturnValue({
      data: [
        {
          id: 'f_root',
          productId: 'prod_1',
          parentId: '',
          name: '缓存目录',
          sortOrder: 1,
          assetCount: 2,
        },
      ],
      isLoading: false,
      isError: true,
      error: new Error('目录 503'),
      refetch: foldersRefetch,
    });
    renderPanel();

    await waitFor(() =>
      expect(foldersMock).toHaveBeenCalledWith('prod_1', { enabled: true }),
    );
    expect(screen.getByText('目录加载失败')).toBeInTheDocument();
    expect(screen.getAllByText('缓存目录').length).toBeGreaterThan(0);
    expect(screen.queryByText('这个产品还没有目录')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(foldersRefetch).toHaveBeenCalledTimes(1);
  });

  it('目录加载中显示提示，不出现空目录文案', async () => {
    foldersMock.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: foldersRefetch,
    });
    renderPanel();

    await waitFor(() =>
      expect(foldersMock).toHaveBeenCalledWith('prod_1', { enabled: true }),
    );
    expect(screen.getByText('目录加载中…')).toBeInTheDocument();
    expect(screen.queryByText('这个产品还没有目录')).not.toBeInTheDocument();
  });

  it('产品成功且为空时仍显示「还没有产品」', () => {
    productsMock.mockReturnValue(productsOf([]));
    renderPanel();

    expect(screen.getByText('还没有产品')).toBeInTheDocument();
    expect(screen.queryByText('产品加载失败')).not.toBeInTheDocument();
  });

  it('目录加载失败：显示错误与重试，不把失败伪造成空目录', async () => {
    const user = userEvent.setup();
    foldersMock.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error('目录 503'),
      refetch: foldersRefetch,
    });
    renderPanel();

    await waitFor(() =>
      expect(foldersMock).toHaveBeenCalledWith('prod_1', { enabled: true }),
    );
    expect(screen.getByText('目录加载失败')).toBeInTheDocument();
    expect(screen.getByText(/目录 503/)).toBeInTheDocument();
    expect(screen.queryByText('这个产品还没有目录')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(foldersRefetch).toHaveBeenCalledTimes(1);
  });

  it('目录成功且为空时仍显示原有的空目录提示', async () => {
    renderPanel();
    await waitFor(() =>
      expect(foldersMock).toHaveBeenCalledWith('prod_1', { enabled: true }),
    );
    // 每段目录下拉各有一份空提示（默认两段）
    expect(screen.getAllByText('这个产品还没有目录').length).toBeGreaterThan(0);
  });

  it('框架加载失败：弹窗显示错误与重试，不出现「还没有框架」', async () => {
    const user = userEvent.setup();
    frameworksState.current = {
      data: [],
      isLoading: false,
      isError: true,
      error: new Error('框架 503'),
      refetch: frameworksRefetch,
    };
    renderPanel();

    expect(screen.getByText('框架加载失败')).toBeInTheDocument();
    expect(screen.getByText(/框架 503/)).toBeInTheDocument();
    expect(screen.queryByText(/还没有框架/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(frameworksRefetch).toHaveBeenCalledTimes(1);
  });

  it('框架有缓存 + 失败：错误条在、缓存框架仍在、重试可用', async () => {
    const user = userEvent.setup();
    const cached: MixcutFrameworkOut = {
      id: 'fw_cached',
      name: '缓存框架',
      ownerId: 'u1',
      config: {
        schemaVersion: 2,
        segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
        limits: { assetMaxUsesPerOrder: 1 },
      },
      createdAt: '2026-12-01T00:00:00Z',
      updatedAt: '2026-12-01T00:00:00Z',
      lastUsedAt: null,
    };
    frameworksState.current = {
      data: [cached],
      isLoading: false,
      isError: true,
      error: new Error('框架 503'),
      refetch: frameworksRefetch,
    };
    renderPanel();

    expect(screen.getByText('框架加载失败')).toBeInTheDocument();
    expect(screen.getByText('缓存框架')).toBeInTheDocument();
    expect(screen.queryByText(/还没有框架/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(frameworksRefetch).toHaveBeenCalledTimes(1);
  });

  it('框架加载中不显示空态', async () => {
    frameworksState.current = {
      data: [],
      isLoading: true,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    renderPanel();

    expect(screen.getByText('框架加载中…')).toBeInTheDocument();
    expect(screen.queryByText(/还没有框架/)).not.toBeInTheDocument();
  });

  it('框架成功且为空时仍显示「还没有框架」', async () => {
    renderPanel();

    expect(screen.getByText(/还没有框架/)).toBeInTheDocument();
    expect(screen.queryByText('框架加载失败')).not.toBeInTheDocument();
  });
});

describe('创建工单 · 窄屏结构与预估区顺序', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  function isAfter(node: HTMLElement, anchor: HTMLElement) {
    return Boolean(anchor.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING);
  }

  it('窄屏预留提示高度、同一素材标签不换行', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const hint = screen.getByText(/留空继承全局 90 秒/);
    expect(hint.className).toContain('min-h-14');
    expect(hint.className).toContain('min-[800px]:min-h-0');

    const label = screen.getByText('同一素材最多用');
    expect(label.className).toContain('whitespace-nowrap');
    expect(label.className).toContain('w-[5.5rem]');
  });

  it('缺口行在按钮行之后', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const generate = screen.getByRole('button', { name: '开始生成' });
    const shortage = screen.getByText('s_2 段差 1 条（候选 1）');
    expect(isAfter(shortage, generate)).toBe(true);
  });

  it('预估失败行在按钮行之后且仍可见', async () => {
    estimateErrorRef.current = true;
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const generate = screen.getByRole('button', { name: '开始生成' });
    const errorLine = screen.getByText('操作失败，请稍后重试');
    expect(errorLine).toBeVisible();
    expect(isAfter(errorLine, generate)).toBe(true);
  });
});

describe('创建工单 · 单页框架预设', () => {
  const FRAMEWORK: MixcutFrameworkOut = {
    id: 'fw_1',
    name: '两段配方',
    ownerId: 'u1',
    config: {
      schemaVersion: 2,
      segments: [
        { key: 's_1', categoryId: 'cat_front', tagIds: [] },
        { key: 's_2', categoryId: 'cat_back', tagIds: [] },
      ],
      limits: { assetMaxUsesPerOrder: 2 },
      dedupe: { overlap: 'strong' },
    },
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
    lastUsedAt: null,
  };
  const FRAMEWORK_ALT: MixcutFrameworkOut = {
    ...FRAMEWORK,
    id: 'fw_2',
    name: '单段配方',
    config: {
      schemaVersion: 2,
      segments: [{ key: 's_1', categoryId: 'cat_front', tagIds: [] }],
      limits: { assetMaxUsesPerOrder: 1 },
      dedupe: { overlap: 'none' },
    },
  };

  function frameworksOf(
    items: MixcutFrameworkOut[],
    overrides: Record<string, unknown> = {},
  ) {
    return {
      data: items,
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
      ...overrides,
    };
  }

  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    manageFrameworks.mockReset();
    frameworksRefetch.mockReset();
    saveFrameworkCreate.mockReset();
    frameworksState.current = frameworksOf([FRAMEWORK, FRAMEWORK_ALT]);
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('框架卡片始终可见，没有旧「选择框架」按钮/入口模式 Tab', () => {
    renderPanel();

    const slot = screen.getByTestId('framework-entry-slot');
    expect(slot.className).toContain('h-64');
    expect(slot.className).toContain('sm:h-72');
    expect(within(slot).getByRole('group', { name: '框架卡片' })).toBeVisible();
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：自定义配置');
    expect(screen.queryByRole('button', { name: '选择框架' })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: '用框架' })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: '自定义' })).not.toBeInTheDocument();
    expect(screen.getByText('2 段')).toBeVisible();
    expect(screen.getByText(/同一素材一批最多用 2 次/)).toBeVisible();
  });

  it('框架卡片 cap=0 显示不限次数', () => {
    frameworksState.current = frameworksOf([
      {
        ...FRAMEWORK,
        id: 'fw_zero',
        name: '不限配方',
        config: { ...FRAMEWORK.config, limits: { assetMaxUsesPerOrder: 0 } },
      },
    ]);
    renderPanel();

    expect(screen.getByText(/同一素材一批不限次数/)).toBeVisible();
  });

  it('点卡片应用框架：config 与 asOrderConfig 一致、选中态、无确认', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    const card = screen.getByRole('button', { name: /两段配方/ });
    await user.click(card);

    expect(card).toHaveAttribute('aria-pressed', 'true');
    await waitFor(() =>
      expect(lastEstimateBody().config).toEqual(asOrderConfig(FRAMEWORK.config)),
    );
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：两段配方');
    expect(screen.queryByText('已修改')).not.toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
  });

  it('编辑段显示已修改；清除框架保留当前 config 并转回自定义', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('button', { name: /两段配方/ }));
    fireEvent.change(screen.getByLabelText('第 1 段片段时长（秒）'), {
      target: { value: '2' },
    });
    await waitFor(() => expect(screen.getByText('已修改')).toBeVisible());
    const edited = lastEstimateBody().config;
    expect(edited?.segments[0].clipDurationSec).toBe(2);

    await user.click(screen.getByRole('button', { name: '清除框架' }));
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：自定义配置');
    expect(screen.queryByText('已修改')).not.toBeInTheDocument();
    expect(lastEstimateBody().config?.segments[0].clipDurationSec).toBe(2);
  });

  it('已修改时应用不同框架弹确认；取消不变，确认覆盖', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('button', { name: /两段配方/ }));
    fireEvent.change(screen.getByLabelText('第 1 段片段时长（秒）'), {
      target: { value: '2' },
    });
    await waitFor(() => expect(screen.getByText('已修改')).toBeVisible());

    await user.click(screen.getByRole('button', { name: /单段配方/ }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('应用框架会覆盖当前配置？')).toBeVisible();
    await user.click(within(dialog).getByRole('button', { name: '取消' }));
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：两段配方');
    expect(screen.getByLabelText('第 1 段片段时长（秒）')).toHaveValue(2);

    await user.click(screen.getByRole('button', { name: /单段配方/ }));
    await user.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '应用' }),
    );
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：单段配方');
    await waitFor(() =>
      expect(lastEstimateBody().config).toEqual(asOrderConfig(FRAMEWORK_ALT.config)),
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('换产品不清当前框架，仍显示已修改', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf(PRODUCTS));
    renderPanel();
    await user.selectOptions(screen.getByLabelText('工单产品'), 'prod_1');
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await user.click(screen.getByRole('button', { name: /两段配方/ }));
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：两段配方');
    await user.selectOptions(screen.getByLabelText('工单产品'), 'prod_2');
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：两段配方');
  });

  it('保存为框架仍新建，不自动切换当前来源', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await user.click(screen.getByRole('button', { name: /两段配方/ }));

    await user.click(screen.getByRole('button', { name: '保存为框架' }));
    await user.type(screen.getByPlaceholderText('框架名称'), '另存配方');
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(saveFrameworkCreate).toHaveBeenCalledTimes(1);
    expect(saveFrameworkCreate.mock.calls[0][0]).toEqual({
      name: '另存配方',
      config: asFrameworkConfig(asOrderConfig(FRAMEWORK.config)),
    });
    expect(screen.getByTestId('framework-current')).toHaveTextContent('当前框架：两段配方');
  });

  it('空列表：显示空态与「打开框架管理」，没有选择框架按钮', async () => {
    const user = userEvent.setup();
    frameworksState.current = frameworksOf([]);
    renderPanel();

    expect(screen.getByText(/还没有框架/)).toBeVisible();
    expect(screen.queryByRole('button', { name: '选择框架' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '打开框架管理' }));
    expect(manageFrameworks).toHaveBeenCalledTimes(1);
  });

  it('加载/失败三态：内联区文案与重试正确，不出现空态误导', async () => {
    const user = userEvent.setup();
    frameworksState.current = frameworksOf([], { isLoading: true, data: undefined });
    const view = renderPanel();

    expect(screen.getByText('框架加载中…')).toBeVisible();
    expect(screen.queryByText(/还没有框架/)).not.toBeInTheDocument();

    frameworksState.current = frameworksOf([], {
      data: undefined,
      isError: true,
      error: new Error('框架 503'),
    });
    view.rerender(
      <MemoryRouter>
        <CustomOrderPanel
          categories={CATEGORIES}
          tags={TAGS}
          onManageFrameworks={manageFrameworks}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText('框架加载失败')).toBeVisible();
    expect(screen.getByText(/框架 503/)).toBeVisible();
    expect(screen.queryByText(/还没有框架/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(frameworksRefetch).toHaveBeenCalledTimes(1);
  });
});

describe('创建工单 · 预估条数不足的原因', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('出几条 > maxCuts：按钮禁用时显示带两个数字的原因并给 title', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('出几条成片'), { target: { value: '2' } });
    await waitFor(() => expect(lastEstimateBody().cutCount).toBe(2));

    const reason = '当前范围最多可出 1 条，少于要出的 2 条';
    expect(screen.getByText(reason)).toBeVisible();

    const draft = screen.getByRole('button', { name: '存草稿' });
    const submit = screen.getByRole('button', { name: '开始生成' });
    expect(draft).toBeDisabled();
    expect(submit).toBeDisabled();
    expect(draft).toHaveAttribute('title', reason);
    expect(submit).toHaveAttribute('title', reason);
  });

  it('条数在可出范围内时不显示原因', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    expect(screen.queryByText(/少于要出的/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '开始生成' })).not.toHaveAttribute('title');
  });

  it('shortage.reason 存在时展示具体原因，不只说最多可出几条', async () => {
    estimateRef.current = {
      ...ESTIMATE,
      maxCuts: 1,
      shortages: [
        {
          segmentKey: '',
          available: 0,
          missing: 1,
          reason: '被去重限制（工单内已有相同素材组合），凑不出满足条件的组合',
        },
      ],
    };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('出几条成片'), { target: { value: '2' } });
    await waitFor(() =>
      expect(screen.getByText(/被去重限制（工单内已有相同素材组合），凑不出满足条件的组合/)).toBeVisible(),
    );
    const reason = screen.getByText(/被去重限制（工单内已有相同素材组合），凑不出满足条件的组合/);
    expect(reason.textContent).toContain('当前范围最多可出 1 条');
    expect(reason.textContent).toContain('少于要出的 2 条');
    expect(screen.getByRole('button', { name: '开始生成' })).toHaveAttribute(
      'title',
      expect.stringContaining('工单内已有相同素材组合'),
    );
  });

  it('死占位已移除：成片命名输入与「后续支持」提示不再渲染', () => {
    renderPanel();

    expect(screen.queryByLabelText('成片命名（后续支持）')).not.toBeInTheDocument();
    expect(screen.queryByText(/后续支持按「名称\+序号」命名/)).not.toBeInTheDocument();
  });

  it('素材与口播的「后续支持」占位都已移除，换成真实档位控件', () => {
    renderPanel();

    expect(
      screen.queryByText('限制与已出片段的重复率（后续支持）'),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('同一句台词只说一次（后续支持）')).not.toBeInTheDocument();
    expect(
      screen.getByRole('radiogroup', { name: '视觉扰动档位' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('radiogroup', { name: '口播去重档位' }),
    ).toBeInTheDocument();
  });

  it('死占位已移除：成片命名输入与「后续支持」提示不再渲染', () => {
    renderPanel();

    expect(screen.queryByLabelText('成片命名（后续支持）')).not.toBeInTheDocument();
    expect(screen.queryByText(/后续支持按「名称\+序号」命名/)).not.toBeInTheDocument();
  });
});

describe('创建工单 · 开始生成自动准备', () => {
  const FRESH_ESTIMATE: MixcutEstimateOut = {
    ...ESTIMATE,
    maxCuts: 1,
    previewSeed: 'fresh-seed',
    voiceover: VOICEOVER_READY,
  };

  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    frameworksState.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    toastMock.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  async function chooseStandard(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole('radio', { name: '标准' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('standard'),
    );
  }

  it('未就绪时自动 prepare；开始生成等待 ready 后重新 estimate 并自动提交一次', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    expect(screen.getByText('正在自动转写语音…')).toBeInTheDocument();

    estimateMutate.mockImplementation((_body, options) => {
      options?.onSuccess?.(FRESH_ESTIMATE);
    });
    await user.click(screen.getByRole('button', { name: '开始生成' }));

    expect(prepareMutate).toHaveBeenCalledTimes(2);
    expect(prepareMutate.mock.calls.at(-1)?.[0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
      config: { dedupe: { voiceover: 'standard' } },
    });
    expect(createMutate).not.toHaveBeenCalled();

    act(() => lastOptions!.onSuccess(VOICEOVER_READY));

    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(lastCreateBody()).toMatchObject({
      productId: 'prod_1',
      submit: true,
      previewSeed: 'fresh-seed',
      cutCount: 1,
    });
    expect(lastCreateBody().config?.dedupe?.voiceover).toBe('standard');
  });

  it('estimate 还没返回口播状态（null）时也自动触发 prepare', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    prepareMutate.mockImplementation(() => {});
    await chooseStandard(user);

    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    expect(prepareMutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
      config: { dedupe: { voiceover: 'standard' } },
    });
    expect(createMutate).not.toHaveBeenCalled();
  });

  it('自动流程中重复点击不会重复 prepare 或 create', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    prepareMutate.mockImplementation(() => {});
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));

    const button = screen.getByRole('button', { name: '开始生成' });
    await user.click(button);
    expect(prepareMutate).toHaveBeenCalledTimes(2);
    expect(button).toBeDisabled();
    await user.click(button);
    expect(prepareMutate).toHaveBeenCalledTimes(2);
    expect(createMutate).not.toHaveBeenCalled();
  });

  it('fresh estimate 不足时不自动提交，保留缺口原因', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await chooseStandard(user);
    fireEvent.change(screen.getByLabelText('出几条成片'), { target: { value: '2' } });
    await waitFor(() => expect(lastEstimateBody().cutCount).toBe(2));

    estimateMutate.mockImplementation((_body, options) => {
      options?.onSuccess?.({ ...FRESH_ESTIMATE, maxCuts: 1 });
    });
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    act(() => lastOptions!.onSuccess(VOICEOVER_READY));

    expect(createMutate).not.toHaveBeenCalled();
    expect(
      screen.getByText(/当前范围最多可出 1 条，少于要出的 2 条/),
    ).toBeInTheDocument();
  });

  it('自动转写失败显示错误 Notice 与重试；重试 retryFailed=false（无 failed）', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));

    act(() =>
      lastOptions!.onError(
        new ApiError('准备失败', 50300, { reason: '未安装 faster-whisper' }),
      ),
    );

    expect(createMutate).not.toHaveBeenCalled();
    expect(screen.getByText('语音转写失败')).toBeInTheDocument();
    expect(screen.getByText(/未安装 faster-whisper/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '开始生成' })).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(prepareMutate).toHaveBeenCalledTimes(2);
    expect(
      (prepareMutate.mock.calls[1][0] as { retryFailed?: boolean }).retryFailed,
    ).toBe(false);
  });

  it('terminal failed（failed>0 且无在途）停止自动流程；重试带 retryFailed=true 且不自动重试', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(prepareMutate).toHaveBeenCalledTimes(2);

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

    expect(createMutate).not.toHaveBeenCalled();
    expect(prepareMutate).toHaveBeenCalledTimes(2);
    expect(screen.getByText('有 2 条素材语音转写失败')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(prepareMutate).toHaveBeenCalledTimes(3);
    expect(
      (prepareMutate.mock.calls[2][0] as { retryFailed?: boolean }).retryFailed,
    ).toBe(true);
  });

  it('准备中改类别：自动取消、轮询停止、状态重置，迟到的 ready 不再提交', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let firstOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      firstOptions = firstOptions ?? options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(screen.getByText('正在自动转写语音…')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('第 1 段类别'), {
      target: { value: 'cat_back' },
    });
    await waitFor(() =>
      expect(lastEstimateBody().config?.segments[0].categoryId).toBe('cat_back'),
    );
    expect(screen.queryByText('正在准备中，请稍候…')).not.toBeInTheDocument();
    await waitFor(() => expect(prepareMutate.mock.calls.length).toBeGreaterThanOrEqual(3));

    act(() => firstOptions!.onSuccess(VOICEOVER_READY));
    expect(createMutate).not.toHaveBeenCalled();
  });

  it('准备中改条数：取消自动但仍保留转写状态；ready 后只重估不提交', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(prepareMutate).toHaveBeenCalledTimes(2);
    act(() =>
      lastOptions!.onSuccess({
        ...VOICEOVER_READY,
        total: 3,
        succeeded: 1,
        pending: 1,
        running: 0,
        failed: 0,
        noAudio: 1,
        ready: false,
      }),
    );
    expect(screen.getByText('正在自动转写语音（已转写 1/2）…')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('出几条成片'), { target: { value: '2' } });
    await waitFor(() => expect(lastEstimateBody().cutCount).toBe(2));
    expect(screen.queryByText('正在准备中，请稍候…')).not.toBeInTheDocument();
    expect(screen.getByText('正在自动转写语音（已转写 1/2）…')).toBeInTheDocument();

    act(() => lastOptions!.onSuccess(VOICEOVER_READY));
    expect(createMutate).not.toHaveBeenCalled();
  });

  it('准备中换产品：取消自动并重置准备状态，迟到的 ready 不再提交', async () => {
    const user = userEvent.setup();
    productsMock.mockReturnValue(productsOf(PRODUCTS));
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await user.selectOptions(screen.getByLabelText('工单产品'), 'prod_1');
    await waitFor(() => expect(lastEstimateBody().productId).toBe('prod_1'));
    let firstOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      firstOptions = firstOptions ?? options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(prepareMutate).toHaveBeenCalledTimes(2);

    await user.selectOptions(screen.getByLabelText('工单产品'), 'prod_2');
    await waitFor(() => expect(lastEstimateBody().productId).toBe('prod_2'));
    await waitFor(() =>
      expect(prepareMutate.mock.calls.length).toBeGreaterThanOrEqual(3),
    );
    expect(prepareMutate.mock.calls.at(-1)?.[0]).toMatchObject({
      productId: 'prod_2',
      retryFailed: false,
    });
    expect(screen.queryByText(/尚未准备.*语音转写/)).not.toBeInTheDocument();

    act(() => firstOptions!.onSuccess(VOICEOVER_READY));
    expect(createMutate).not.toHaveBeenCalled();
  });

  it('准备中点存草稿：取消自动流程、按草稿保存，不触发自动提交', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await chooseStandard(user);
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(screen.getByRole('button', { name: '存草稿' })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: '存草稿' }));

    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(lastCreateBody().submit).toBeFalsy();
    expect(screen.queryByText('正在准备中，请稍候…')).not.toBeInTheDocument();
    expect(screen.queryByText(/正在自动转写语音/)).not.toBeInTheDocument();

    act(() => lastOptions!.onSuccess(VOICEOVER_READY));
    expect(createMutate).toHaveBeenCalledTimes(1);
  });

  it('口播已就绪且条数足够时直接提交，不触发 prepare', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await chooseStandard(user);
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('standard'),
    );

    await user.click(screen.getByRole('button', { name: '开始生成' }));

    expect(prepareMutate).not.toHaveBeenCalled();
    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(lastCreateBody().submit).toBe(true);
  });

  it('口播已就绪但 maxCuts 不足时按钮禁用，不触发 prepare', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await chooseStandard(user);
    fireEvent.change(screen.getByLabelText('出几条成片'), { target: { value: '2' } });
    await waitFor(() => expect(lastEstimateBody().cutCount).toBe(2));

    expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled();
    expect(prepareMutate).not.toHaveBeenCalled();
  });

  it('estimate 失败时即便口播未就绪也不允许点击且不自动 prepare', async () => {
    const user = userEvent.setup();
    estimateErrorRef.current = true;
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await user.click(screen.getByRole('radio', { name: '标准' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.dedupe?.voiceover).toBe('standard'),
    );

    expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled();
    expect(prepareMutate).not.toHaveBeenCalled();
  });

  it('create 失败（409）不自动重试，错误走 toast', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    await chooseStandard(user);
    createMutate.mockImplementation((_body, options) => {
      options.onError(new ApiError('口播冲突', 40900, { reason: '口播去重' }));
    });

    await user.click(screen.getByRole('button', { name: '开始生成' }));

    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(toastMock).toHaveBeenCalledWith(expect.stringContaining('口播'));
  });

  it('口播关、字幕开时自动准备，开始生成等待 ready 后自动提交', async () => {
    const user = userEvent.setup();
    estimateRef.current = { ...ESTIMATE, voiceover: VOICEOVER_NOT_READY };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    let lastOptions: PrepareOptions | null = null;
    prepareMutate.mockImplementation((_body, options) => {
      lastOptions = options;
    });
    await user.click(screen.getByRole('checkbox', { name: '自动字幕（语音识别）' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.subtitle).toEqual({ mode: 'auto' }),
    );
    await waitFor(() => expect(prepareMutate).toHaveBeenCalledTimes(1));
    expect(prepareMutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      retryFailed: false,
      config: { subtitle: { mode: 'auto' } },
    });

    estimateMutate.mockImplementation((_body, options) => {
      options?.onSuccess?.(FRESH_ESTIMATE);
    });
    await user.click(screen.getByRole('button', { name: '开始生成' }));
    expect(prepareMutate).toHaveBeenCalledTimes(2);
    expect(createMutate).not.toHaveBeenCalled();

    act(() => lastOptions!.onSuccess(VOICEOVER_READY));

    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(lastCreateBody().config?.subtitle).toEqual({ mode: 'auto' });
  });
});

describe('创建工单 · 片段时长映射', () => {
  const FW_CLIP: MixcutFrameworkOut = {
    id: 'fw_clip',
    name: '带片段配方',
    ownerId: 'u1',
    config: {
      schemaVersion: 2,
      segments: [
        { key: 's_1', categoryId: 'cat_front', tagIds: [], clipDurationSec: 3.5 },
      ],
      limits: { assetMaxUsesPerOrder: 1 },
    },
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
    lastUsedAt: null,
  };

  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    frameworksState.current = {
      data: [FW_CLIP],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('套用框架保留 clipDurationSec，并随预估发出', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('button', { name: /带片段配方/ }));

    await waitFor(() =>
      expect(lastEstimateBody().config?.segments[0].clipDurationSec).toBe(3.5),
    );
  });

  it('段行填片段时长后写回 config；未填时 body 没有该键', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().config?.segments[0]).not.toHaveProperty(
      'clipDurationSec',
    );

    fireEvent.change(screen.getByLabelText('第 1 段片段时长（秒）'), {
      target: { value: '2.5' },
    });
    await waitFor(() =>
      expect(lastEstimateBody().config?.segments[0].clipDurationSec).toBe(2.5),
    );
  });
});

describe('创建工单 · 倍速/音量/转场映射', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('段行设置后随预估发出；默认不写键', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    const first = lastEstimateBody().config?.segments[0];
    expect(first).not.toHaveProperty('speed');
    expect(first).not.toHaveProperty('volume');
    expect(first).not.toHaveProperty('transition');

    fireEvent.change(screen.getByLabelText('第 1 段倍速'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('第 1 段音量（%）'), { target: { value: '50' } });
    fireEvent.change(screen.getByLabelText('第 2 段转场'), { target: { value: 'dissolve' } });

    await waitFor(() => {
      const segments = lastEstimateBody().config?.segments ?? [];
      expect(segments[0].speed).toBe(2);
      expect(segments[0].volume).toBe(0.5);
      expect(segments[1].transition).toBe('dissolve');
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

describe('创建工单 · 字幕与配乐', () => {
  const AUTO_SUBTITLE = { name: '自动字幕（语音识别）' };

  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    frameworksState.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('字幕开关默认关；打开后 estimate body 带 subtitle.mode=auto，关闭后为 null', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(lastEstimateBody().config?.subtitle ?? null).toBeNull();
    expect(document.querySelector('input[type="file"]')).toBeNull();
    const toggle = screen.getByRole('checkbox', AUTO_SUBTITLE);
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    await waitFor(() =>
      expect(lastEstimateBody().config?.subtitle).toEqual({ mode: 'auto' }),
    );
    expect(toggle).toBeChecked();

    await user.click(toggle);
    await waitFor(() =>
      expect(lastEstimateBody().config?.subtitle ?? null).toBeNull(),
    );
    expect(toggle).not.toBeChecked();
  });

  it('口播与字幕都关时不显示任何语音转写提示', async () => {
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/正在自动转写语音/)).not.toBeInTheDocument();
    expect(screen.queryByText('语音转写失败')).not.toBeInTheDocument();
  });

  it('选择配乐、调音量后随预估发出；移除后为 null', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('button', { name: '选择配乐' }));
    await user.click(screen.getByRole('button', { name: '挑选音频' }));
    await waitFor(() =>
      expect(lastEstimateBody().config?.music).toMatchObject({
        assetId: 'audio_1',
        name: 'BGM.mp3',
        volume: 0.3,
      }),
    );

    fireEvent.change(screen.getByLabelText('配乐音量（%）'), {
      target: { value: '50' },
    });
    await waitFor(() =>
      expect(lastEstimateBody().config?.music?.volume).toBe(0.5),
    );

    await user.click(screen.getByRole('button', { name: '移除配乐' }));
    await waitFor(() => {
      expect(lastEstimateBody().config?.music ?? null).toBeNull();
    });
  });

  it('套用框架保留自动字幕与配乐', async () => {
    const user = userEvent.setup();
    frameworksState.current = {
      data: [
        {
          id: 'fw_1',
          name: '两段配方',
          ownerId: 'u1',
          config: {
            schemaVersion: 2,
            segments: [{ key: 's_1', categoryId: 'cat_front', tagIds: [] }],
            limits: { assetMaxUsesPerOrder: 1 },
          },
          createdAt: '2026-12-01T00:00:00Z',
          updatedAt: '2026-12-01T00:00:00Z',
          lastUsedAt: null,
        },
      ],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    renderPanel();
    await waitFor(() => expect(estimateMutate).toHaveBeenCalled());

    await user.click(screen.getByRole('checkbox', AUTO_SUBTITLE));
    await waitFor(() =>
      expect(lastEstimateBody().config?.subtitle).toEqual({ mode: 'auto' }),
    );
    await user.click(screen.getByRole('button', { name: '选择配乐' }));
    await user.click(screen.getByRole('button', { name: '挑选音频' }));
    await waitFor(() => expect(lastEstimateBody().config?.music).toBeTruthy());

    await user.click(screen.getByRole('button', { name: /两段配方/ }));

    await waitFor(() => {
      expect(lastEstimateBody().config?.subtitle).toEqual({ mode: 'auto' });
      expect(lastEstimateBody().config?.music?.assetId).toBe('audio_1');
    });
  });
});

describe('创建工单 · 打磨批（窄屏/按钮/入口高度）', () => {
  const FW: MixcutFrameworkOut = {
    id: 'fw_polish',
    name: '打磨配方',
    ownerId: 'u1',
    config: {
      schemaVersion: 2,
      segments: [{ key: 's_1', categoryId: 'cat_front', tagIds: [] }],
      limits: { assetMaxUsesPerOrder: 1 },
    },
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
    lastUsedAt: null,
  };

  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCTS[0]]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    frameworksState.current = {
      data: [FW],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    estimateMutate.mockReset();
    createMutate.mockReset();
    prepareMutate.mockReset();
    estimateRef.current = null;
    estimateErrorRef.current = false;
  });

  it('窄屏预留：提示断点 800、summary 两行、标签 5.5rem', () => {
    renderPanel();

    expect(screen.getByText(/留空继承全局 90 秒/).className).toContain(
      'min-[800px]:min-h-0',
    );
    expect(screen.getByText(/预计最多可出 1 条/).className).toContain('min-h-9');
    expect(screen.getByText('同一素材最多用').className).toContain('w-[5.5rem]');
  });

  it('入口区固定高度；空态按钮改名且「管理框架」唯一', async () => {
    const user = userEvent.setup();
    const view = renderPanel();
    const picker = screen.getByRole('group', { name: '框架卡片' });
    expect(picker.className).toContain('h-64');
    expect(picker.className).toContain('sm:h-72');
    expect(picker.className).not.toContain('min-h-56');

    frameworksState.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: frameworksRefetch,
    };
    view.rerender(
      <MemoryRouter>
        <CustomOrderPanel
          categories={CATEGORIES}
          tags={TAGS}
          onManageFrameworks={manageFrameworks}
        />
      </MemoryRouter>,
    );

    expect(screen.queryAllByRole('button', { name: '管理框架' })).toHaveLength(0);
    await user.click(screen.getByRole('button', { name: '打开框架管理' }));
    expect(manageFrameworks).toHaveBeenCalledTimes(1);
  });
});
