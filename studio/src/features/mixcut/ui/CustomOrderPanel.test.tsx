import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutCategoryOut,
  MixcutEstimateIn,
  MixcutEstimateOut,
  MixcutOrderIn,
  MixcutProductOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { CustomOrderPanel } from './CustomOrderPanel';

/**
 * 两段估算：s1 够用、s2 差一条 —— 用来同时验候选数与缺口。
 * `vi.hoisted` 里建好，因为 mock 工厂在模块求值前就会被调用。
 */
const {
  productsMock,
  foldersMock,
  estimateMutate,
  createMutate,
  estimateRef,
  estimateErrorRef,
  ESTIMATE,
} = vi.hoisted(
  () => ({
    productsMock: vi.fn(),
    foldersMock: vi.fn(),
    estimateMutate: vi.fn(),
    createMutate: vi.fn(),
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
    },
  }),
);

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useEstimateMixcutOrder: () => ({
    mutate: estimateMutate,
    isPending: false,
    isError: estimateErrorRef.current,
    data: estimateRef.current ?? ESTIMATE,
  }),
  useCreateMixcutOrder: () => ({ mutate: createMutate, isPending: false }),
  useSaveMixcutFramework: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
  useMixcutReviewers: () => ({ data: [] }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: vi.fn() }));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 3, frameworkCount: 0 },
  { id: 'cat_back', name: '后段', sortOrder: 2, assetCount: 1, frameworkCount: 0 },
];
const TAGS: MixcutTagOut[] = [];

const PRODUCTS: MixcutProductOut[] = [
  { id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 4 },
  { id: 'prod_2', name: '秋装', sortOrder: 2, assetCount: 0 },
];

function productsOf(items: MixcutProductOut[]) {
  return { data: items, isLoading: false, error: null };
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
      <CustomOrderPanel categories={CATEGORIES} tags={TAGS} preset={preset} />
    </MemoryRouter>,
  );
}

describe('创建工单 · 选产品与段候选数', () => {
  beforeEach(() => {
    productsMock.mockReset().mockReturnValue(productsOf(PRODUCTS));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    estimateMutate.mockReset();
    createMutate.mockReset();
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
