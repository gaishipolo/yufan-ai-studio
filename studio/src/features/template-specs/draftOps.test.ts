import { describe, expect, it } from 'vitest';
import type { SpecSlotIn, TemplateSpecIn } from '@/shared/api/schema';
import { applyDraftOp } from './draftOps';

function slot(key: string, overrides: Partial<SpecSlotIn> = {}): SpecSlotIn {
  return {
    key,
    type: 'image',
    binding: 'user',
    refMode: 'mixed',
    minCount: 1,
    maxCount: 1,
    label: key,
    filledText: '',
    emptyText: '',
    position: 0,
    ...overrides,
  };
}

function draft(slots: SpecSlotIn[], overrides: Partial<TemplateSpecIn> = {}): TemplateSpecIn {
  return {
    key: 'spec_1',
    name: '测试模板',
    model: 'video-model',
    params: {},
    prompt: '',
    slots,
    groups: [],
    attributes: {},
    ...overrides,
  };
}

describe('draftOps：改槽位', () => {
  it('改类型后重编号：后面的视觉槽位前移，文本槽位退出 Mixed 编号', () => {
    const before = draft(
      [slot('image_1'), slot('image_2')],
      {prompt: '{{Mixed 1}} + {{Mixed 2}}'},
    );

    const {draft: after, changed} = applyDraftOp(before, {
      kind: 'patchSlot',
      index: 0,
      patch: {type: 'text'},
    });

    expect(changed).toBe(true);
    expect(after.slots?.[0].refMode).toBe('attachment');
    expect(after.prompt).toBe('{{slot:image_1}} + {{Mixed 1}}');
  });

  it('切成必填时清空两段文案并给出提示', () => {
    const before = draft([
      slot('image_1', {minCount: 0, filledText: '选中时', emptyText: '未选时'}),
    ]);

    const {draft: after, notices} = applyDraftOp(before, {
      kind: 'patchSlot',
      index: 0,
      patch: {minCount: 1},
    });

    expect(after.slots?.[0]).toMatchObject({minCount: 1, filledText: '', emptyText: ''});
    expect(notices).toHaveLength(1);
    expect(notices[0].tone).toBe('success');
    expect(notices[0].message).toContain('两段文案已清空');
  });
});

describe('draftOps：拖动', () => {
  it('拖动槽位后按新位置重编号', () => {
    const before = draft(
      [slot('image_1'), slot('image_2')],
      {prompt: '{{Mixed 1}}-{{Mixed 2}}'},
    );

    const {draft: after} = applyDraftOp(before, {
      kind: 'moveSlot',
      key: 'image_2',
      at: 0,
      group: '',
    });

    expect(after.slots?.map(item => item.key)).toEqual(['image_2', 'image_1']);
    expect(after.prompt).toBe('{{Mixed 2}}-{{Mixed 1}}');
    expect(after.slots?.map(item => item.position)).toEqual([0, 1]);
  });

  it('固定槽位拖进封装被拒，草稿不变', () => {
    const before = draft([
      slot('image_1', {binding: 'fixed', assetId: 'asset-1'}),
    ]);

    const {draft: after, changed, notices} = applyDraftOp(before, {
      kind: 'moveSlot',
      key: 'image_1',
      at: 0,
      group: 'g1',
    });

    expect(changed).toBe(false);
    expect(after).toBe(before);
    expect(notices[0]).toMatchObject({tone: 'error'});
  });

  it('拖出容器只清 group，保留来源绑定', () => {
    const before = draft([slot('image_1', {group: 'g1'})]);

    const {draft: after} = applyDraftOp(before, {
      kind: 'moveSlot',
      key: 'image_1',
      at: 0,
      group: '',
    });

    expect(after.slots?.[0].group).toBe('');
  });
});

describe('draftOps：增删容器与槽位', () => {
  it('加封装容器先规范化残留声明，再按未占用编号命名', () => {
    const before = draft(
      [slot('image_1', {group: 'g1'})],
      {groups: [{key: 'g1', label: '旧名字'}, {key: 'ghost', label: '幽灵'}]},
    );

    const {draft: after} = applyDraftOp(before, {kind: 'addPackGroup'});

    expect(after.slots).toHaveLength(3);
    expect(after.slots?.[1].group).toBe('g2');
    expect(after.slots?.[2].group).toBe('g2');
    expect(after.groups).toEqual([
      {key: 'g1', label: '旧名字'},
      {key: 'g2', label: '封装槽位1'},
    ]);
  });

  it('删槽位时清掉正文与槽位文案里的引用，并丢掉无成员的容器声明', () => {
    const before = draft(
      [
        slot('image_1'),
        slot('image_2', {group: 'g1', filledText: '参考 {{slot:image_1}}'}),
      ],
      {
        prompt: '{{Mixed 1}} {{Mixed 2}}',
        groups: [{key: 'g1', label: '封装槽位1'}, {key: 'ghost', label: '幽灵'}],
      },
    );

    const {draft: after, notices} = applyDraftOp(before, {
      kind: 'removeSlots',
      keys: ['image_1'],
    });

    expect(after.slots?.map(item => item.key)).toEqual(['image_2']);
    expect(after.prompt).toBe(' {{Mixed 1}}');
    expect(after.slots?.[0].filledText).toBe('参考 ');
    expect(after.groups).toEqual([{key: 'g1', label: '封装槽位1'}]);
    expect(notices[0].message).toContain('2 处引用');
  });

  it('加文本槽位返回 focusKey，并按附加输入处理', () => {
    const before = draft([]);

    const {draft: after, focusKey} = applyDraftOp(before, {
      kind: 'addSlot',
      type: 'text',
    });

    expect(focusKey).toBe('text_1');
    expect(after.slots?.[0]).toMatchObject({key: 'text_1', refMode: 'attachment'});
  });

  it('按预设加槽位：设为可选并替换文案里的自身占位符', () => {
    const before = draft([]);

    const {draft: after} = applyDraftOp(before, {
      kind: 'addSlot',
      type: 'image',
      preset: {id: 'role', name: '角色', filledText: '参考 {{slot:key}}'},
    });

    expect(after.slots?.[0]).toMatchObject({
      key: 'image_1',
      label: '角色',
      minCount: 0,
      maxCount: 1,
      filledText: '参考 {{Mixed 1}}',
    });
  });
});

describe('draftOps：改容器名', () => {
  it('已有声明就改名，没有就补一条', () => {
    const before = draft([slot('image_1', {group: 'g1'})]);
    const added = applyDraftOp(before, {
      kind: 'renameGroup',
      group: 'g1',
      label: '角色',
    });
    expect(added.draft.groups).toEqual([{key: 'g1', label: '角色'}]);

    const renamed = applyDraftOp(added.draft, {
      kind: 'renameGroup',
      group: 'g1',
      label: '人物',
    });
    expect(renamed.draft.groups).toEqual([{key: 'g1', label: '人物'}]);
  });
});