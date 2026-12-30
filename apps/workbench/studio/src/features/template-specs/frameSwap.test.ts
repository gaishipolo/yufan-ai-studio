import { describe, expect, it } from 'vitest';
import type { SpecSlotIn } from '@/shared/api/schema';
import {
  FRAME_MAX_COUNT,
  FRAME_PROMPT_MAX,
  frameDraftsFromSlots,
  frameSlotSummary,
  frameSwapAvailability,
  frameValidationError,
  roundFrameTime,
  tailFrameTime,
  targetSlotOptions,
} from './frameSwap';

function slot(key: string, overrides: Partial<SpecSlotIn> = {}): SpecSlotIn {
  return {
    key,
    type: 'image',
    binding: 'user',
    refMode: 'mixed',
    minCount: 1,
    maxCount: 1,
    label: key,
    position: 0,
    ...overrides,
  };
}

const FRAME = {
  key: 'frame_1',
  type: 'image' as const,
  binding: 'user' as const,
  refMode: 'mixed' as const,
  minCount: 1,
  maxCount: 1,
  label: '帧替换',
  position: 3,
  frame: {videoSlotKey: 'source', timeSec: 1.5, targetSlotKeys: ['hero'], prompt: '把背景换成海边'},
};

describe('frameSwap 纯函数', () => {
  it('时间点保留两位小数，尾帧取 duration - 0.1 且不为负', () => {
    expect(roundFrameTime(1.234)).toBe(1.23);
    expect(roundFrameTime(1.236)).toBe(1.24);
    expect(roundFrameTime(-3)).toBe(0);
    expect(tailFrameTime(5)).toBe(4.9);
    expect(tailFrameTime(0.05)).toBe(0);
    expect(tailFrameTime(0)).toBe(0);
    expect(tailFrameTime(null)).toBe(0);
  });

  it('目标参考图槽只列 image + user + 非帧槽', () => {
    const options = targetSlotOptions([
      slot('hero', {label: '主图'}),
      slot('note', {label: ''}),
      slot('pinned', {binding: 'fixed', assetId: 'a-1', label: '固定图'}),
      slot('clip', {type: 'video', label: '原片'}),
      FRAME,
    ]);
    expect(options.map(item => item.value)).toEqual(['hero', 'note']);
    expect(options[0].label).toBe('主图');
    expect(options[1].label).toBe('图片 2');
  });

  it('帧校验：每帧必须有目标槽与提示词，提示词不超过上限，最多 3 帧', () => {
    const options = targetSlotOptions([slot('hero', {label: '主图'})]);
    expect(frameValidationError([], options)).toBeNull();
    expect(
      frameValidationError([{timeSec: 1, targetSlotKeys: [], prompt: '换背景'}], options),
    ).toContain('目标参考图槽');
    expect(
      frameValidationError([{timeSec: 1, targetSlotKeys: ['hero'], prompt: '   '}], options),
    ).toContain('提示词');
    expect(
      frameValidationError(
        [{timeSec: 1, targetSlotKeys: ['hero'], prompt: 'x'.repeat(FRAME_PROMPT_MAX + 1)}],
        options,
      ),
    ).toContain(String(FRAME_PROMPT_MAX));
    expect(
      frameValidationError(
        Array.from({length: FRAME_MAX_COUNT + 1}, () => ({
          timeSec: 1,
          targetSlotKeys: ['hero'],
          prompt: '换背景',
        })),
        options,
      ),
    ).toContain(String(FRAME_MAX_COUNT));
    expect(
      frameValidationError([{timeSec: 1, targetSlotKeys: ['fixed'], prompt: '换背景'}], options),
    ).toContain('目标参考图槽');
    expect(
      frameValidationError([{timeSec: 1.5, targetSlotKeys: ['hero'], prompt: '换背景'}], options),
    ).toBeNull();
  });

  it('从槽位提取帧草稿并保留 key / 按视频槽过滤', () => {
    const slots = [
      slot('hero'),
      FRAME,
      {
        ...FRAME,
        key: 'frame_2',
        frame: {videoSlotKey: 'other', timeSec: 2, targetSlotKeys: ['hero'], prompt: '换人物'},
      },
    ];
    const drafts = frameDraftsFromSlots(slots);
    expect(drafts.map(item => item.key)).toEqual(['frame_1', 'frame_2']);
    expect(drafts[0]).toMatchObject({
      key: 'frame_1',
      timeSec: 1.5,
      targetSlotKeys: ['hero'],
      prompt: '把背景换成海边',
    });
    expect(frameDraftsFromSlots(slots, 'other').map(item => item.key)).toEqual(['frame_2']);
  });

  it('帧槽摘要：目标槽显示名取目标槽 label，缺失回退 key', () => {
    const summary = frameSlotSummary(FRAME.frame, [slot('hero', {label: '主图'})]);
    expect(summary).toEqual({timeSec: 1.5, targetLabels: ['主图'], prompt: '把背景换成海边'});
    expect(frameSlotSummary(FRAME.frame, []).targetLabels).toEqual(['hero']);
  });

  it('帧槽摘要兼容旧形状（只有 targetSlotKey）：按单槽回退，不抛 not iterable', () => {
    const legacy = {
      videoSlotKey: 'source',
      timeSec: 1.5,
      targetSlotKey: 'hero',
      prompt: '把背景换成海边',
    } as unknown as Parameters<typeof frameSlotSummary>[0];
    expect(frameSlotSummary(legacy, [slot('hero', {label: '主图'})]).targetLabels).toEqual(['主图']);
    expect(frameSlotSummary(legacy, []).targetLabels).toEqual(['hero']);
  });

  it('可用性：无固定视频槽 / 无图片槽时明确提示', () => {
    expect(frameSwapAvailability([], [slot('hero')]).ok).toBe(false);
    expect(frameSwapAvailability([], [slot('hero')]).message).toContain('固定参考视频');
    expect(
      frameSwapAvailability(
        [{...slot('source'), type: 'video', binding: 'fixed', assetId: 'v-1'}],
        [FRAME],
      ).ok,
    ).toBe(false);
    expect(
      frameSwapAvailability(
        [{...slot('source'), type: 'video', binding: 'fixed', assetId: 'v-1'}],
        [FRAME],
      ).message,
    ).toContain('图片参考槽');
    expect(
      frameSwapAvailability(
        [{...slot('source'), type: 'video', binding: 'fixed', assetId: 'v-1'}],
        [slot('hero')],
      ),
    ).toEqual({ok: true});
  });

  it('目标参考图槽可多选：超过上限、重复或未知槽都报错', () => {
    const options = targetSlotOptions([
      slot('hero', {label: '主图'}),
      slot('extra', {label: '细节'}),
      slot('bg', {label: '背景'}),
      slot('logo', {label: '标志'}),
    ]);
    const baseFrame = {timeSec: 1, prompt: '换背景'};
    expect(
      frameValidationError(
        [{...baseFrame, targetSlotKeys: ['extra', 'hero']}],
        options,
      ),
    ).toBeNull();
    expect(
      frameValidationError(
        [{...baseFrame, targetSlotKeys: ['hero', 'extra', 'bg', 'logo']}],
        options,
      ),
    ).toContain('最多选择 3 个');
    expect(
      frameValidationError([{...baseFrame, targetSlotKeys: ['hero', 'hero']}], options),
    ).toContain('不能重复');
    expect(
      frameValidationError([{...baseFrame, targetSlotKeys: ['hero', 'missing']}], options),
    ).toContain('不可用');
  });
});
