import type { MockRoute } from '../kernel';
import type {
  SpecCompileOut,
  TagOut,
  TemplateSpecIn,
  TemplateSpecOut,
} from '@/shared/api/schema';

/* ------------------------------------------------------------------
 * 模板规格（/template-specs）的 mock
 *
 * 以前 templates 模块没有 mock：模板库与模板封装在 mock 模式下整页报
 * 「连接不上服务」，把排查方向指向了后端进程 —— 其实只是缺一份假数据。
 *
 * 这里给两份模板（一份已发布、一份测试中），覆盖两个页面会用到的读写路径。
 * 真实后端下这些接口由 api/src/modules/template_pack 提供。
 * ------------------------------------------------------------------ */

const NOW = '2026-12-01T00:00:00Z';

const SLOTS = [
  {
    key: 'Main',
    type: 'image' as const,
    binding: 'user' as const,
    refMode: 'mixed' as const,
    label: '主角参考图',
    minCount: 1,
    maxCount: 3,
    position: 1,
  },
  {
    key: 'Copy',
    type: 'text' as const,
    binding: 'user' as const,
    label: '台词',
    emptyText: '（没写台词时留空）',
    position: 2,
  },
];

function makeSpec(overrides: Partial<TemplateSpecOut> = {}): TemplateSpecOut {
  const draft: TemplateSpecIn = {
    key: 'chaoshi',
    name: '超市抢购',
    description: '手持跟拍的人群抢购，暖色顶光',
    model: 'seedance-2.5',
    prompt: '超市抢购场景，手持镜头跟拍，人群涌动，暖色顶光，电影感浅景深，15 秒',
    randomPrompt: '同一场景，镜头更慢，人群更密，货架前排涌动',
    slots: SLOTS,
    groups: [],
    params: { durationSec: 5, aspectRatio: '9:16' },
  };

  return {
    id: 'spec-chaoshi',
    key: 'chaoshi',
    name: '超市抢购',
    description: '手持跟拍的人群抢购，暖色顶光',
    ownerId: 'u_001',
    ownerName: '老大',
    status: 'published',
    revision: 3,
    fingerprint: 'fp-chaoshi',
    currentVersion: 2,
    publishedAt: '2026-11-20T00:00:00Z',
    disabledAt: null,
    deletedAt: null,
    createdAt: '2026-11-10T00:00:00Z',
    updatedAt: '2026-11-20T00:00:00Z',
    draft,
    demoAssetId: null,
    tagIds: ['tag-product'],
    usageCount: 12,
    latest: {
      version: 2,
      model: draft.model,
      params: draft.params ?? {},
      prompt: draft.prompt,
      randomPrompt: draft.randomPrompt,
      slots: SLOTS,
      groups: [],
      fingerprint: 'fp-chaoshi',
      publishedBy: 'u_001',
      publishedAt: '2026-11-20T00:00:00Z',
    },
    ...overrides,
  };
}

const TESTING = makeSpec({
  id: 'spec-techan',
  key: 'techan',
  name: '产品特写',
  description: '静物特写，浅景深',
  status: 'testing',
  revision: 1,
  fingerprint: 'fp-techan',
  currentVersion: 0,
  publishedAt: null,
  usageCount: 0,
  tagIds: [],
  latest: null,
  draft: {
    key: 'techan',
    name: '产品特写',
    description: '静物特写，浅景深',
    model: 'seedance-2.5',
    prompt: '产品静物特写，慢推，浅景深，冷调打光',
    slots: SLOTS,
    groups: [],
    params: { durationSec: 5, aspectRatio: '9:16' },
  },
});

/** 内存态：写操作改这里，列表与详情都从这里读 */
const specs: TemplateSpecOut[] = [makeSpec(), TESTING];

const TAGS: TagOut[] = [
  { id: 'tag-product', name: '产品', depth: 1, specCount: 1 },
  { id: 'tag-3030', name: '3030', parentId: 'tag-product', parentName: '产品', depth: 2, specCount: 1 },
  { id: 'tag-role', name: '角色', depth: 1, specCount: 0 },
];

function list(status?: string, keyword?: string): TemplateSpecOut[] {
  let items = specs.filter((spec) => !spec.deletedAt);
  if (status === 'published') items = items.filter((spec) => spec.status === 'published');
  if (status === 'testing') items = items.filter((spec) => spec.status === 'testing');
  if (keyword) {
    const word = keyword.trim();
    items = items.filter((spec) =>
      [spec.name, spec.key, spec.description].some((field) => field.includes(word)),
    );
  }
  return items;
}

function findSpec(key: string): TemplateSpecOut | undefined {
  return specs.find((spec) => spec.key === key);
}

/** 路径里的模板 key：`/template-specs/<key>[/<action>]` 的第 3 段。
 *  `ctx.params` 只是 query 参数，拿不到路径参数。 */
function specKey(ctx: { path: string }): string {
  return ctx.path.split('/')[2] ?? '';
}

export const routes: MockRoute[] = [
  /* —— 读 —— */
  {
    method: 'GET',
    pattern: /^\/template-specs\/published$/,
    handler: (ctx) => {
      const items = list(String(ctx.params.status ?? ''), ctx.params.keyword as string | undefined);
      return { items, total: items.length };
    },
  },
  {
    method: 'GET',
    pattern: /^\/template-specs\/limits$/,
    handler: () => ({
      promptMax: 20000,
      promptExecutionLimit: 7000,
      imagePromptExecutionLimit: 4000,
    }),
  },
  {
    method: 'GET',
    pattern: /^\/template-specs\/tags$/,
    handler: () => TAGS,
  },
  {
    method: 'GET',
    pattern: /^\/template-specs\/trash$/,
    handler: () => ({ items: [], total: 0 }),
  },
  {
    method: 'GET',
    pattern: /^\/template-specs\/([^/]+)\/estimated-cost\/models$/,
    handler: () => ({
      models: [{ model: 'seedance-2.5', amountFen: 120, samples: 8, scope: 'model', convertedShare: 0 }],
      windowDays: 30,
    }),
  },
  {
    method: 'GET',
    pattern: /^\/template-specs\/([^/]+)\/estimated-cost$/,
    handler: () => ({
      amountFen: 120,
      samples: 8,
      scope: 'model',
      convertedShare: 0,
      windowDays: 30,
    }),
  },
  {
    method: 'GET',
    pattern: /^\/template-specs\/([^/]+)$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      return spec;
    },
  },
  {
    method: 'GET',
    pattern: /^\/template-specs$/,
    handler: (ctx) => {
      const items = list(undefined, ctx.params.keyword as string | undefined);
      return { items, total: items.length };
    },
  },

  /* —— 写 —— */
  {
    method: 'POST',
    pattern: /^\/template-specs\/validate$/,
    handler: () => ({ valid: true, fingerprint: 'fp-chaoshi' }),
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/([^/]+)\/compile$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      const draft = spec.draft;
      const compiled: SpecCompileOut = {
        version: spec.currentVersion || 1,
        model: draft?.model ?? 'seedance-2.5',
        prompt: draft?.prompt ?? '',
        params: draft?.params ?? {},
        slots: (draft?.slots ?? []).map((slot) => ({
          key: slot.key,
          tokens: slot.type === 'text' ? [slot.filledText ?? slot.emptyText ?? ''] : [],
          assetIds: [],
        })),
      };
      return compiled;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/([^/]+)\/publish$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      spec.status = 'published';
      spec.currentVersion += 1;
      spec.publishedAt = NOW;
      return { version: spec.currentVersion, spec };
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/([^/]+)\/publish-test$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      spec.status = 'testing';
      return { version: spec.currentVersion || 1, spec };
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/([^/]+)\/disable$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      spec.status = 'disabled';
      return spec;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/([^/]+)\/withdraw$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      spec.status = 'testing';
      return spec;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/([^/]+)\/restore$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      spec.deletedAt = null;
      return spec;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-specs$/,
    handler: (ctx) => {
      const draft = ctx.body as unknown as TemplateSpecIn;
      const existing = findSpec(draft.key);
      if (existing) {
        existing.draft = draft;
        existing.name = draft.name;
        existing.revision += 1;
        existing.updatedAt = NOW;
        return existing;
      }
      const created = makeSpec({
        id: `spec-${draft.key}`,
        key: draft.key,
        name: draft.name,
        description: draft.description ?? '',
        status: 'draft',
        revision: 1,
        currentVersion: 0,
        publishedAt: null,
        usageCount: 0,
        tagIds: [],
        latest: null,
        draft,
        createdAt: NOW,
        updatedAt: NOW,
      });
      specs.unshift(created);
      return created;
    },
  },
  {
    method: 'PATCH',
    pattern: /^\/template-specs\/([^/]+)\/tags$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      const tagIds = Array.isArray(ctx.body.tagIds) ? ctx.body.tagIds.map(String) : [];
      spec.tagIds = tagIds;
      return spec;
    },
  },
  {
    method: 'DELETE',
    pattern: /^\/template-specs\/([^/]+)$/,
    handler: (ctx) => {
      const spec = findSpec(specKey(ctx));
      if (!spec) throw new Error('模板不存在');
      spec.deletedAt = NOW;
      return spec;
    },
  },
];
