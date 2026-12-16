import type { ModelSpec } from './types';

/** 模型未声明参考时长秒数时的兜底（与后端 core/reference_limits.py 一致）。 */
export const DEFAULT_REFERENCE_SECONDS = {
  minSeconds: 1,
  maxSeconds: 15,
  maxTotalSeconds: 15,
} as const;

export interface ReferenceSecondsLimit {
  minSeconds: number;
  maxSeconds: number;
  maxTotalSeconds: number;
  declared: boolean;
}

/**
 * 读取某类参考素材的秒数上限：逐字段取模型声明值（>0），否则回退 1/15/15。
 * `declared` 表示模型是否声明过任一秒数字段。
 */
export function referenceSecondsFor(
  model: ModelSpec | undefined,
  kind: 'video' | 'audio' | 'image',
): ReferenceSecondsLimit {
  const raw = model?.referenceLimits?.[kind];
  const minSeconds =
    raw?.minSeconds && raw.minSeconds > 0
      ? raw.minSeconds
      : DEFAULT_REFERENCE_SECONDS.minSeconds;
  const maxSeconds =
    raw?.maxSeconds && raw.maxSeconds > 0
      ? raw.maxSeconds
      : DEFAULT_REFERENCE_SECONDS.maxSeconds;
  const maxTotalSeconds =
    raw?.maxTotalSeconds && raw.maxTotalSeconds > 0
      ? raw.maxTotalSeconds
      : DEFAULT_REFERENCE_SECONDS.maxTotalSeconds;
  const declared = Boolean(
    raw &&
      ((raw.minSeconds ?? 0) > 0 ||
        (raw.maxSeconds ?? 0) > 0 ||
        (raw.maxTotalSeconds ?? 0) > 0),
  );
  return { minSeconds, maxSeconds, maxTotalSeconds, declared };
}

/** 展示用：`1–30 秒`。 */
export function formatReferenceSeconds(
  limit: Pick<ReferenceSecondsLimit, 'minSeconds' | 'maxSeconds'>,
): string {
  return `${limit.minSeconds}–${limit.maxSeconds} 秒`;
}
