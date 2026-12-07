import { createElement, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type {
  MixcutClassifyApplyOut,
  MixcutClassifyTaskOut,
  MixcutClassifyTaskSummaryOut,
  Page,
} from '@/shared/api/schema';
import { mixcutApi } from './mixcut.api';
import {
  classifyTaskNeedsPolling,
  isClassifyTaskActive,
  mixcutKeys,
  useAddMixcutAssets,
  useApplyMixcutClassifyTask,
  useBulkMixcutAssets,
  useCopyMixcutAssets,
  useCopyMixcutFolder,
  useMixcutClassifyHistory,
  useMoveMixcutAssets,
  usePatchMixcutAsset,
  useRemoveMixcutAsset,
} from './mixcut.queries';

function task(patch: Partial<MixcutClassifyTaskOut> = {}): MixcutClassifyTaskOut {
  return {
    id: 'task_1',
    status: 'running',
    createdBy: 'user_1',
    model: 'model-x',
    promptVersion: 'v1',
    settings: {
      model: 'model-x',
      temperature: 0.2,
      maxTokens: 1024,
      timeoutSec: 120,
      budgetSec: 180,
    },
    totalCount: 2,
    createdAt: '2026-12-04T00:00:00Z',
    suggestions: [],
    ...patch,
  };
}

describe('AI 分类任务轮询条件', () => {
  it('排队与运行中都要继续轮询', () => {
    expect(classifyTaskNeedsPolling(task({ status: 'queued' }))).toBe(true);
    expect(classifyTaskNeedsPolling(task({ status: 'running' }))).toBe(true);
  });

  it('取消后仍有在途建议时继续轮询到它落定（避免僵尸“处理中”）', () => {
    expect(
      classifyTaskNeedsPolling(
        task({
          status: 'cancelled',
          suggestions: [
            { id: 's1', assetId: 'a', status: 'succeeded' },
            { id: 's2', assetId: 'b', status: 'running' },
            { id: 's3', assetId: 'c', status: 'skipped' },
          ],
        }),
      ),
    ).toBe(true);
  });

  it('任务终态且没有在途建议时停轮询', () => {
    expect(
      classifyTaskNeedsPolling(
        task({
          status: 'cancelled',
          suggestions: [
            { id: 's1', assetId: 'a', status: 'succeeded' },
            { id: 's2', assetId: 'b', status: 'skipped' },
          ],
        }),
      ),
    ).toBe(false);
    expect(classifyTaskNeedsPolling(task({ status: 'completed', suggestions: [] }))).toBe(false);
    expect(classifyTaskNeedsPolling(undefined)).toBe(false);
  });

  it('isClassifyTaskActive 只看任务自身状态', () => {
    expect(isClassifyTaskActive('queued')).toBe(true);
    expect(isClassifyTaskActive('running')).toBe(true);
    expect(isClassifyTaskActive('cancelled')).toBe(false);
    expect(isClassifyTaskActive(undefined)).toBe(false);
  });
});

describe('应用分类建议后的刷新链路', () => {
  it('失效素材集合/详情/计数/词表四处，并把响应的任务写回缓存', async () => {
    const appliedTask = task({
      status: 'completed',
      suggestions: [
        {
          id: 'sug_1',
          assetId: 'ref_a',
          status: 'applied',
          appliedCategoryId: 'cat_front',
          appliedTagIds: [],
        },
      ],
    });
    const response: MixcutClassifyApplyOut = {
      applied: 1,
      skipped: 0,
      results: [
        {
          suggestionId: 'sug_1',
          assetId: 'ref_a',
          status: 'applied',
          categoryId: 'cat_front',
          tagIds: [],
        },
      ],
      task: appliedTask,
    };
    const applySpy = vi
      .spyOn(mixcutApi, 'applyClassificationTask')
      .mockResolvedValue(response);

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(client, 'invalidateQueries');
    const setDataSpy = vi.spyOn(client, 'setQueryData');
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);

    const { result } = renderHook(() => useApplyMixcutClassifyTask(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({
        taskId: 'task_1',
        body: { items: [{ suggestionId: 'sug_1', categoryId: 'cat_front', tagIds: [] }] },
      });
    });

    expect(applySpy).toHaveBeenCalledWith('task_1', {
      items: [{ suggestionId: 'sug_1', categoryId: 'cat_front', tagIds: [] }],
    });
    // 任务/建议不回读：响应的 task 直接写回分类任务缓存
    expect(setDataSpy).toHaveBeenCalledWith(mixcutKeys.classifyTask('task_1'), appliedTask);
    // 列表、单个素材详情、未分类计数、类别/标签统计、片段候选池一起失效（前缀各自独立）
    expect(invalidateSpy.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([
      [...mixcutKeys.all, 'assets'],
      [...mixcutKeys.all, 'asset'],
      [...mixcutKeys.all, 'asset-summary'],
      [...mixcutKeys.all, 'taxonomy'],
      [...mixcutKeys.all, 'pool-preview'],
    ]);
    // 写回的是响应里的任务，不是本地推断的
    expect(client.getQueryData(mixcutKeys.classifyTask('task_1'))).toEqual(appliedTask);
  });
});

describe('素材写操作的查询失效范围', () => {
  function wrapper() {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    // 只观察本文件里的失效调用，不受 QueryClient 内部行为干扰。
    const invalidateSpy = vi.spyOn(client, 'invalidateQueries');
    const component = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
    return { invalidateSpy, component };
  }

  async function keysAfterMutation<TVariables>(
    hook: () => { mutateAsync: (variables: TVariables) => Promise<unknown> },
    variables: TVariables,
  ) {
    const { invalidateSpy, component } = wrapper();
    const { result } = renderHook(hook, { wrapper: component });
    await act(async () => {
      await result.current.mutateAsync(variables);
    });
    return invalidateSpy.mock.calls.map(([filters]) => filters?.queryKey);
  }

  it('改素材只失效素材、计数、词表和目录，不动分类任务', async () => {
    vi.spyOn(mixcutApi, 'patch').mockResolvedValue({ id: 'ref_1' } as never);

    const keys = await keysAfterMutation(() => usePatchMixcutAsset(), {
      id: 'ref_1',
      body: { categoryId: 'cat_front' },
    });

    expect(keys).toEqual([
      [...mixcutKeys.all, 'assets'],
      [...mixcutKeys.all, 'asset'],
      [...mixcutKeys.all, 'asset-summary'],
      [...mixcutKeys.all, 'taxonomy'],
      [...mixcutKeys.all, 'pool-preview'],
      [...mixcutKeys.all, 'folders'],
    ]);
    // 整体失效会把分类任务/建议一起打回重拉，打断分类轮询。
    expect(keys).not.toContainEqual([...mixcutKeys.all]);
    expect(keys).not.toContainEqual(mixcutKeys.classifyTask('task_1'));
  });

  it('入库/删除/批量不整体失效，刷新产品计数且不碰分类任务与订单', async () => {
    vi.spyOn(mixcutApi, 'add').mockResolvedValue({} as never);
    vi.spyOn(mixcutApi, 'remove').mockResolvedValue({} as never);
    vi.spyOn(mixcutApi, 'bulk').mockResolvedValue({} as never);

    const addKeys = await keysAfterMutation(() => useAddMixcutAssets(), {
      libraryAssetIds: ['lib_1'],
    });
    const removeKeys = await keysAfterMutation(() => useRemoveMixcutAsset(), 'ref_1');
    const bulkKeys = await keysAfterMutation(() => useBulkMixcutAssets(), {
      assetIds: ['ref_1'],
      action: 'remove',
    });

    for (const keys of [addKeys, removeKeys, bulkKeys]) {
      expect(keys).not.toContainEqual([...mixcutKeys.all]);
      expect(keys).not.toContainEqual(mixcutKeys.classifyTask('task_1'));
      expect(keys).not.toContainEqual([...mixcutKeys.all, 'orders']);
      expect(keys).toContainEqual([...mixcutKeys.all, 'assets']);
      expect(keys).toContainEqual([...mixcutKeys.all, 'pool-preview']);
      expect(keys).toContainEqual([...mixcutKeys.all, 'products']);
    }
  });

  it('搬移/复制素材与复制目录额外刷新产品墙计数', async () => {
    vi.spyOn(mixcutApi, 'copyAssets').mockResolvedValue({} as never);
    vi.spyOn(mixcutApi, 'moveAssets').mockResolvedValue({} as never);
    vi.spyOn(mixcutApi, 'copyFolder').mockResolvedValue({} as never);

    const copyKeys = await keysAfterMutation(() => useCopyMixcutAssets(), {
      assetIds: ['ref_1'],
      productId: 'prod_2',
    });
    const moveKeys = await keysAfterMutation(() => useMoveMixcutAssets(), {
      assetIds: ['ref_1'],
      productId: 'prod_2',
    });
    const folderKeys = await keysAfterMutation(() => useCopyMixcutFolder(), {
      id: 'f_1',
      body: { productId: 'prod_2' },
    });

    for (const keys of [copyKeys, moveKeys, folderKeys]) {
      // 跨产品搬移/复制会改产品卡的引用数，必须一起刷新。
      expect(keys).toContainEqual([...mixcutKeys.all, 'products']);
      expect(keys).toContainEqual([...mixcutKeys.all, 'pool-preview']);
      expect(keys).not.toContainEqual([...mixcutKeys.all]);
      expect(keys).not.toContainEqual(mixcutKeys.classifyTask('task_1'));
    }
  });
});

describe('分类任务历史分页', () => {
  function row(id: string): MixcutClassifyTaskSummaryOut {
    return {
      id,
      status: 'completed',
      createdBy: 'user_1',
      createdByName: '管理员',
      model: 'model-x',
      promptVersion: 'v1',
      totalCount: 1,
      succeededCount: 1,
      failedCount: 0,
      skippedCount: 0,
      error: '',
      createdAt: '2026-12-04T00:00:00Z',
    };
  }

  it('翻页保留上一页，避免列表闪空；第二页到位后替换', async () => {
    const first: Page<MixcutClassifyTaskSummaryOut> = {
      items: [row('task_1')],
      total: 2,
      page: 1,
      pageSize: 10,
    };
    const second: Page<MixcutClassifyTaskSummaryOut> = {
      items: [row('task_2')],
      total: 2,
      page: 2,
      pageSize: 10,
    };
    let releaseSecond: ((page: Page<MixcutClassifyTaskSummaryOut>) => void) | undefined;
    const spy = vi
      .spyOn(mixcutApi, 'classificationTasks')
      .mockResolvedValueOnce(first)
      .mockImplementationOnce(
        () =>
          new Promise<Page<MixcutClassifyTaskSummaryOut>>((resolve) => {
            releaseSecond = resolve;
          }),
      );

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
    const { result, rerender } = renderHook(
      ({ page }: { page: number }) =>
        useMixcutClassifyHistory({ page, pageSize: 10 }, { keepPreviousData: page > 1 }),
      { wrapper, initialProps: { page: 1 } },
    );

    await waitFor(() => expect(result.current.data?.items[0]?.id).toBe('task_1'));

    rerender({ page: 2 });
    // 第二页还在飞：上一页仍显示，不回落成空列表/骨架。
    expect(result.current.data?.items[0]?.id).toBe('task_1');
    expect(result.current.isFetching).toBe(true);

    await act(async () => {
      releaseSecond?.(second);
    });
    await waitFor(() => expect(result.current.data?.items[0]?.id).toBe('task_2'));
    expect(spy).toHaveBeenLastCalledWith({ page: 2, pageSize: 10 });
  });
});
