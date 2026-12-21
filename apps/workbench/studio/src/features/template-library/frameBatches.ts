import type {
  FrameBatchOut,
  FrameCandidateOut,
  SpecSlotOut,
  SpecVersionOut,
} from '@/shared/api/schema';
import {
  FRAME_BATCH_POLL_MS,
  frameBatchPollInterval,
  shouldPollFrameBatch,
} from '@app/entities/template-spec/api/spec.api';

export { FRAME_BATCH_POLL_MS, frameBatchPollInterval, shouldPollFrameBatch };

/**
 * 模板库「帧替换候选批次」的纯函数：sessionStorage 会话键、恢复选择、
 * 状态推导、轮询判定、提交前校验。
 *
 * 页面（SpecLibrary / FrameSlotPanel）只消费这些结果，不在组件里各写一份判断。
 */

export const FRAME_BATCH_STORAGE_PREFIX = 'frame-batch:';
/** 与后端 `template_frame_max_retries` 默认值一致；按钮可见性参考，最终由后端拦截。 */
export const FRAME_MAX_RETRIES = 3;
export const FRAME_SELECTION_MISSING_MESSAGE = '请为每帧选择一张候选新帧';

export interface FrameBatchProgress {
  total: number;
  succeeded: number;
  failed: number;
  active: number;
}

/** 版本里的帧槽（`slot.frame != null`），按原顺序返回。 */
export function frameSlotsOf(version: Pick<SpecVersionOut, 'slots'> | null | undefined): SpecSlotOut[] {
  return (version?.slots ?? []).filter(slot => !!slot.frame);
}

/**
 * 帧签名：帧槽 key、视频槽、时间点、目标槽、帧提示词。
 * 任何一项变了，旧批次就不能再当作当前表单的候选来源。
 */
export function frameSignature(version: Pick<SpecVersionOut, 'slots'> | null | undefined): string {
  return frameSlotsOf(version)
    .map(slot =>
      [
        slot.key,
        slot.frame?.videoSlotKey ?? '',
        slot.frame?.timeSec ?? 0,
        (slot.frame?.targetSlotKeys ?? []).join(','),
        slot.frame?.prompt ?? '',
      ].join('~'),
    )
    .join('|');
}

/** sessionStorage 键：`frame-batch:{specKey}:{version}:{signature}`。 */
export function frameBatchStorageKey(
  specKey: string,
  version: number,
  signature: string,
): string {
  return `${FRAME_BATCH_STORAGE_PREFIX}${specKey}:${version}:${signature}`;
}

export function readStoredBatchId(storageKey: string): string | null {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return null;
    const value = window.sessionStorage.getItem(storageKey);
    return value && value.trim() ? value : null;
  } catch {
    return null;
  }
}

export function writeStoredBatchId(storageKey: string, batchId: string): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return;
    window.sessionStorage.setItem(storageKey, batchId);
  } catch {
    /* 隐私模式 / 存储满：会话恢复退化成「本次刷新后从列表兑底」 */
  }
}

export function clearStoredBatchId(storageKey: string): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return;
    window.sessionStorage.removeItem(storageKey);
  } catch {
    /* 同 write */
  }
}

/** 批次是否已过期/已丢弃（状态词或 expiresAt 到点）。 */
export function isBatchExpired(batch: FrameBatchOut | null | undefined, now = Date.now()): boolean {
  if (!batch) return false;
  if (batch.status === 'expired' || batch.status === 'discarded') return true;
  if (!batch.expiresAt) return false;
  const expires = new Date(batch.expiresAt).getTime();
  if (Number.isNaN(expires)) return false;
  return expires <= now;
}

/** 从历史列表里挑当前版本最新一个未过期/未丢弃的批次。 */
export function latestActiveBatch(
  batches: readonly FrameBatchOut[] | null | undefined,
  version: number,
  now = Date.now(),
): FrameBatchOut | null {
  const active = (batches ?? []).filter(
    batch =>
      batch.specVersion === version &&
      batch.status !== 'discarded' &&
      !isBatchExpired(batch, now),
  );
  if (!active.length) return null;
  return [...active].sort((a, b) => {
    const diff = new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
    return diff !== 0 ? diff : b.id.localeCompare(a.id);
  })[0];
}

/** 批次里的全部候选（按帧顺序）。 */
export function batchCandidates(batch: FrameBatchOut | null | undefined): FrameCandidateOut[] {
  return (batch?.frames ?? []).flatMap(frame => frame.candidates ?? []);
}

/** 批次的候选进度。 */
export function frameBatchProgress(batch: FrameBatchOut | null | undefined): FrameBatchProgress {
  const candidates = batchCandidates(batch);
  const succeeded = candidates.filter(item => item.status === 'succeeded').length;
  const failed = candidates.filter(item => item.status === 'failed').length;
  return {
    total: candidates.length,
    succeeded,
    failed,
    active: candidates.length - succeeded - failed,
  };
}

/** 状态条文案（已过期/已丢弃优先；含错误文案由组件另行展示）。 */
export function frameBatchStatusText(
  batch: FrameBatchOut | null | undefined,
  now = Date.now(),
): string {
  if (!batch) return '';
  if (isBatchExpired(batch, now)) {
    return batch.status === 'discarded' ? '候选批次已丢弃' : '候选帧批次已过期';
  }
  switch (batch.status) {
    case 'queued':
      return '排队中…';
    case 'running':
      return '生成中…';
    case 'succeeded':
      return '候选帧已生成';
    case 'partial':
      return '部分候选生成失败，可重试失败项';
    case 'failed':
      return '候选帧生成失败';
    default:
      return batch.status;
  }
}

/** 可重试的失败候选（仅 failed 且未超过重试上限）。 */
export function retryableFailedCandidates(
  batch: FrameBatchOut | null | undefined,
): FrameCandidateOut[] {
  return batchCandidates(batch).filter(
    candidate =>
      candidate.status === 'failed' && (candidate.attempts ?? 0) < FRAME_MAX_RETRIES,
  );
}

/** 从批次记录回填选择：只认帧槽存在、且该帧下 succeeded 的候选。 */
export function restoreSelections(
  batch: FrameBatchOut | null | undefined,
  frameSlots: readonly SpecSlotOut[],
): Record<string, string> {
  const selections = batch?.selections ?? {};
  const restored: Record<string, string> = {};
  for (const slot of frameSlots) {
    const candidateId = selections[slot.key];
    if (!candidateId) continue;
    const frame = batch?.frames?.find(item => item.frameSlotKey === slot.key);
    const candidate = frame?.candidates?.find(item => item.id === candidateId);
    if (candidate && candidate.status === 'succeeded') {
      restored[slot.key] = candidateId;
    }
  }
  return restored;
}

/** 选择是否已覆盖所有帧（且所选候选仍然存在/成功）。 */
export function frameSelectionError(
  frameSlots: readonly SpecSlotOut[],
  selections: Record<string, string>,
  batch: FrameBatchOut | null | undefined,
  now = Date.now(),
): string | null {
  if (!frameSlots.length) return null;
  if (!batch) return FRAME_SELECTION_MISSING_MESSAGE;
  if (isBatchExpired(batch, now)) return '候选帧批次已过期，请重新生成候选帧';
  const missing = frameSlots.some(slot => !(selections[slot.key] ?? '').trim());
  if (missing) return FRAME_SELECTION_MISSING_MESSAGE;
  const stale = frameSlots.some(slot => {
    const candidateId = selections[slot.key];
    const frame = batch.frames?.find(item => item.frameSlotKey === slot.key);
    const candidate = frame?.candidates?.find(item => item.id === candidateId);
    return !candidate || candidate.status !== 'succeeded';
  });
  if (stale) return '所选候选帧已失效，请重新选择';
  return null;
}

/** 创建批次的 `slotValues`：每个目标参考图槽取使用者已填的第一张图。 */
export function frameBatchSlotValues(
  frameSlots: readonly SpecSlotOut[],
  values: Record<string, string[] | undefined>,
): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const slot of frameSlots) {
    for (const target of slot.frame?.targetSlotKeys ?? []) {
      if (!target || out[target]) continue;
      const chosen = values[target] ?? [];
      if (chosen[0]) out[target] = [chosen[0]];
    }
  }
  return out;
}

/** 目标参考图槽是否都已有素材；返回缺失的目标槽 key 列表（去重）。 */
export function missingFrameTargetKeys(
  frameSlots: readonly SpecSlotOut[],
  values: Record<string, string[] | undefined>,
): string[] {
  const missing: string[] = [];
  for (const slot of frameSlots) {
    for (const target of slot.frame?.targetSlotKeys ?? []) {
      if (!target || missing.includes(target)) continue;
      if (!(values[target] ?? []).length) missing.push(target);
    }
  }
  return missing;
}
