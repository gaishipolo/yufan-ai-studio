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

describe('draftOps：帧替换（replaceFrames）', () => {
  const FRAME_META = {
    videoSlotKey: 'source',
    timeSec: 1,
    targetSlotKeys: ['target'],
    prompt: '旧帧提示词',
  };

  function frameSlot(key = 'frame_1', overrides: Partial<SpecSlotIn> = {}): SpecSlotIn {
    return slot(key, {
      label: '旧帧',
      tagIds: [],
      frame: {...FRAME_META},
      ...overrides,
    });
  }

  it('替换帧：保留已有 key/展示名，新帧追加在末尾，目标槽自动必填并清空两段文案', () => {
    const before = draft(
      [
        slot('hero', {position: 0}),
        slot('target', {
          position: 1,
          minCount: 0,
          maxCount: 1,
          filledText: '选中时',
          emptyText: '未选时',
        }),
        frameSlot('frame_1', {position: 2}),
      ],
      {
        prompt: '{{Mixed 1}} {{Mixed 2}} {{Mixed 3}}',
        frameCandidateCount: 3,
        frameImageModel: '',
      },
    );

    const {draft: after, changed, notices} = applyDraftOp(before, {
      kind: 'replaceFrames',
      videoSlotKey: 'source',
      frames: [
        {
          key: 'frame_1',
          videoSlotKey: 'source',
          timeSec: 1.25,
          targetSlotKeys: ['target'],
          prompt: '新帧提示词',
        },
        {
          videoSlotKey: 'source',
          timeSec: 2,
          targetSlotKeys: ['target'],
          prompt: '第二帧',
        },
      ],
      candidateCount: 4,
      imageModel: 'agnes-image-2.5-flash',
    });

    expect(changed).toBe(true);
    expect(notices).toEqual([]);
    expect(after.slots?.map(item => item.key)).toEqual([
      'hero',
      'target',
      'frame_1',
      'frame_2',
    ]);
    expect(after.slots?.[1]).toMatchObject({minCount: 1, maxCount: 1});
    expect(after.slots?.[2]).toMatchObject({
      key: 'frame_1',
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
      minCount: 1,
      maxCount: 1,
      label: '旧帧',
      tagIds: [],
      position: 2,
      frame: {
        videoSlotKey: 'source',
        timeSec: 1.25,
        targetSlotKeys: ['target'],
        prompt: '新帧提示词',
      },
    });
    expect(after.slots?.[3]).toMatchObject({
      key: 'frame_2',
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
      minCount: 1,
      maxCount: 1,
      label: '',
      tagIds: [],
      position: 3,
      frame: {
        videoSlotKey: 'source',
        timeSec: 2,
        targetSlotKeys: ['target'],
        prompt: '第二帧',
      },
    });
    expect(after.frameCandidateCount).toBe(4);
    expect(after.frameImageModel).toBe('agnes-image-2.5-flash');
    expect(after.prompt).toBe('{{Mixed 1}} {{Mixed 2}} {{Mixed 3}}');
  });

  it('帧槽自动追加在 slots 末尾（原有槽位顺序不变）', () => {
    const before = draft(
      [frameSlot('frame_1'), slot('hero', {position: 1}), slot('target', {position: 2})],
      {prompt: '{{Mixed 1}} {{Mixed 2}} {{Mixed 3}}'},
    );

    const {draft: after} = applyDraftOp(before, {
      kind: 'replaceFrames',
      videoSlotKey: 'source',
      frames: [
        {key: 'frame_1', timeSec: 1.5, targetSlotKeys: ['target'], prompt: '换背景'},
      ],
      candidateCount: 3,
      imageModel: 'agnes-image-2.5-flash',
    });

    expect(after.slots?.map(item => item.key)).toEqual(['hero', 'target', 'frame_1']);
    expect(after.slots?.map(item => item.position)).toEqual([0, 1, 2]);
    expect(after.prompt).toBe('{{Mixed 3}} {{Mixed 1}} {{Mixed 2}}');
  });

  it('删除帧槽清理正文与槽位文案引用，且不还原目标槽的必填', () => {
    const before = draft(
      [
        slot('hero', {position: 0}),
        slot('target', {position: 1, minCount: 1, maxCount: 1}),
        frameSlot('frame_1', {position: 2}),
        frameSlot('frame_2', {position: 3, frame: {...FRAME_META, targetSlotKeys: ['hero']}}),
        slot('note', {
          position: 4,
          filledText: '引用帧 {{slot:frame_1}}',
        }),
      ],
      {
        prompt: '{{Mixed 1}} {{Mixed 2}} {{Mixed 3}} {{Mixed 4}}',
        frameCandidateCount: 3,
        frameImageModel: '',
      },
    );

    const {draft: after, notices} = applyDraftOp(before, {
      kind: 'replaceFrames',
      videoSlotKey: 'source',
      frames: [
        {
          key: 'frame_2',
          videoSlotKey: 'source',
          timeSec: 3,
          targetSlotKeys: ['hero'],
          prompt: '保留帧',
        },
      ],
      candidateCount: 3,
      imageModel: 'agnes-image-2.5-flash',
    });

    expect(after.slots?.map(item => item.key)).toEqual([
      'hero',
      'target',
      'note',
      'frame_2',
    ]);
    const target = after.slots?.find(item => item.key === 'target');
    expect(target).toMatchObject({minCount: 1, maxCount: 1});
    expect(after.slots?.find(item => item.key === 'note')?.filledText).toBe('引用帧 ');
    expect(after.prompt).not.toContain('frame_1');
    expect(after.prompt).not.toContain('{{slot:frame_1}}');
    expect(after.prompt).toBe('{{Mixed 1}} {{Mixed 2}} {{Mixed 4}}');
    expect(notices[0]?.message).toContain('2 处引用');
  });

  it('清空全部帧后目标槽仍保持必填（不自动还原）', () => {
    const before = draft(
      [
        slot('hero', {position: 0}),
        slot('target', {position: 1, minCount: 1, maxCount: 1}),
        frameSlot('frame_1', {position: 2}),
      ],
      {prompt: '{{Mixed 1}} {{Mixed 2}} {{Mixed 3}}'},
    );

    const {draft: after} = applyDraftOp(before, {
      kind: 'replaceFrames',
      videoSlotKey: 'source',
      frames: [],
      candidateCount: 3,
      imageModel: '',
    });

    expect(after.slots?.map(item => item.key)).toEqual(['hero', 'target']);
    expect(after.slots?.find(item => item.key === 'target')).toMatchObject({
      minCount: 1,
      maxCount: 1,
    });
    expect(after.prompt).not.toContain('frame_1');
    expect(after.prompt).not.toContain('{{Mixed 3}}');
  });

  it('patchSlot 对帧槽只允许改展示名，禁止改 type/binding/refMode', () => {
    const before = draft([frameSlot('frame_1')]);

    const forbidden = applyDraftOp(before, {
      kind: 'patchSlot',
      index: 0,
      patch: {type: 'video', binding: 'fixed', refMode: 'attachment'},
    });
    expect(forbidden.changed).toBe(false);
    expect(forbidden.draft).toBe(before);

    const patched = applyDraftOp(before, {
      kind: 'patchSlot',
      index: 0,
      patch: {label: '换背景', type: 'video', binding: 'fixed', refMode: 'attachment'},
    });
    expect(patched.changed).toBe(true);
    expect(patched.draft.slots?.[0]).toMatchObject({
      label: '换背景',
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
    });
  });

  it('超过 3 帧时拒绝并保持草稿不变', () => {
    const before = draft([slot('hero'), slot('target')]);
    const result = applyDraftOp(before, {
      kind: 'replaceFrames',
      videoSlotKey: 'source',
      frames: [1, 2, 3, 4].map(index => ({
        timeSec: index,
        targetSlotKeys: ['target'],
        prompt: '换背景',
      })),
      candidateCount: 3,
      imageModel: 'agnes-image-2.5-flash',
    });
    expect(result.changed).toBe(false);
    expect(result.draft).toBe(before);
    expect(result.notices[0]).toMatchObject({tone: 'error'});
    expect(result.notices[0].message).toContain('3');
  });

  it('只替换指定视频槽的帧，其它视频槽的帧保留', () => {
    const before = draft([
      slot('source2', {type: 'video', binding: 'fixed', assetId: 'v-2', position: 0}),
      slot('hero', {position: 1}),
      frameSlot('frame_1', {position: 2}),
      frameSlot('frame_2', {
        position: 3,
        frame: {...FRAME_META, videoSlotKey: 'source2', targetSlotKeys: ['hero']},
      }),
    ]);

    const {draft: after} = applyDraftOp(before, {
      kind: 'replaceFrames',
      videoSlotKey: 'source2',
      frames: [{key: 'frame_2', timeSec: 5, targetSlotKeys: ['hero'], prompt: '只改 source2'}],
      candidateCount: 3,
      imageModel: 'agnes-image-2.5-flash',
    });

    expect(after.slots?.map(item => item.key)).toEqual([
      'source2',
      'hero',
      'frame_1',
      'frame_2',
    ]);
    expect(after.slots?.find(item => item.key === 'frame_2')?.frame).toMatchObject({
      videoSlotKey: 'source2',
      timeSec: 5,
      prompt: '只改 source2',
    });
  });
});
