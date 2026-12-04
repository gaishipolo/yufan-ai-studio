import type {
  MixcutAssetOut,
  MixcutCategoryOut,
  MixcutClassifyApplyOut,
  MixcutClassifyApplyResultOut,
  MixcutClassifySuggestionOut,
  MixcutClassifyTaskOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { HttpError, type MockContext, type MockRoute } from '@/mocks/kernel';

/* ---------------- 混剪 · AI 分类审核 ----------------
 *
 * 只覆盖「审核建议 → 应用」这一条演示链路：一条已完成的演示任务、演示素材与
 * 类别/标签词表。素材列表/产品墙不在本 mock 的范围内（混剪其余接口仍走真实后端）。
 *
 * 演示任务 id 固定为 `demo`：在浏览器控制台执行
 *   localStorage.setItem('mixcut.classify.recent-task', 'demo')
 * 后刷新素材库，点页头「最近分类任务」即可进入审核视图。
 */

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'demo_cat_front', name: '前段', sortOrder: 1, assetCount: 0 },
  { id: 'demo_cat_back', name: '后段', sortOrder: 2, assetCount: 0 },
];

const TAGS: MixcutTagOut[] = [
  { id: 'demo_tag_talk', name: '口播', categoryId: 'demo_cat_front', sortOrder: 1, assetCount: 0 },
  { id: 'demo_tag_show', name: '演示', categoryId: 'demo_cat_front', sortOrder: 2, assetCount: 0 },
  { id: 'demo_tag_street', name: '街拍', categoryId: 'demo_cat_back', sortOrder: 3, assetCount: 0 },
];

const ASSETS: Record<string, MixcutAssetOut> = {
  demo_ref_1: {
    id: 'demo_ref_1',
    libraryAssetId: 'demo_lib_1',
    name: '演示素材-前段.mp4',
    kind: 'video',
    durationSec: 12,
    categoryId: null,
    tagIds: [],
    valid: true,
    createdAt: '2026-12-04T00:00:00Z',
  },
  demo_ref_2: {
    id: 'demo_ref_2',
    libraryAssetId: 'demo_lib_2',
    name: '演示素材-待确认.mp4',
    kind: 'video',
    durationSec: 9,
    categoryId: null,
    tagIds: [],
    valid: true,
    createdAt: '2026-12-04T00:00:00Z',
  },
};

const DEMO_SUGGESTIONS: MixcutClassifySuggestionOut[] = [
  {
    id: 'demo_sug_1',
    assetId: 'demo_ref_1',
    libraryAssetId: 'demo_lib_1',
    position: 0,
    status: 'succeeded',
    categoryId: 'demo_cat_front',
    tagIds: ['demo_tag_talk'],
    confidence: 0.92,
    reason: '口播镜头，画面干净，适合作为前段。',
  },
  {
    id: 'demo_sug_2',
    assetId: 'demo_ref_2',
    libraryAssetId: 'demo_lib_2',
    position: 1,
    status: 'succeeded',
    categoryId: 'demo_cat_front',
    tagIds: ['demo_tag_show'],
    confidence: 0.61,
    reason: '展示动作，模型不确定是前段还是后段。',
  },
];

function task(status: string, suggestions: MixcutClassifySuggestionOut[]): MixcutClassifyTaskOut {
  return {
    id: 'demo',
    status,
    createdBy: 'mock',
    model: 'demo-video-model',
    promptVersion: 'v1',
    settings: {
      model: 'demo-video-model',
      temperature: 0.2,
      maxTokens: 1024,
      timeoutSec: 120,
      budgetSec: 180,
    },
    totalCount: suggestions.length,
    succeededCount: suggestions.filter(
      (item) => item.status === 'succeeded' || item.status === 'applied',
    ).length,
    failedCount: suggestions.filter((item) => item.status === 'failed').length,
    skippedCount: suggestions.filter((item) => item.status === 'skipped').length,
    createdAt: '2026-12-04T00:00:00Z',
    finishedAt: '2026-12-04T00:00:10Z',
    suggestions,
  };
}

/* 会话内可变：应用/取消后重新打开还能看到结果。 */
let status = 'completed';
const suggestions: MixcutClassifySuggestionOut[] = DEMO_SUGGESTIONS.map((item) => ({
  ...item,
  tagIds: [...(item.tagIds ?? [])],
}));

function currentTask(): MixcutClassifyTaskOut {
  return task(status, suggestions.map((item) => ({ ...item })));
}

function tagBelongsTo(tagId: string, categoryId: string): boolean {
  return TAGS.some((tag) => tag.id === tagId && tag.categoryId === categoryId);
}

export const routes: MockRoute[] = [
  {
    method: 'GET',
    pattern: /^\/mixcut\/taxonomy$/,
    handler: () => ({ categories: CATEGORIES, tags: TAGS, unclassified: 2 }),
  },
  {
    method: 'GET',
    // 只给审核视图按引用 id 取名称/缩略图；不要把 summary/bulk 这类固定段吞掉。
    pattern: /^\/mixcut\/assets\/(?!summary$|bulk$|copy$|move$)([^/]+)$/,
    handler: (ctx) => {
      const asset = ASSETS[ctx.path.split('/').pop() ?? ''];
      if (!asset) throw new HttpError(404, '素材不存在');
      return asset;
    },
  },
  {
    method: 'GET',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)$/,
    handler: () => currentTask(),
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)\/cancel$/,
    handler: () => {
      status = 'cancelled';
      return currentTask();
    },
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)\/apply$/,
    handler: (ctx: MockContext): MixcutClassifyApplyOut => {
      if (status === 'queued' || status === 'running') {
        throw new HttpError(422, '任务还没结束，请等这一批跑完再应用建议');
      }
      const items = Array.isArray(ctx.body.items) ? ctx.body.items : [];
      const results: MixcutClassifyApplyResultOut[] = [];
      for (const raw of items as Array<Record<string, unknown>>) {
        const suggestion = suggestions.find((item) => item.id === raw.suggestionId);
        if (!suggestion) {
          throw new HttpError(422, '建议不存在或不属于该分类任务');
        }
        const categoryId = typeof raw.categoryId === 'string' && raw.categoryId
          ? raw.categoryId
          : null;
        const tagIds = Array.isArray(raw.tagIds) ? raw.tagIds.map(String) : [];
        let reason = '';
        if (suggestion.status === 'applied') {
          reason = '这条建议已经应用过，未重复写入';
        } else if (suggestion.status === 'skipped') {
          reason = '这条建议已经跳过，未应用';
        } else if (suggestion.status !== 'succeeded') {
          reason = '这条素材还没有可应用的分类结果';
        } else if (!categoryId) {
          // 明确不采纳：定案为跳过，素材保持未分类
          suggestion.status = 'skipped';
          suggestion.error = '没有选择类别，素材保持未分类';
          reason = suggestion.error;
        } else if (!CATEGORIES.some((category) => category.id === categoryId)) {
          reason = '类别不存在，可能已被删除，未应用';
        } else if (tagIds.some((tagId) => !tagBelongsTo(tagId, categoryId))) {
          reason = '标签不属于所选类别，未应用';
        } else {
          suggestion.status = 'applied';
          suggestion.appliedCategoryId = categoryId;
          suggestion.appliedTagIds = tagIds;
          suggestion.appliedBy = 'mock';
          suggestion.appliedAt = new Date().toISOString();
          suggestion.error = '';
        }
        results.push({
          suggestionId: suggestion.id,
          assetId: suggestion.assetId,
          status: suggestion.status === 'applied' ? 'applied' : 'skipped',
          categoryId: suggestion.appliedCategoryId ?? null,
          tagIds: suggestion.appliedTagIds ?? [],
          reason,
        });
      }
      return {
        applied: results.filter((item) => item.status === 'applied').length,
        skipped: results.filter((item) => item.status === 'skipped').length,
        results,
        task: currentTask(),
      };
    },
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)\/suggestions\/([^/]+)\/retry$/,
    handler: (ctx) => {
      const suggestionId = ctx.path.split('/').slice(-2)[0];
      const suggestion = suggestions.find((item) => item.id === suggestionId);
      if (!suggestion) throw new HttpError(422, '这条建议不存在或不属于该分类任务');
      // mock 里没有后台 worker：直接把这条标成成功，演示不必等轮询。
      suggestion.status = 'succeeded';
      suggestion.error = '';
      status = 'completed';
      return currentTask();
    },
  },
];
