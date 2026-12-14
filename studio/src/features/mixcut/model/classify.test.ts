import { describe, expect, it } from 'vitest';
import type { MixcutClassifyTaskOut } from '@/shared/api/schema';
import {
  classifyBlockedReason,
  classifyCountEntries,
  classifyProgress,
  classifyReviewReady,
} from './classify';

const VIDEO = { categoryId: null, kind: 'video', valid: true, durationSec: 12 };

describe('AI 分类入口判定', () => {
  it('全部未分类视频才允许发起', () => {
    expect(classifyBlockedReason([VIDEO], 1, true)).toBeUndefined();
  });

  it('无权限优先于其他原因，保证入口说明的是「找谁开权限」', () => {
    expect(classifyBlockedReason([], 0, false)).toContain('权限');
  });

  it('混入已分类素材、图片、失效或超长原片都给出各自原因', () => {
    expect(
      classifyBlockedReason([{ ...VIDEO, categoryId: 'cat_front' }], 1, true),
    ).toContain('全部未分类');
    expect(classifyBlockedReason([{ ...VIDEO, kind: 'image' }], 1, true)).toContain(
      '只支持视频',
    );
    expect(classifyBlockedReason([{ ...VIDEO, valid: false }], 1, true)).toContain(
      '失效',
    );
    expect(classifyBlockedReason([{ ...VIDEO, durationSec: 31 }], 1, true)).toContain(
      '30 秒',
    );
  });

  it('11–50 条允许；51 条与选择已不在当前列表都会被挡住', () => {
    const eleven = Array.from({ length: 11 }, () => VIDEO);
    expect(classifyBlockedReason(eleven, 11, true)).toBeUndefined();
    const fifty = Array.from({ length: 50 }, () => VIDEO);
    expect(classifyBlockedReason(fifty, 50, true)).toBeUndefined();
    const fiftyOne = Array.from({ length: 51 }, () => VIDEO);
    expect(classifyBlockedReason(fiftyOne, 51, true)).toContain('最多 50 条');
    expect(classifyBlockedReason([VIDEO], 2, true)).toContain('重新选择');
  });
});

function task(patch: Partial<MixcutClassifyTaskOut>): MixcutClassifyTaskOut {
  return {
    id: 'task_1',
    status: 'running',
    createdBy: 'user_1',
    model: 'm',
    promptVersion: 'v1',
    settings: { model: 'm', temperature: 0.2, maxTokens: 1024, timeoutSec: 120, budgetSec: 180 },
    totalCount: 3,
    createdAt: '2026-12-04T00:00:00Z',
    suggestions: [],
    ...patch,
  };
}

describe('AI 分类进度', () => {
  it('已跳过计入完成，进度条不会停在半路', () => {
    const progress = classifyProgress(
      task({
        status: 'cancelled',
        suggestions: [
          { id: 's1', assetId: 'a', status: 'succeeded' },
          { id: 's2', assetId: 'b', status: 'running' },
          { id: 's3', assetId: 'c', status: 'skipped' },
        ],
      }),
    );
    expect(progress).toMatchObject({
      total: 3,
      succeeded: 1,
      running: 1,
      skipped: 1,
      done: 2,
      percent: 67,
      active: false,
      currentPosition: 0,
    });
  });

  it('运行中按逐条状态给出正在处理的序号（position 从 0 起）', () => {
    const progress = classifyProgress(
      task({
        suggestions: [
          { id: 's1', assetId: 'a', status: 'succeeded' },
          { id: 's2', assetId: 'b', status: 'running', position: 1 },
          { id: 's3', assetId: 'c', status: 'pending' },
        ],
      }),
    );
    expect(progress.currentPosition).toBe(2);
    expect(progress.active).toBe(true);
    expect(progress.pending).toBe(1);
  });

  it('任务还没返回逐条数据时进度为 0，不显示 NaN', () => {
    expect(classifyProgress(undefined)).toMatchObject({ total: 0, percent: 0, active: false });
  });

  it('已应用也计入完成，审核应用后进度不会掉到 100% 以下', () => {
    const progress = classifyProgress(
      task({
        status: 'completed',
        suggestions: [
          { id: 's1', assetId: 'a', status: 'succeeded' },
          { id: 's2', assetId: 'b', status: 'applied' },
          { id: 's3', assetId: 'c', status: 'skipped' },
        ],
      }),
    );
    expect(progress).toMatchObject({ applied: 1, done: 3, percent: 100, active: false });
  });

  it('摘要计数把已应用与未应用的成功分开，顺序固定为已应用/成功/失败/跳过', () => {
    const entries = classifyCountEntries(
      classifyProgress(
        task({
          status: 'completed',
          suggestions: [
            { id: 's1', assetId: 'a', status: 'succeeded' },
            { id: 's2', assetId: 'b', status: 'applied' },
            { id: 's3', assetId: 'c', status: 'failed' },
            { id: 's4', assetId: 'd', status: 'skipped' },
          ],
        }),
      ),
    );
    expect(entries.map((entry) => `${entry.label}:${entry.value}`)).toEqual([
      '已应用:1',
      '成功（未应用）:1',
      '失败:1',
      '跳过:1',
    ]);
  });
});

describe('审核视图就绪判定', () => {
  it('只有终态任务能进审核；运行中还不行', () => {
    expect(classifyReviewReady(task({ status: 'running' }))).toBe(false);
    expect(classifyReviewReady(task({ status: 'completed' }))).toBe(true);
    expect(classifyReviewReady(task({ status: 'failed' }))).toBe(true);
    expect(classifyReviewReady(task({ status: 'cancelled' }))).toBe(true);
  });

  it('取消后在途那条落定前停在进度视图', () => {
    expect(
      classifyReviewReady(
        task({
          status: 'cancelled',
          suggestions: [{ id: 's2', assetId: 'b', status: 'running' }],
        }),
      ),
    ).toBe(false);
    expect(
      classifyReviewReady(
        task({
          status: 'cancelled',
          suggestions: [{ id: 's2', assetId: 'b', status: 'skipped' }],
        }),
      ),
    ).toBe(true);
  });
});
