import { describe, expect, it } from 'vitest';
import type { MixcutClassifyTaskOut } from '@/shared/api/schema';
import { classifyTaskNeedsPolling, isClassifyTaskActive } from './mixcut.queries';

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
