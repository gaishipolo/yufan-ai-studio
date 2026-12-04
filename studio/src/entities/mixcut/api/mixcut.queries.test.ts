import { createElement, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutClassifyApplyOut, MixcutClassifyTaskOut } from '@/shared/api/schema';
import { mixcutApi } from './mixcut.api';
import {
  classifyTaskNeedsPolling,
  isClassifyTaskActive,
  mixcutKeys,
  useApplyMixcutClassifyTask,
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
    // 列表、单个素材详情、未分类计数、类别/标签统计一起失效（前缀各自独立）
    expect(invalidateSpy.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([
      [...mixcutKeys.all, 'assets'],
      [...mixcutKeys.all, 'asset'],
      [...mixcutKeys.all, 'asset-summary'],
      [...mixcutKeys.all, 'taxonomy'],
    ]);
    // 写回的是响应里的任务，不是本地推断的
    expect(client.getQueryData(mixcutKeys.classifyTask('task_1'))).toEqual(appliedTask);
  });
});
