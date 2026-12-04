import { describe, expect, it } from 'vitest';
import {
  CAPABILITY_VALUES,
  capabilitiesOf,
  capabilityLabel,
  isCapabilityLocked,
  isKnownCapability,
  normalizeCapabilities,
  toggleCapability,
} from './capabilities';

describe('能力常量', () => {
  it('已知能力按 text → image → video 排列，与服务端顺序一致', () => {
    expect(CAPABILITY_VALUES).toEqual(['text', 'image', 'video']);
  });

  it('认识 text/image/video，不认识 audio', () => {
    expect(isKnownCapability('text')).toBe(true);
    expect(isKnownCapability('video')).toBe(true);
    expect(isKnownCapability('audio')).toBe(false);
  });

  it('已知能力给中文标签，未知能力显示原值', () => {
    expect(capabilityLabel('image')).toBe('图片');
    expect(capabilityLabel('audio')).toBe('audio');
  });
});

describe('capabilitiesOf：旧数据按文本读', () => {
  it('没有 capabilities 字段按只有文本', () => {
    expect(capabilitiesOf({})).toEqual(['text']);
  });

  it('空数组按只有文本', () => {
    expect(capabilitiesOf({ capabilities: [] })).toEqual(['text']);
  });

  it('全是空白值按只有文本', () => {
    expect(capabilitiesOf({ capabilities: ['  ', ''] })).toEqual(['text']);
  });

  it('已有能力原样读出，不认识的也保留', () => {
    expect(capabilitiesOf({ capabilities: ['video', 'audio'] })).toEqual(['video', 'audio']);
  });
});

describe('normalizeCapabilities：去重与规范顺序', () => {
  it('已知能力按 text/image/video 排，未知能力留在后面', () => {
    expect(normalizeCapabilities(['video', 'audio', 'text'])).toEqual(['text', 'video', 'audio']);
  });

  it('去重', () => {
    expect(normalizeCapabilities(['text', 'text', 'image', 'image'])).toEqual(['text', 'image']);
  });

  it('空数组回落 text（服务端拒绝空能力）', () => {
    expect(normalizeCapabilities([])).toEqual(['text']);
  });

  it('只有未知能力时原样留下，不会被替换成 text', () => {
    expect(normalizeCapabilities(['audio'])).toEqual(['audio']);
  });

  it('未知能力的相对顺序保持首次出现的位置', () => {
    expect(normalizeCapabilities(['audio', 'tts', 'audio'])).toEqual(['audio', 'tts']);
  });
});

describe('toggleCapability：勾选切换', () => {
  it('可以叠加未知能力与已知能力', () => {
    expect(toggleCapability(['text'], 'video')).toEqual(['text', 'video']);
  });

  it('取消非最后一种能力', () => {
    expect(toggleCapability(['text', 'video'], 'text')).toEqual(['video']);
  });

  it('取消唯一的能力会回落 text', () => {
    expect(toggleCapability(['video'], 'video')).toEqual(['text']);
  });

  it('取消唯一的未知能力会回落 text', () => {
    expect(toggleCapability(['audio'], 'audio')).toEqual(['text']);
  });
});

describe('isCapabilityLocked：只锁「仅剩的已知能力」', () => {
  it('仅剩文本时锁住', () => {
    expect(isCapabilityLocked(['text'], 'text')).toBe(true);
  });

  it('未勾选的能力不锁', () => {
    expect(isCapabilityLocked(['text'], 'video')).toBe(false);
  });

  it('还有别的能力时不锁', () => {
    expect(isCapabilityLocked(['text', 'audio'], 'text')).toBe(false);
  });

  it('仅剩未知能力时不锁：它必须能被取消', () => {
    expect(isCapabilityLocked(['audio'], 'audio')).toBe(false);
  });

  it('取消 text 后仅剩 audio，audio 仍可取消', () => {
    const afterCancel = toggleCapability(['text', 'audio'], 'text');
    expect(afterCancel).toEqual(['audio']);
    expect(isCapabilityLocked(afterCancel, 'audio')).toBe(false);
  });
});
