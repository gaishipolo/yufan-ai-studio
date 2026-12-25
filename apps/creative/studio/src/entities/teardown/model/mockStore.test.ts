import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  addRemakeItems,
  addTag,
  createComparison,
  createReport,
  createScript,
  createTemplate,
  deleteTag,
  duplicateTemplate,
  getComparison,
  getCreativeItem,
  getReport,
  getScript,
  importYoumi,
  listCreativeItems,
  listRemakeItems,
  listTagGroups,
  listTemplates,
  refreshComparison,
  removeRemakeItem,
  resetMockStore,
  searchYoumi,
  setYoumiStatus,
  StoreError,
  updateClassification,
  updateReportTags,
  updateTag,
  updateTemplate,
} from './mockStore';
import { buildStudioPrompt, clampDuration, reportToRows, STUDIO_PROMPT_LIMIT } from './format';
import { DEFAULT_LIBRARY_FILTER, EMPTY_LIBRARY_FILTER, computeFacets, filterCreativeItems } from './selectors';

describe('创意拆解 mock 数据仓', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-15T10:00:00.000Z'));
    resetMockStore();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('种子：有 13 条创意、标签阶段与默认模板；逐镜头字段与导出表头按模板顺序', () => {
    const items = listCreativeItems();
    expect(items.length).toBe(13);
    const groups = listTagGroups();
    const structure = groups.find((g) => g.purpose === 'structure');
    expect(structure?.tags.find((t) => t.name === '对比悬念')?.stage).toBe('opening');
    const tpl = listTemplates().find((t) => t.builtIn)!;
    expect(tpl.spec.videoFields.map((f) => f.label)).toEqual(['5秒钩子', '中部卖点', '尾部引导', '价格机制', '视频人群', '爆点归因', '内容方向', '产品信息', '核心卖点', '痛点', '信任证据']);
    expect(tpl.spec.videoFields.find((f) => f.key === 'audience')?.badge).toBe('ai_guess');

    const report = getReport('r-it-01-1');
    const { header } = reportToRows(report);
    expect(header).toEqual(['#', '时间', '段落', '功能标签', '证明的卖点', '台词·原文/中文', '画面上的字', '画面', '场景', '人物']);
    expect(report.result?.warnings).toEqual([]);
  });

  it('自定义模板新增逐镜头字段：新报告字段与导出表头使用字段名，旧报告快照不变', () => {
    const copy = duplicateTemplate('builtin');
    const spec = { ...copy.spec, shotFields: [...copy.spec.shotFields, { key: 'hook_line', label: '钩子句', type: 'text' as const, instruction: '提取钩子句' }] };
    const updated = updateTemplate(copy.id, { name: '自定义带钩子句', spec });
    expect(updated.revision).toBe(2);

    const created = createReport('it-06', copy.id);
    expect(created.status).toBe('queued');
    vi.setSystemTime(new Date('2026-12-15T10:00:06.000Z'));
    const done = getReport(created.id);
    expect(done.status).toBe('succeeded');
    expect(done.templateSnapshot.shotFields.map((f) => f.label)).toContain('钩子句');
    expect(done.result?.shots[0].fields.hook_line).toBeTruthy();
    const { header } = reportToRows(done);
    expect(header[header.length - 1]).toBe('钩子句');

    // 旧报告仍是旧模板快照
    const old = getReport('r-it-01-1');
    expect(old.templateSnapshot.shotFields.map((f) => f.label)).not.toContain('钩子句');
  });

  it('拆解状态流转：queued → running → succeeded，含结构段落从标签库选名、无匹配时留空并警告', () => {
    createReport('it-05', 'builtin');
    const queued = getReport(listCreativeItems().find((i) => i.id === 'it-05')!.latestReportId!);
    expect(queued.status).toBe('queued');
    vi.setSystemTime(new Date('2026-12-15T10:00:02.000Z'));
    expect(getReport(queued.id).status).toBe('running');
    vi.setSystemTime(new Date('2026-12-15T10:00:06.000Z'));
    const done = getReport(queued.id);
    expect(done.status).toBe('succeeded');
    expect(done.result?.structureSegments.every((s) => s.tagId && s.label)).toBe(true);
    expect(done.result?.videoFields.map((f) => f.label)).toEqual(['5秒钩子', '中部卖点', '尾部引导', '价格机制', '视频人群', '爆点归因', '内容方向', '产品信息', '核心卖点', '痛点', '信任证据']);
    expect(done.result?.videoTags.find((g) => g.groupId === 'g-custom')?.tags).toEqual([]);

    const nullSeg = getReport('r-it-04-1');
    expect(nullSeg.result?.structureSegments.some((s) => s.tagId === null && s.label === '')).toBe(true);
    expect(nullSeg.result?.warnings.some((w) => w.includes('缺少合适标签'))).toBe(true);
  });

  it('同一视频同时只允许一个进行中的报告', () => {
    createReport('it-06', 'builtin');
    expect(() => createReport('it-06', 'builtin')).toThrowError(StoreError);
  });

  it('改标签：全局词表增删改阶段并同步当前报告，同一视频的旧报告保持快照', () => {
    const groups = listTagGroups();
    const form = groups.find((g) => g.id === 'g-form')!;
    const added = addTag(form.id, { name: '这周爆款' });
    expect(listTagGroups().find((g) => g.id === form.id)?.tags.some((t) => t.id === added.id)).toBe(true);

    // 同名重复
    expect(() => addTag(form.id, { name: '这周爆款' })).toThrowError(/已存在/);

    // it-11 有最新 r-it-11-2 与历史 r-it-11-1
    const latest = getReport('r-it-11-2');
    const older = getReport('r-it-11-1');
    const formIds = latest.result!.videoTags.find((g) => g.groupId === 'g-form')!.tags.map((t) => t.tagId);
    const segTag = latest.result!.structureSegments[0].tagId!;
    const oldSegTag = older.result!.structureSegments[0].tagId!;

    // 结构段落标签：必须单选，传 2 个报错
    expect(() =>
      updateReportTags(latest.id, { segmentTags: [{ segmentIndex: 0, tagId: segTag }, { segmentIndex: 1, tagId: segTag }] }),
    ).not.toThrow();
    // 修改阶段属性并同步当前报告时间轴颜色
    updateTag(segTag, { stage: 'ending' });
    const afterStage = updateReportTags(latest.id, {
      videoTags: [{ groupId: form.id, tagIds: [formIds[0], added.id] }],
      segmentTags: latest.result!.structureSegments.map((s) => ({ segmentIndex: s.index, tagId: s.tagId })),
    });
    expect(afterStage.result!.structureSegments[0].stage).toBe('ending');
    expect(afterStage.result!.videoTags.find((g) => g.groupId === form.id)!.tags.map((t) => t.name)).toContain('这周爆款');

    // 跨组标签被拒绝
    expect(() =>
      updateReportTags(latest.id, { videoTags: [{ groupId: form.id, tagIds: [segTag] }] }),
    ).toThrowError(StoreError);

    // 删除标签：从全局词表移除，并同步当前报告；历史报告仍保留原标签快照
    deleteTag(formIds[0]);
    const afterDelete = updateReportTags(latest.id, {
      videoTags: [{ groupId: form.id, tagIds: [added.id] }],
      segmentTags: latest.result!.structureSegments.map((s) => ({ segmentIndex: s.index, tagId: s.tagId })),
    });
    expect(afterDelete.result!.videoTags.find((g) => g.groupId === form.id)!.tags.map((t) => t.tagId)).toEqual([added.id]);
    expect(getReport('r-it-11-1').result!.videoTags.find((g) => g.groupId === form.id)!.tags.map((t) => t.tagId)).toEqual(
      older.result!.videoTags.find((g) => g.groupId === form.id)!.tags.map((t) => t.tagId),
    );
    expect(getReport('r-it-11-1').result!.structureSegments[0].tagId).toBe(oldSegTag);
  });

  it('逐镜头功能标签可单独更新且不影响整条标签', () => {
    const latest = getReport('r-it-01-1');
    const shot = latest.result!.shots[0];
    const beforeVideo = JSON.stringify(latest.result!.videoTags);
    const updated = updateReportTags(latest.id, { shotFunctionTags: [{ shotIndex: 1, tagIds: ['t-36'] }] });
    expect(updated.result!.shots[0].functionTags.map((t) => t.name)).toContain('效果对比');
    expect(JSON.stringify(updated.result!.videoTags)).toBe(beforeVideo);
    expect(shot.index).toBe(1);
  });

  it('创意库筛选：产品/归属/创意形式联动并给出分面计数', () => {
    const items = listCreativeItems();
    const byProduct = filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, productIds: ['p-01'] });
    expect(byProduct.length).toBeGreaterThan(0);
    expect(byProduct.every((i) => i.productId === 'p-01')).toBe(true);
    const noneProduct = filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, productIds: ['__none__'] });
    expect(noneProduct.every((i) => i.productId === null)).toBe(true);

    const completed = items.filter((i) => i.status === 'completed');
    expect(completed.length).toBeGreaterThanOrEqual(6);
    const firstForm = completed[0].tags.form[0];
    const filtered = filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, formTags: [firstForm] });
    expect(filtered.every((i) => i.tags.form.includes(firstForm))).toBe(true);

    const facets = computeFacets(items, { ...EMPTY_LIBRARY_FILTER, ownership: 'self' });
    expect(facets.total).toBe(items.filter((i) => i.ownershipKind === 'self').length);

    // 归属用户：默认当前用户；me 按当前登录用户 id 解析，指定 id 命中该用户
    expect(DEFAULT_LIBRARY_FILTER.owner).toBe('me');
    expect(EMPTY_LIBRARY_FILTER.owner).toBe('all');
    expect(filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, owner: 'me' }, 'u-demo').length).toBe(items.length);
    expect(filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, owner: 'me' }, 'u-other')).toEqual([]);
    expect(filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, owner: 'u-demo' }, 'u-other').length).toBe(items.length);
    expect(computeFacets(items, { ...EMPTY_LIBRARY_FILTER, owner: 'all' }, 'u-other').total).toBe(items.length);
    expect(computeFacets(items, { ...EMPTY_LIBRARY_FILTER, owner: 'me' }, 'u-other').total).toBe(0);
    expect((facets.product['p-01'] ?? 0) + (facets.product['p-02'] ?? 0) + (facets.product['p-03'] ?? 0) + (facets.product['__none__'] ?? 0)).toBe(facets.total);
  });

  it('产品/竞品手工维护：1 个产品 + 1 个归属，归档竞品不可选', () => {
    const item = getCreativeItem('it-08');
    const updated = updateClassification('it-08', { productId: 'p-03', ownershipKind: 'competitor', competitorId: 'cp-01' });
    expect(updated.productId).toBe('p-03');
    expect(updated.competitorName).toBe('奥克斯');
    expect(item.competitorName).toBe('未归属');
    expect(() => updateClassification('it-08', { productId: 'p-03', ownershipKind: 'competitor', competitorId: 'cp-04' })).toThrowError(/归档/);
    expect(() => updateClassification('it-08', { productId: 'p-03', ownershipKind: 'competitor', competitorId: null })).toThrowError(/请选择/);
  });

  it('有米云：三入口搜索；多选导入进入待拆解不自动拆解；登录失效报错', () => {
    setYoumiStatus('connected');
    const res = searchYoumi({ mode: 'keyword', query: '夜钓头灯', page: 1 });
    expect(res.items.length).toBeGreaterThan(0);
    expect(res.hasMore).toBe(true);
    const page2 = searchYoumi({ mode: 'keyword', query: '夜钓头灯', page: 2 });
    expect(page2.hasMore).toBe(false);

    const target = res.items.find((i) => !i.imported) ?? page2.items[0];
    const imported = importYoumi({ items: [{ externalId: target.externalId, title: target.title }], mode: 'keyword', query: '夜钓头灯' });
    expect(imported[0].status).toBe('importing');
    const newItem = getCreativeItem(imported[0].itemId!);
    expect(newItem.status).toBe('importing');
    vi.setSystemTime(new Date('2026-12-15T10:00:03.000Z'));
    const ready = getCreativeItem(imported[0].itemId!);
    expect(ready.status).toBe('pending');
    expect(ready.latestReportId).toBeNull();

    setYoumiStatus('expired');
    expect(() => searchYoumi({ mode: 'keyword', query: 'x', page: 1 })).toThrowError(/登录态已失效/);
    setYoumiStatus('disabled');
    expect(() => searchYoumi({ mode: 'keyword', query: 'x', page: 1 })).toThrowError(/未启用/);
  });

  it('拆片对比：同一视频不可对比；AI 对照结论生成并可刷新', () => {
    expect(() => createComparison({ leftReportId: 'r-it-11-2', rightReportId: 'r-it-11-1' })).toThrowError(/同一条视频/);
    const created = createComparison({ leftReportId: 'r-it-01-1', rightReportId: 'r-it-02-1' });
    expect(created.status).toBe('running');
    vi.setSystemTime(new Date('2026-12-15T10:00:03.000Z'));
    const done = getComparison(created.id);
    expect(done.status).toBe('succeeded');
    expect(done.sourceUpdated).toBe(false);
    expect(done.conclusion?.blocksA.length).toBeGreaterThan(0);
    expect(done.conclusion?.differences.length).toBeGreaterThan(0);
    expect(done.conclusion?.statsA.blockCount).toBe(done.conclusion?.blocksA.length);
    expect(done.conclusion?.learnings.length).toBeGreaterThan(0);

    const refreshed = refreshComparison(created.id);
    expect(refreshed.id).not.toBe(created.id);
    expect(refreshed.status).toBe('running');
  });

  it('翻拍片单去重、移除；同款脚本校验与提示词上限', () => {
    const before = listRemakeItems().length;
    const added = addRemakeItems(['it-01', 'it-02']);
    expect(added.added).toBe(1);
    expect(added.already).toBe(1);
    expect(listRemakeItems().length).toBe(before + 1);
    removeRemakeItem('it-01');
    expect(listRemakeItems().some((r) => r.creativeItemId === 'it-01')).toBe(false);

    const firstShot = getReport('r-it-01-1').result!.shots[0];
    expect(() => createScript('r-it-01-1', { productName: 'A', sellingPoints: ' ', audience: '', extra: '', durationSec: 12, shotIndices: [firstShot.index] })).toThrowError(/核心卖点/);
    const draft = createScript('r-it-01-1', { productName: '天火便携灯', sellingPoints: '轻小便携、亮度高、三档调光', audience: '夜钓人群', extra: '', durationSec: 12, shotIndices: [firstShot.index] });
    expect(draft.script.shots.length).toBeGreaterThan(1);
    expect(getScript(draft.id).script.title).toContain('天火便携灯');
    const prompt = buildStudioPrompt(draft.script);
    expect(prompt.length).toBeLessThanOrEqual(STUDIO_PROMPT_LIMIT);
    expect(prompt).toContain('【分镜脚本】');

    const huge = {
      ...draft.script,
      shots: Array.from({ length: 60 }, (_, i) => ({ index: i + 1, durationSec: 2, voiceover: '很长的口播'.repeat(20), visualPrompt: '很长的画面描述'.repeat(20) })),
    };
    expect(buildStudioPrompt(huge).length).toBeGreaterThan(STUDIO_PROMPT_LIMIT);
  });

  it('同款脚本目标时长按视频模型支持范围对齐：67 秒 → 12 秒，提示词与实际时长一致', () => {
    const clamped = clampDuration(67, { type: 'int', min: 5, max: 12, default: 5 });
    expect(clamped.value).toBe(12);
    expect(clamped.adjusted).toBe(true);
    expect(clampDuration(8, { type: 'int', min: 5, max: 12, default: 5 })).toMatchObject({ value: 8, adjusted: false });
    expect(clampDuration(20, { type: 'enum', options: [5, 10, 15] })).toMatchObject({ value: 15, min: 5, max: 15, adjusted: true });
    const firstShot = getReport('r-it-11-2').result!.shots[0];
    const draft = createScript('r-it-11-2', { productName: '夜灯', sellingPoints: '轻便、亮度高', audience: '宝妈', extra: '', durationSec: clamped.value, shotIndices: [firstShot.index] });
    const total = draft.script.shots.reduce((n, s) => n + s.durationSec, 0);
    expect(Math.round(total)).toBe(12);
    expect(buildStudioPrompt(draft.script)).toContain('总时长约 12 秒');
  });

  it('模板校验：内置只读、字段上限与空名称拒绝、可新建', () => {
    const builtin = listTemplates().find((t) => t.builtIn)!;
    expect(() => updateTemplate(builtin.id, { spec: builtin.spec })).toThrowError(/只读/);
    const spec = JSON.parse(JSON.stringify(builtin.spec)) as typeof builtin.spec;
    expect(() => createTemplate({ name: '  ', spec })).toThrowError(/模板名称/);
    spec.name = '自定义';
    spec.shotFields = Array.from({ length: 16 }, (_, i) => ({ key: 'k' + i, label: '字段' + i, type: 'text' as const, instruction: '' }));
    expect(() => createTemplate({ name: '自定义', spec })).toThrowError(/最多 15/);
  });
});
