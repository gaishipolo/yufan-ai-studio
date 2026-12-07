import type { MockRoute } from '../kernel';
import type { TemplateCaseOut } from '@/shared/api/schema';
import { templateSpecByKey } from './templates.mock';

/* ------------------------------------------------------------------
 * 模板案例（/template-cases）的 mock
 *
 * 案例 = **一份模板配置的快照**（不是一条素材）。公共案例库里别人发布的
 * 案例可以直接复用成新模板，所以这个列表在 mock 下必须能读出来 ——
 * 否则模板封装页的「案例库」那一档整页是 501，演示不出「从案例复用」这条线。
 *
 * 三档口径与后端一致：library 只给已发布、mine 给本人全部、trash 给软删的。
 * ------------------------------------------------------------------ */

const NOW = '2026-12-01T00:00:00Z';
const ME = 'u_001';

let caseSeq = 0;

function makeCase(overrides: Partial<TemplateCaseOut> = {}): TemplateCaseOut {
  caseSeq += 1;
  const spec = templateSpecByKey('chaoshi');
  const draft = spec?.draft;
  return {
    id: `case-${caseSeq}`,
    name: '超市抢购 · 标准版',
    description: '手持跟拍的人群抢购，暖色顶光',
    category: '电商',
    status: 'published',
    specId: spec?.id ?? 'spec-chaoshi',
    specKey: spec?.key ?? 'chaoshi',
    specName: spec?.name ?? '超市抢购',
    specVersion: spec?.currentVersion ?? 1,
    sourceMissing: false,
    /* 快照 = 模板的当前草稿：复用时槽位/提示词/模型原样带过去。 */
    config: draft ? {...draft} : undefined,
    ownerId: ME,
    ownerName: '老大',
    publishedAt: NOW,
    offlineAt: null,
    createdAt: NOW,
    updatedAt: NOW,
    ...overrides,
  };
}

/** 已发布一份、已下架一份 —— 案例库那三档（公共 / 我的 / 回收站）都要有东西。 */
const CASES: TemplateCaseOut[] = [
  makeCase(),
  makeCase({
    id: 'case-offline',
    name: '超市抢购 · 旧版',
    description: '下架的旧版本，只在「我的」里看得见',
    status: 'offline',
    offlineAt: NOW,
  }),
];

/** 软删：进回收站，不从数组里真删（回收站那一档要读得到）。 */
const TRASHED = new Set<string>();

function visibleCases(scope: string): TemplateCaseOut[] {
  if (scope === 'trash') return CASES.filter(item => TRASHED.has(item.id));
  if (scope === 'mine') return CASES.filter(item => item.ownerId === ME);
  /* library：公共案例库只给已发布的。 */
  return CASES.filter(item => item.status === 'published' && !TRASHED.has(item.id));
}

function caseOf(id: string): TemplateCaseOut {
  const item = CASES.find(row => row.id === id);
  if (!item) throw new Error('案例不存在');
  return item;
}

export const routes: MockRoute[] = [
  {
    method: 'GET',
    pattern: /^\/template-cases$/,
    handler: (ctx) => {
      const scope = String(ctx.params.scope ?? 'library');
      const keyword = String(ctx.params.keyword ?? '').trim();
      const category = String(ctx.params.category ?? '').trim();
      let items = visibleCases(scope);
      if (keyword) items = items.filter(item => item.name.includes(keyword));
      if (category) items = items.filter(item => item.category === category);
      const status = String(ctx.params.status ?? '');
      if (status) items = items.filter(item => item.status === status);
      return {
        items,
        total: items.length,
        categories: [...new Set(CASES.map(item => item.category))],
      };
    },
  },
  {
    method: 'GET',
    pattern: /^\/template-cases\/([^/]+)$/,
    handler: (ctx) => caseOf(ctx.path.split('/')[2] ?? ''),
  },
  {
    method: 'POST',
    pattern: /^\/template-cases$/,
    handler: (ctx) => {
      const body = (ctx.body ?? {}) as {
        specKey?: string;
        name?: string;
        description?: string;
        category?: string;
      };
      const spec = templateSpecByKey(String(body.specKey ?? ''));
      if (!spec) throw new Error('模板不存在');
      const item = makeCase({
        name: String(body.name ?? spec.name),
        description: String(body.description ?? spec.description ?? ''),
        category: String(body.category ?? '通用'),
        specId: spec.id,
        specKey: spec.key,
        specName: spec.name,
        specVersion: spec.currentVersion || 1,
        config: spec.draft ? {...spec.draft} : undefined,
      });
      CASES.unshift(item);
      return item;
    },
  },
  {
    method: 'PATCH',
    pattern: /^\/template-cases\/([^/]+)$/,
    handler: (ctx) => {
      const item = caseOf(ctx.path.split('/')[2] ?? '');
      const body = (ctx.body ?? {}) as {
        name?: string;
        description?: string;
        category?: string;
      };
      if (body.name !== undefined) item.name = String(body.name);
      if (body.description !== undefined) item.description = String(body.description);
      if (body.category !== undefined) item.category = String(body.category);
      item.updatedAt = NOW;
      return item;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-cases\/([^/]+)\/offline$/,
    handler: (ctx) => {
      const item = caseOf(ctx.path.split('/')[2] ?? '');
      item.status = 'offline';
      item.offlineAt = NOW;
      item.updatedAt = NOW;
      return item;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-cases\/([^/]+)\/online$/,
    handler: (ctx) => {
      const item = caseOf(ctx.path.split('/')[2] ?? '');
      item.status = 'published';
      item.offlineAt = null;
      item.updatedAt = NOW;
      return item;
    },
  },
  {
    method: 'POST',
    pattern: /^\/template-cases\/([^/]+)\/restore$/,
    handler: (ctx) => {
      const item = caseOf(ctx.path.split('/')[2] ?? '');
      TRASHED.delete(item.id);
      item.updatedAt = NOW;
      return item;
    },
  },
  {
    method: 'DELETE',
    pattern: /^\/template-cases\/([^/]+)$/,
    handler: (ctx) => {
      const item = caseOf(ctx.path.split('/')[2] ?? '');
      TRASHED.add(item.id);
      item.updatedAt = NOW;
      return item;
    },
  },
];
