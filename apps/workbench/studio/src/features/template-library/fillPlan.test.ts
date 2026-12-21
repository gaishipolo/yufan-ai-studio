import { describe, expect, it } from 'vitest';
import type { SpecSlotOut, SpecVersionOut } from '@/shared/api/schema';
import { buildCompilePayload, buildFillPlan, distributePack } from './fillPlan';

function slot(
  key: string,
  overrides: Partial<SpecSlotOut> = {},
): SpecSlotOut {
  return {
    key,
    type: 'image',
    binding: 'user',
    refMode: 'mixed',
    minCount: 1,
    maxCount: 1,
    label: key,
    ...overrides,
  };
}

function version(
  slots: SpecSlotOut[],
  overrides: Partial<SpecVersionOut> = {},
): SpecVersionOut {
  return {
    version: 3,
    model: 'video-model',
    params: {},
    prompt: '',
    slots,
    ...overrides,
  };
}

const EMPTY = {
  values: {},
  slotModes: {},
  slotTexts: {},
} as const;

describe('fillPlan：档位与可见槽位', () => {
  it('均衡档隐掉可选槽位，必填槽位照常显示并计入缺料', () => {
    const plan = buildFillPlan({
      ...EMPTY,
      mode: 'balanced',
      version: version([
        slot('hero'),
        slot('extra', {minCount: 0, emptyText: '默认描述'}),
      ]),
    });

    expect(plan.fillSlots.map(item => item.key)).toEqual(['hero']);
    expect(plan.suppressedKeys).toEqual(['extra']);
    expect(plan.missing.map(item => item.key)).toEqual(['hero']);
    expect(plan.filledCount).toBe(0);
    expect(plan.progress).toBe(0);
  });

  it('可选槽位没有可改写槽位时，随机档退回均衡', () => {
    const plan = buildFillPlan({
      ...EMPTY,
      mode: 'random',
      version: version([slot('hero')]),
    });

    expect(plan.randomAvailable).toBe(false);
    expect(plan.mode).toBe('balanced');
  });

  it('没有可选槽位时，自定义档也退回均衡', () => {
    const plan = buildFillPlan({
      ...EMPTY,
      mode: 'custom',
      version: version([slot('hero')]),
    });

    expect(plan.customAvailable).toBe(false);
    expect(plan.mode).toBe('balanced');
  });

  it('自定义档显示可选槽位，填了素材就不缺料', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1'], extra: ['e1']},
      slotModes: {},
      slotTexts: {},
      version: version([
        slot('hero'),
        slot('extra', {minCount: 0}),
      ]),
    });

    expect(plan.fillSlots.map(item => item.key)).toEqual(['hero', 'extra']);
    expect(plan.missing).toEqual([]);
    expect(plan.filledCount).toBe(2);
    expect(plan.progress).toBe(100);
  });
});

describe('fillPlan：提示词引用加码下限', () => {
  it('可选槽位被单张引用却没写未选时文案：下限升到 1，均衡档也要显示', () => {
    const plan = buildFillPlan({
      ...EMPTY,
      mode: 'balanced',
      version: version(
        [slot('hero'), slot('mood', {minCount: 0})],
        {prompt: '主体 {{slot:hero}}，情绪 {{slot:mood}}'},
      ),
    });

    expect(plan.requiredCounts.hero).toBe(1);
    expect(plan.requiredCounts.mood).toBe(1);
    expect(plan.fillSlots.map(item => item.key)).toEqual(['hero', 'mood']);
    expect(plan.missing.map(item => item.key)).toEqual(['hero', 'mood']);
  });

  it('写了未选时文案的可选槽位可以被均衡档让给模型', () => {
    const plan = buildFillPlan({
      ...EMPTY,
      mode: 'balanced',
      version: version(
        [slot('hero'), slot('mood', {minCount: 0, emptyText: '平静'})],
        {prompt: '主体 {{slot:hero}}，情绪 {{slot:mood}}'},
      ),
    });

    expect(plan.requiredCounts.mood).toBe(0);
    expect(plan.fillSlots.map(item => item.key)).toEqual(['hero']);
    expect(plan.suppressedKeys).toEqual(['mood']);
  });
});

describe('fillPlan：改成文案的格子', () => {
  const textVersion = version(
    [
      slot('hero'),
      slot('mood', {minCount: 0, emptyText: '作者原文'}),
    ],
    {prompt: '主体 {{slot:hero}}，情绪 {{slot:mood}}'},
  );

  it('文案格不传素材；空文案算缺料，并标成「缺的是文案」', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1'], mood: ['old-asset']},
      slotModes: {mood: 'text'},
      slotTexts: {mood: ''},
      version: textVersion,
    });

    expect(plan.textModeKeys).toEqual(['mood']);
    expect(plan.submitValues).toEqual({hero: ['a1']});
    expect(plan.missing.map(item => item.key)).toEqual(['mood']);
    expect(plan.missingHasText).toBe(true);
  });

  it('写了文案就不缺料；textOf 优先使用改写字，否则回退作者原文', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {mood: 'text'},
      slotTexts: {mood: '使用者改写'},
      version: textVersion,
    });

    expect(plan.missing).toEqual([]);
    expect(plan.textOf('mood')).toBe('使用者改写');
    expect(plan.textOf('unknown')).toBe('');
    expect(plan.authorTexts.mood).toBe('作者原文');
  });

  it('确认框把文案格写成「改写的提示词」，不写成未填兜底', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {mood: 'text'},
      slotTexts: {mood: '使用者改写'},
      version: textVersion,
    });

    const mood = plan.confirmSlots.find(line => line.label === 'mood');
    expect(mood).toEqual({label: 'mood', count: 0, override: '使用者改写'});
    expect(mood?.fallback).toBeUndefined();
  });

  it('可选槽位没填且被单张引用：确认框摆出作者兜底文案', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {},
      slotTexts: {},
      version: textVersion,
    });

    const mood = plan.confirmSlots.find(line => line.label === 'mood');
    expect(mood).toEqual({label: 'mood', count: 0, fallback: '作者原文'});
  });

  it('固定槽位不进右栏，但确认框按 1 项素材计入', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {},
      slotTexts: {},
      version: version([
        slot('hero'),
        slot('logo', {binding: 'fixed', assetId: 'fixed-asset', minCount: 0}),
      ]),
    });

    expect(plan.fillSlots.map(item => item.key)).toEqual(['hero']);
    expect(plan.fixedSlots.map(item => item.key)).toEqual(['logo']);
    expect(plan.confirmSlots.find(line => line.label === 'logo')).toEqual({
      label: 'logo',
      count: 1,
    });
  });
});

describe('fillPlan：提交 payload', () => {
  it('随机档：不传被抑制的可选素材，钉死版本并请求改写', () => {
    const plan = buildFillPlan({
      mode: 'random',
      values: {hero: ['a1'], mood: ['e1']},
      slotModes: {},
      slotTexts: {},
      version: version(
        [
          slot('hero'),
          slot('mood', {minCount: 0, emptyText: '作者原文'}),
        ],
        {prompt: '主体 {{slot:hero}}，情绪 {{slot:mood}}'},
      ),
    });

    expect(plan.mode).toBe('random');
    expect(buildCompilePayload(plan, {model: 'picked'})).toEqual({
      slotValues: {hero: ['a1']},
      useRandomPrompt: true,
      version: 3,
      model: 'picked',
    });
  });

  it('文案格与用户参数进入 payload，空值不占键', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {mood: 'text'},
      slotTexts: {mood: ' 改写后 '},
      version: version(
        [
          slot('hero'),
          slot('mood', {minCount: 0, emptyText: '作者原文'}),
        ],
        {prompt: '主体 {{slot:hero}}，情绪 {{slot:mood}}'},
      ),
    });

    expect(
      buildCompilePayload(plan, {
        model: 'picked',
        userChoices: {billingMode: 'credits'},
      }),
    ).toEqual({
      slotValues: {hero: ['a1']},
      useRandomPrompt: false,
      version: 3,
      model: 'picked',
      slotTextOverrides: {mood: '改写后'},
      paramOverrides: {billingMode: 'credits'},
    });
  });
});

describe('fillPlan：封装包分发', () => {
  const packVersion = version([
    slot('hero', {group: 'g1', tagIds: ['t1']}),
    slot('scene', {group: 'g1', tagIds: ['t2']}),
    slot('other', {group: 'g2', tagIds: ['t1']}),
  ]);

  it('只填同一容器里标签命中的格子；命中多张回报歧义', () => {
    const plan = buildFillPlan({
      ...EMPTY,
      mode: 'custom',
      version: packVersion,
    });

    const result = distributePack(plan, 'g1', [
      {id: 'a1', tagIds: ['t1']},
      {id: 'b1', tagIds: ['t2']},
      {id: 'b2', tagIds: ['t2']},
      {id: 'deleted', tagIds: ['t1'], deleted: true},
    ]);

    expect(result.patch).toEqual({hero: ['a1']});
    expect(result.ambiguous).toEqual(['scene（2 张）']);
  });

  it('文案格不由包填', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {},
      slotModes: {mood: 'text'},
      slotTexts: {mood: '手写'},
      version: version(
        [
          slot('hero', {group: 'g1', tagIds: ['t9']}),
          slot('mood', {group: 'g1', tagIds: ['t1'], minCount: 0, emptyText: '原文'}),
        ],
        {prompt: '主体 {{slot:hero}}，情绪 {{slot:mood}}'},
      ),
    });

    const result = distributePack(plan, 'g1', [{id: 'a1', tagIds: ['t1']}]);
    expect(result.patch).toEqual({});
  });
});

describe('fillPlan：帧槽（帧候选选择）', () => {
  const frameSlot = (overrides: Partial<SpecSlotOut> = {}) =>
    slot('frame_1', {
      key: 'frame_1',
      label: '帧替换',
      tagIds: [],
      frame: {videoSlotKey: 'source', timeSec: 1.5, targetSlotKeys: ['hero'], prompt: '换背景'},
      ...overrides,
    });
  const frameVersion = (overrides: Partial<SpecVersionOut> = {}) =>
    version(
      [
        slot('source', {type: 'video', binding: 'fixed', assetId: 'v1'}),
        slot('hero', {label: '主图'}),
        frameSlot(),
      ],
      {
        prompt: '{{slot:source}} {{slot:hero}} {{slot:frame_1}}',
        frameCandidateCount: 4,
        frameImageModel: 'agnes-image-2.5-flash',
        ...overrides,
      },
    );

  it('submitValues 排除帧槽；missing 不计帧槽，未选候选进 missingFrames/frameSelectionMissing', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1'], frame_1: ['should-not-submit']},
      slotModes: {},
      slotTexts: {},
      version: frameVersion(),
    });

    expect(plan.frameSlots.map(item => item.key)).toEqual(['frame_1']);
    expect(plan.frameTemplate).toBe(true);
    expect(plan.submitValues).toEqual({hero: ['a1']});
    expect(plan.missing).toEqual([]);
    expect(plan.missingFrames.map(item => item.key)).toEqual(['frame_1']);
    expect(plan.frameSelectionMissing).toBe(true);
    // fillSlots 含 hero + frame_1；未选候选不算已填
    expect(plan.fillSlots.map(item => item.key)).toEqual(['hero', 'frame_1']);
    expect(plan.filledCount).toBe(1);
    expect(plan.progress).toBe(50);
    expect(plan.frameConfirmLines).toEqual([
      {label: '帧替换 · 帧 1', value: '未选择候选帧'},
    ]);
    // 帧槽不进 confirmSlots（由 frameConfirmLines 单独展示）
    expect(plan.confirmSlots.map(line => line.label)).toEqual(['主图', 'source']);
  });

  it('选中候选后 missingFrames 清空，确认行展示候选 id', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {},
      slotTexts: {},
      frameSelections: {frame_1: 'cand-1'},
      version: frameVersion(),
    });
    expect(plan.missingFrames).toEqual([]);
    expect(plan.frameSelectionMissing).toBe(false);
    expect(plan.filledCount).toBe(2);
    expect(plan.progress).toBe(100);
    expect(plan.frameConfirmLines).toEqual([
      {label: '帧替换 · 帧 1', value: '已选候选（cand-1）'},
    ]);
  });

  it('buildCompilePayload 带 frameSelections（来自 plan 或 options），无帧模板不占键', () => {
    const plan = buildFillPlan({
      mode: 'custom',
      values: {hero: ['a1']},
      slotModes: {},
      slotTexts: {},
      frameSelections: {frame_1: 'cand-1'},
      version: frameVersion(),
    });
    expect(buildCompilePayload(plan, {model: 'picked'})).toEqual({
      slotValues: {hero: ['a1']},
      useRandomPrompt: false,
      version: 3,
      model: 'picked',
      frameSelections: {frame_1: 'cand-1'},
    });
    expect(
      buildCompilePayload(plan, {model: 'picked', frameSelections: {frame_1: 'cand-2'}}),
    ).toMatchObject({frameSelections: {frame_1: 'cand-2'}});

    const noFrame = buildFillPlan({
      mode: 'balanced',
      values: {hero: ['a1']},
      slotModes: {},
      slotTexts: {},
      version: version([slot('hero')]),
    });
    expect('frameSelections' in buildCompilePayload(noFrame, {model: 'picked'})).toBe(
      false,
    );
  });

  it('含帧模板禁用随机档：即使有可改写可选槽位也退回均衡', () => {
    const withOptional = frameVersion({
      slots: [
        slot('source', {type: 'video', binding: 'fixed', assetId: 'v1'}),
        slot('hero', {label: '主图'}),
        slot('mood', {minCount: 0, emptyText: '默认情绪'}),
        frameSlot(),
      ],
      prompt: '{{slot:source}} {{slot:hero}} {{slot:mood}} {{slot:frame_1}}',
    });
    const plan = buildFillPlan({
      mode: 'random',
      values: {},
      slotModes: {},
      slotTexts: {},
      version: withOptional,
    });
    expect(plan.frameTemplate).toBe(true);
    expect(plan.randomAvailable).toBe(false);
    expect(plan.mode).toBe('balanced');
  });
});
