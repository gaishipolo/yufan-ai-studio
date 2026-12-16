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
    firstPublishedAt: '2026-11-20T00:00:00Z',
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
  firstPublishedAt: null,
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

let TAGS: TagOut[] = [
  { id: 'tag-product', name: '产品', depth: 1, specCount: 1 },
  { id: 'tag-3030', name: '3030', parentId: 'tag-product', parentName: '产品', depth: 2, specCount: 1 },
  { id: 'tag-role', name: '角色', depth: 1, specCount: 0 },
];


/* ------------------------------------------------------------------
   词表 CRUD（模板标签）
   ------------------------------------------------------------------
   后端是 TagService：两级（parentId 空 = 一级维度）、同名冲突、
   删父提子、删词表顺手清模板身上挂的 id。mock 只实现界面用得到的那几条，
   但**状态是真的**：改了词表，卡片上的标签跟着变。
   ------------------------------------------------------------------ */

let tagSeq = 100;

function tagOf(id: string): TagOut {
  const tag = TAGS.find(item => item.id === id);
  if (!tag) throw new Error('标签不存在');
  return tag;
}

/** 计数口径与后端一致：一条标签的数字 = 挂了它自己**或它下级**的模板数。 */
function recountTags() {
  for (const tag of TAGS) {
    const ids = [tag.id, ...TAGS.filter(item => item.parentId === tag.id).map(item => item.id)];
    tag.specCount = specs.filter(
      spec => !spec.deletedAt && (spec.tagIds ?? []).some(id => ids.includes(id)),
    ).length;
  }
}

function makeTag(name: string, parentId?: string): TagOut {
  tagSeq += 1;
  const parent = parentId ? tagOf(parentId) : undefined;
  return {
    id: `tag-${tagSeq}`,
    name,
    parentId: parent?.id ?? null,
    parentName: parent?.name ?? null,
    depth: parent ? 2 : 1,
    specCount: 0,
  };
}

interface SpecListFilters {
  sort?: string;
  dateField?: string;
  dateFrom?: string;
  dateTo?: string;
}

function list(
  status?: string,
  keyword?: string,
  filters: SpecListFilters = {},
): TemplateSpecOut[] {
  let items = specs.filter((spec) => !spec.deletedAt);
  if (status === 'published') items = items.filter((spec) => spec.status === 'published');
  if (status === 'testing') items = items.filter((spec) => spec.status === 'testing');
  if (keyword) {
    const word = keyword.trim();
    items = items.filter((spec) =>
      [spec.name, spec.key, spec.description].some((field) => field.includes(word)),
    );
  }

  const dateField =
    filters.dateField === 'firstPublishedAt' ? 'firstPublishedAt' : 'updatedAt';
  const from = filters.dateFrom ? new Date(filters.dateFrom).getTime() : null;
  const to = filters.dateTo ? new Date(filters.dateTo).getTime() : null;
  if (from !== null || to !== null) {
    items = items.filter((spec) => {
      const raw = spec[dateField];
      // firstPublishedAt 为 null（从未公开发布）时按日期筛选直接排除。
      if (!raw) return false;
      const value = new Date(raw).getTime();
      if (Number.isNaN(value)) return false;
      if (from !== null && !(value >= from)) return false;
      if (to !== null && !(value < to)) return false;
      return true;
    });
  }

  const sort = filters.sort ?? '-updatedAt';
  if (sort === 'updatedAt' || sort === '-updatedAt') {
    const direction = sort === 'updatedAt' ? 1 : -1;
    items = [...items].sort((a, b) => {
      const diff = new Date(a.updatedAt).getTime() - new Date(b.updatedAt).getTime();
      if (diff !== 0) return diff * direction;
      return a.id.localeCompare(b.id);
    });
  } else if (sort === 'firstPublishedAt' || sort === '-firstPublishedAt') {
    const direction = sort === 'firstPublishedAt' ? 1 : -1;
    items = [...items].sort((a, b) => {
      const av = a.firstPublishedAt ?? null;
      const bv = b.firstPublishedAt ?? null;
      // 空值永远排在最后（升序、降序一致）。
      if (av === null && bv === null) return a.id.localeCompare(b.id);
      if (av === null) return 1;
      if (bv === null) return -1;
      const diff = new Date(av).getTime() - new Date(bv).getTime();
      if (diff !== 0) return diff * direction;
      return a.id.localeCompare(b.id);
    });
  }
  return items;
}

function findSpec(key: string): TemplateSpecOut | undefined {
  return specs.find((spec) => spec.key === key);
}
/**
 * 案例库要拿模板的**当前草稿**做快照，模板数据只存在这一份里。
 * 所以查找函数从这里导出，不在案例 mock 里另抄一份模板（抄的那份迟早漂移）。
 */
export function templateSpecByKey(key: string): TemplateSpecOut | undefined {
  return findSpec(key);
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
      const items = list(String(ctx.params.status ?? ''), ctx.params.keyword as string | undefined, {
        sort: ctx.params.sort as string | undefined,
        dateField: ctx.params.dateField as string | undefined,
        dateFrom: ctx.params.dateFrom as string | undefined,
        dateTo: ctx.params.dateTo as string | undefined,
      });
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
      spec.firstPublishedAt = spec.firstPublishedAt ?? NOW;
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
        firstPublishedAt: null,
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
  {
    method: 'POST',
    pattern: /^\/template-specs\/tags$/,
    handler: (ctx) => {
      const body = (ctx.body ?? {}) as {name?: string; parentId?: string | null};
      const name = String(body.name ?? '').trim();
      if (!name) throw new Error('标签名不能为空');
      const tag = makeTag(name, body.parentId ? String(body.parentId) : undefined);
      TAGS.push(tag);
      recountTags();
      return tag;
    },
  },
  {
    method: 'PATCH',
    pattern: /^\/template-specs\/tags\/([^/]+)$/,
    handler: (ctx) => {
      const tag = tagOf(ctx.path.split('/')[3] ?? '');
      const body = (ctx.body ?? {}) as {name?: string};
      const name = String(body.name ?? '').trim();
      if (!name) throw new Error('标签名不能为空');
      tag.name = name;
      recountTags();
      return tag;
    },
  },
  {
    method: 'PATCH',
    pattern: /^\/template-specs\/tags\/([^/]+)\/parent$/,
    handler: (ctx) => {
      const tag = tagOf(ctx.path.split('/')[3] ?? '');
      const body = (ctx.body ?? {}) as {parentId?: string | null};
      const parent = body.parentId ? tagOf(String(body.parentId)) : undefined;
      tag.parentId = parent?.id ?? null;
      tag.parentName = parent?.name ?? null;
      tag.depth = parent ? 2 : 1;
      recountTags();
      return tag;
    },
  },
  {
    method: 'DELETE',
    pattern: /^\/template-specs\/tags\/([^/]+)$/,
    handler: (ctx) => {
      const id = ctx.path.split('/')[3] ?? '';
      tagOf(id);
      /* 删父提子：下级变一级（id 不变，仍能打在模板上）。 */
      TAGS = TAGS.filter(item => item.id !== id && item.parentId !== id);
      /* 模板身上挂的这个 id 一并清掉（与后端同口径）。 */
      for (const spec of specs) {
        if ((spec.tagIds ?? []).includes(id)) {
          spec.tagIds = (spec.tagIds ?? []).filter(tagId => tagId !== id);
        }
      }
      recountTags();
      return null;
    },
  },

];
