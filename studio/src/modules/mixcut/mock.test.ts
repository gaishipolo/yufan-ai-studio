import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { describe, expect, it } from 'vitest';
import { mockAdapter } from '@/mocks/adapter';
import type { ApiResponse } from '@/shared/api/types';
import type {
  MixcutClassifyApplyOut,
  MixcutClassifyTaskOut,
  MixcutClassifyTaskSummaryOut,
  Page,
} from '@/shared/api/schema';

/**
 * 混剪 AI 分类审核的 mock 契约。
 *
 * 演示任务 id 固定为 `demo`：断言的是「改对类别/标签后能应用、非法标签只报原因
 * 不定案、明确不采纳才跳过」这几条语义，不绑具体种子文案。
 */

async function call<T>(
  method: string,
  url: string,
  options: { data?: unknown } = {},
): Promise<{ status: number; body: ApiResponse<T> & { data: T } }> {
  const config = {
    url,
    method,
    data: options.data === undefined ? undefined : JSON.stringify(options.data),
    headers: new AxiosHeaders(),
  } as unknown as InternalAxiosRequestConfig;

  const response = await mockAdapter(config);
  return { status: response.status, body: response.data as ApiResponse<T> & { data: T } };
}

describe('混剪分类审核 mock · 应用', () => {
  it('非法标签只报原因不定案，改对后可应用；不选类别才明确跳过', async () => {
    const initial = await call<MixcutClassifyTaskOut>(
      'GET',
      '/mixcut/classification/tasks/demo',
    );
    expect(initial.body.data.suggestions?.map((item) => item.id)).toEqual([
      'demo_sug_1',
      'demo_sug_2',
    ]);

    // 跨类别标签：跳过但不把建议定案（保持 succeeded，可改对重试）
    const invalid = await call<MixcutClassifyApplyOut>(
      'POST',
      '/mixcut/classification/tasks/demo/apply',
      {
        data: {
          items: [
            {
              suggestionId: 'demo_sug_1',
              categoryId: 'demo_cat_back',
              tagIds: ['demo_tag_talk'],
            },
          ],
        },
      },
    );
    expect(invalid.body.data.applied).toBe(0);
    expect(invalid.body.data.results?.[0].reason).toContain('标签不属于所选类别');
    expect(
      invalid.body.data.task.suggestions?.find((item) => item.id === 'demo_sug_1')?.status,
    ).toBe('succeeded');

    // 改到后段词表后可应用
    const applied = await call<MixcutClassifyApplyOut>(
      'POST',
      '/mixcut/classification/tasks/demo/apply',
      {
        data: {
          items: [
            {
              suggestionId: 'demo_sug_1',
              categoryId: 'demo_cat_back',
              tagIds: ['demo_tag_street'],
            },
          ],
        },
      },
    );
    expect(applied.body.data.applied).toBe(1);
    const appliedSuggestion = applied.body.data.task.suggestions?.find(
      (item) => item.id === 'demo_sug_1',
    );
    expect(appliedSuggestion?.status).toBe('applied');
    expect(appliedSuggestion?.appliedCategoryId).toBe('demo_cat_back');
    expect(appliedSuggestion?.appliedTagIds).toEqual(['demo_tag_street']);

    // 类别留空 = 明确不采纳：建议定案为跳过，素材保持未分类
    const skipped = await call<MixcutClassifyApplyOut>(
      'POST',
      '/mixcut/classification/tasks/demo/apply',
      {
        data: {
          items: [{ suggestionId: 'demo_sug_2', categoryId: null, tagIds: [] }],
        },
      },
    );
    expect(skipped.body.data.skipped).toBe(1);
    expect(
      skipped.body.data.task.suggestions?.find((item) => item.id === 'demo_sug_2')?.status,
    ).toBe('skipped');
  });
});

describe('混剪分类任务历史 mock · 列表', () => {
  it('列表返回演示任务汇总，取消后同一行状态同步', async () => {
    const before = await call<Page<MixcutClassifyTaskSummaryOut>>(
      'GET',
      '/mixcut/classification/tasks',
    );
    expect(before.status).toBe(200);
    expect(before.body.data.total).toBe(1);
    expect(before.body.data.items.map((item) => item.id)).toEqual(['demo']);
    const row = before.body.data.items[0];
    expect(row.createdByName).toBe('演示账号');
    expect(row.model).toBe('demo-video-model');

    await call<MixcutClassifyTaskOut>('POST', '/mixcut/classification/tasks/demo/cancel');

    const after = await call<Page<MixcutClassifyTaskSummaryOut>>(
      'GET',
      '/mixcut/classification/tasks',
    );
    // 列表与详情读同一份可变状态：取消后无需刷新页面就能看到新状态。
    expect(after.body.data.items[0].status).toBe('cancelled');
  });
});
