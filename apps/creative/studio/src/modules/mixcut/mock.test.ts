import '@app/mocks-register';
import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { describe, expect, it } from 'vitest';
import { mockAdapter } from '@/mocks/adapter';
import type { ApiResponse } from '@/shared/api/types';
import type {
  MixcutClassifyApplyOut,
  MixcutClassifyTaskOut,
  MixcutClassifyTaskSummaryOut,
  MixcutEstimateOut,
  MixcutLimitsOut,
  MixcutOrderConfig,
  MixcutOrderOut,
  MixcutOrderSummaryOut,
  MixcutReferencedIdsOut,
  MixcutRenderErrorOut,
  MixcutTaskCenterPageOut,
  MixcutVoiceoverStatusOut,
  MixcutVoiceoverTermOut,
  Page,
} from '@/shared/api/schema';

/**
 * 混剪 mock 契约：AI 分类审核 + 建单/预估。
 *
 * 演示任务 id 固定为 `demo`：断言的是「改对类别/标签后能应用、非法标签只报原因
 * 不定案、明确不采纳才跳过」这几条语义，不绑具体种子文案。
 * 建单/预估 mock 只求字段结构与真实契约一致，不追求端到端可跑。
 */

async function call<T>(
  method: string,
  url: string,
  options: { params?: Record<string, unknown>; data?: unknown } = {},
): Promise<{ status: number; body: ApiResponse<T> & { data: T } }> {
  const config = {
    url,
    method,
    params: options.params,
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

const DEMO_CONFIG: MixcutOrderConfig = {
  schemaVersion: 2,
  segments: [
    { key: 'demo_s_1', categoryId: 'demo_cat_front', tagIds: [] },
    { key: 'demo_s_2', categoryId: 'demo_cat_back', tagIds: [] },
  ],
  limits: { assetMaxUsesPerOrder: 1 },
};

describe('混剪建单/预估 mock · 预估', () => {
  it('返回与契约一致的预估字段，生效上限只收紧到运维全局 90 秒', async () => {
    const response = await call<MixcutEstimateOut>('POST', '/mixcut/orders/estimate', {
      data: {
        productId: 'demo_prod',
        cutCount: 2,
        previewSeed: 'seed-x',
        config: { ...DEMO_CONFIG, limits: { assetMaxUsesPerOrder: 1, cutMaxDurationSec: 120 } },
      },
    });

    expect(response.status).toBe(200);
    const data = response.body.data;
    expect(data.maxCuts).toBe(2);
    expect(data.previewSeed).toBe('seed-x');
    expect(data.globalCutMaxDurationSec).toBe(90);
    // override 120 不能超过运维全局 90
    expect(data.cutMaxDurationSec).toBe(90);
    expect(data.segments?.map((segment) => segment.segmentKey)).toEqual([
      'demo_s_1',
      'demo_s_2',
    ]);
    expect(data.segments?.[0]).toMatchObject({
      candidateCount: 4,
      maxCuts: 8,
      shortage: 0,
      minDurationSec: 8,
      maxDurationSec: 15,
    });
    expect(data.shortages).toEqual([]);
    expect(data.minDurationSec).toBe(16);
    expect(data.maxDurationSec).toBe(30);
  });

  it('缺少 productId 时返回 422，不伪造结果', async () => {
    await expect(
      call<MixcutEstimateOut>('POST', '/mixcut/orders/estimate', { data: {} }),
    ).rejects.toMatchObject({ response: { status: 422 } });
  });
});

describe('混剪建单/预估 mock · 建单', () => {
  it('草稿与提交两种状态，回显产品/条数/配置', async () => {
    const draft = await call<MixcutOrderOut>('POST', '/mixcut/orders', {
      data: {
        productId: 'demo_prod',
        title: '演示标题',
        cutCount: 2,
        config: DEMO_CONFIG,
      },
    });
    expect(draft.status).toBe(200);
    expect(draft.body.data).toMatchObject({
      id: 'demo_order',
      title: '演示标题',
      productId: 'demo_prod',
      status: 'draft',
      cutCount: 2,
      config: DEMO_CONFIG,
      reviewerId: '',
    });
    expect(draft.body.data.createdAt).toBe('2026-12-09T00:00:00Z');

    const submitted = await call<MixcutOrderOut>('POST', '/mixcut/orders', {
      data: { productId: 'demo_prod', cutCount: 1, submit: true },
    });
    expect(submitted.body.data.status).toBe('submitted');
    expect(submitted.body.data.title).toBe('演示工单');
    expect(submitted.body.data.config?.limits?.assetMaxUsesPerOrder).toBe(0);
    expect(submitted.body.data.config?.dedupe).toEqual({
      overlap: 'none',
      visual: false,
      visualLevel: 'none',
      voiceover: 'off',
    });
  });

  it('缺少 productId 时返回 422', async () => {
    await expect(
      call<MixcutOrderOut>('POST', '/mixcut/orders', { data: { cutCount: 1 } }),
    ).rejects.toMatchObject({ response: { status: 422 } });
  });
});

describe('混剪建单/预估 mock · 口播状态', () => {
  it('voiceover 非 off 时 estimate 返回全 0 演示状态，不伪造转写', async () => {
    const response = await call<MixcutEstimateOut>('POST', '/mixcut/orders/estimate', {
      data: {
        productId: 'demo_prod',
        cutCount: 1,
        previewSeed: 'voice-seed',
        config: {
          ...DEMO_CONFIG,
          dedupe: { overlap: 'none', visual: false, voiceover: 'strict' },
        },
      },
    });

    expect(response.body.data.voiceover).toMatchObject({
      enabled: true,
      total: 0,
      succeeded: 0,
      pending: 0,
      ready: false,
    });
  });
});

describe('混剪范围限制 mock · 只读', () => {
  it('返回当前运维全局成片上限，只含这一个字段', async () => {
    const response = await call<MixcutLimitsOut>('GET', '/mixcut/limits');

    expect(response.status).toBe(200);
    expect(response.body.data).toEqual({ cutMaxDurationSec: 90 });
  });
});


describe('混剪口播词表 mock · 只读', () => {
  it('返回错误形式→正确形式→备注，含「待确认」，重复调用一致', async () => {
    const first = await call<MixcutVoiceoverTermOut[]>(
      'GET',
      '/mixcut/voiceover-terms',
    );
    expect(first.status).toBe(200);
    expect(first.body.data.length).toBeGreaterThan(0);
    expect(
      first.body.data.every((item) => item.wrong && item.correct),
    ).toBe(true);
    expect(
      first.body.data.some((item) => (item.note ?? '').includes('待确认')),
    ).toBe(true);

    const again = await call<MixcutVoiceoverTermOut[]>(
      'GET',
      '/mixcut/voiceover-terms',
    );
    expect(again.body.data).toEqual(first.body.data);
  });
});

describe('混剪口播准备 mock · 结构与开关', () => {
  it('voiceover=off 返回 enabled=false，所有计数为 0；非 off 时 enabled=true 但仍不伪造转写', async () => {
    const off = await call<MixcutVoiceoverStatusOut>(
      'POST',
      '/mixcut/orders/voiceover-prepare',
      {
        data: {
          productId: 'demo_prod',
          config: { ...DEMO_CONFIG, dedupe: { overlap: 'none', voiceover: 'off' } },
        },
      },
    );
    expect(off.status).toBe(200);
    expect(off.body.data.enabled).toBe(false);
    expect(off.body.data.succeeded).toBe(0);
    expect(off.body.data.pending).toBe(0);

    const on = await call<MixcutVoiceoverStatusOut>(
      'POST',
      '/mixcut/orders/voiceover-prepare',
      {
        data: {
          productId: 'demo_prod',
          config: { ...DEMO_CONFIG, dedupe: { overlap: 'none', voiceover: 'strict' } },
        },
      },
    );
    expect(on.body.data.enabled).toBe(true);
    expect(on.body.data.succeeded).toBe(0);
    expect(on.body.data.pending).toBe(0);
    expect(on.body.data.enqueued).toBe(0);
    expect(on.body.data.failedAssetIds).toEqual([]);
  });
});

describe('混剪 mock · 已引用原片 id', () => {
  it('按精确产品+目录返回去重集合；不存在的位置返回 []/0', async () => {
    // 演示素材都在「未归属产品 + 未归档」，空串组合就是它们的位置
    const at = await call<MixcutReferencedIdsOut>(
      'GET',
      '/mixcut/referenced-library-ids',
      { params: { productId: '', folderId: '' } },
    );
    expect(at.status).toBe(200);
    expect(at.body.data.total).toBe(at.body.data.libraryAssetIds.length);
    expect(at.body.data.libraryAssetIds).toContain('demo_lib_1');
    expect(new Set(at.body.data.libraryAssetIds).size).toBe(
      at.body.data.libraryAssetIds.length,
    );

    const nowhere = await call<MixcutReferencedIdsOut>(
      'GET',
      '/mixcut/referenced-library-ids',
      { params: { productId: 'missing', folderId: 'missing' } },
    );
    expect(nowhere.body.data).toEqual({ libraryAssetIds: [], total: 0 });
  });
});


describe('混剪 mock · 任务/审片摘要', () => {
  it('summary 返回 phase/计数，phase 过滤不改变计数', async () => {
    const all = await call<MixcutTaskCenterPageOut>(
      'GET',
      '/mixcut/orders/summary',
      { params: { pageSize: 100 } },
    );
    expect(all.body.data.items).toHaveLength(5);
    expect(all.body.data.phaseCounts).toEqual({
      draft: 0,
      queued: 1,
      rendering: 1,
      pending_review: 1,
      rejected: 0,
      cancelled: 0,
      completed: 1,
      failed: 1,
    });

    const filtered = await call<MixcutTaskCenterPageOut>(
      'GET',
      '/mixcut/orders/summary',
      { params: { phase: 'pending_review' } },
    );
    expect(filtered.body.data.total).toBe(1);
    expect(filtered.body.data.items?.[0]?.phase).toBe('pending_review');
    // 计数跟随全部范围，不跟随当前过滤
    expect(filtered.body.data.phaseCounts?.queued).toBe(1);
  });

  it('review summary 只给渲染/排队/待审', async () => {
    const response = await call<MixcutOrderSummaryOut[]>(
      'GET',
      '/mixcut/review/orders/summary',
    );
    expect(response.body.data.map((item) => item.phase).sort()).toEqual([
      'pending_review',
      'queued',
      'rendering',
    ]);
  });
});


describe('混剪 mock · 渲染错误详情', () => {
  it('返回结构化的 code/message/stderrTail', async () => {
    const response = await call<MixcutRenderErrorOut>(
      'GET',
      '/mixcut/renders/demo_render_failed/error',
    );
    expect(response.status).toBe(200);
    expect(response.body.data.code).toBe('FFMPEG_FAILED');
    expect(response.body.data.stage).toBe('render');
    expect(response.body.data.exitCode).toBe(1);
    expect(response.body.data.stderrTail).toContain('Error');
  });
});
