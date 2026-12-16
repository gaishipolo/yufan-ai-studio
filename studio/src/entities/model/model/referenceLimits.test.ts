import { describe, expect, it } from 'vitest';
import type { ModelSpec } from './types';
import {
  DEFAULT_REFERENCE_SECONDS,
  formatReferenceSeconds,
  referenceSecondsFor,
} from './referenceLimits';

function modelWith(referenceLimits?: ModelSpec['referenceLimits']): ModelSpec {
  return {
    id: 'm',
    label: 'M',
    capability: 'video',
    provider: 'p',
    paramSchema: {},
    isDefault: false,
    ...(referenceLimits ? { referenceLimits } : {}),
  };
}

describe('referenceSecondsFor', () => {
  it('模型声明 1/30/30 时原值返回并标记 declared', () => {
    const model = modelWith({
      video: { maxCount: 5, minSeconds: 1, maxSeconds: 30, maxTotalSeconds: 30 },
    });
    expect(referenceSecondsFor(model, 'video')).toEqual({
      minSeconds: 1,
      maxSeconds: 30,
      maxTotalSeconds: 30,
      declared: true,
    });
  });

  it('无 referenceLimits / 空对象 / 全 0 时逐字段兜底 1/15/15', () => {
    const expected = { minSeconds: 1, maxSeconds: 15, maxTotalSeconds: 15, declared: false };
    expect(referenceSecondsFor(undefined, 'video')).toEqual(expected);
    expect(referenceSecondsFor(modelWith(), 'video')).toEqual(expected);
    expect(referenceSecondsFor(modelWith({}), 'video')).toEqual(expected);
    expect(
      referenceSecondsFor(
        modelWith({ video: { minSeconds: 0, maxSeconds: 0, maxTotalSeconds: 0 } }),
        'video',
      ),
    ).toEqual(expected);
    expect(DEFAULT_REFERENCE_SECONDS).toEqual({
      minSeconds: 1,
      maxSeconds: 15,
      maxTotalSeconds: 15,
    });
  });

  it('只给 maxSeconds:30 时逐字段生效，cap 仍按 15 兜底', () => {
    const model = modelWith({ video: { maxSeconds: 30 } });
    expect(referenceSecondsFor(model, 'video')).toEqual({
      minSeconds: 1,
      maxSeconds: 30,
      maxTotalSeconds: 15,
      declared: true,
    });
  });

  it('formatReferenceSeconds 输出 1–30 秒', () => {
    expect(formatReferenceSeconds({ minSeconds: 1, maxSeconds: 30 })).toBe('1–30 秒');
    expect(formatReferenceSeconds({ minSeconds: 1, maxSeconds: 15 })).toBe('1–15 秒');
  });
});
