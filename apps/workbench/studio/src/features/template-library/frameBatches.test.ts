import { beforeEach, describe, expect, it } from 'vitest';
import type {
  FrameBatchOut,
  FrameCandidateOut,
  SpecSlotOut,
  SpecVersionOut,
} from '@/shared/api/schema';
import {
  FRAME_BATCH_POLL_MS,
  FRAME_MAX_RETRIES,
  FRAME_SELECTION_MISSING_MESSAGE,
  batchCandidates,
  clearStoredBatchId,
  frameBatchPollInterval,
  frameBatchProgress,
  frameBatchSlotValues,
  frameBatchStatusText,
  frameBatchStorageKey,
  frameSignature,
  frameSlotsOf,
  isBatchExpired,
  latestActiveBatch,
  missingFrameTargetKeys,
  readStoredBatchId,
  restoreSelections,
  retryableFailedCandidates,
  shouldPollFrameBatch,
  writeStoredBatchId,
} from './frameBatches';
import { frameSelectionError } from './frameBatches';

function frameSlot(
  key: string,
  targetSlotKeys: string[],
  overrides: Partial<SpecSlotOut> = {},
): SpecSlotOut {
  return {
    key,
    type: 'image',
    binding: 'user',
    refMode: 'mixed',
    minCount: 1,
    maxCount: 1,
    tagIds: [],
    label: key,
    position: 0,
    frame: {videoSlotKey: 'source', timeSec: 1.5, targetSlotKeys, prompt: `帧 ${key}`},
    ...overrides,
  };
}

function version(): SpecVersionOut {
  return {
    version: 3,
    model: 'libtv-wan3-replacement',
    params: {},
    prompt: '',
    slots: [
      {key: 'source', type: 'video', binding: 'fixed', assetId: 'v1', position: 0},
      {key: 'hero', type: 'image', binding: 'user', minCount: 1, maxCount: 1, position: 1},
      frameSlot('frame_1', ['hero'], {position: 2}),
    ],
  };
}

function candidate(
  id: string,
  overrides: Partial<FrameCandidateOut> = {},
): FrameCandidateOut {
  return {
    id,
    frameSlotKey: 'frame_1',
    frameIndex: 0,
    candidateIndex: 0,
    status: 'succeeded',
    imageJobId: `job-${id}`,
    mimeType: 'image/png',
    sizeBytes: 100,
    width: 32,
    height: 32,
    error: '',
    attempts: 0,
    createdAt: '2026-12-16T00:00:00Z',
    updatedAt: '2026-12-16T00:00:00Z',
    ...overrides,
  };
}

function batch(overrides: Partial<FrameBatchOut> = {}): FrameBatchOut {
  return {
    id: 'b1',
    specKey: 'frame-spec',
    specVersion: 3,
    status: 'succeeded',
    imageModel: 'agnes-image-2.5-flash',
    candidateCount: 3,
    ownerId: 'u1',
    error: '',
    selections: {},
    frames: [
      {
        frameSlotKey: 'frame_1',
        frameIndex: 0,
        timeSec: 1.5,
        targetSlotKeys: ['hero'],
        prompt: '帧 frame_1',
        candidates: [candidate('c1'), candidate('c2', {candidateIndex: 1})],
      },
    ],
    createdAt: '2026-12-16T00:00:00Z',
    expiresAt: '2099-01-01T00:00:00Z',
    ...overrides,
  };
}

beforeEach(() => {
  sessionStorage.clear();
});

describe('frameBatches：帧签名 / 会话键 / 存储', () => {
  it('帧签名包含 key/videoSlotKey/timeSec/targetSlotKeys/prompt，任一项变化都变', () => {
    const base = frameSignature(version());
    expect(frameSignature(version())).toBe(base);
    const changedTime = version();
    changedTime.slots[2] = {
      ...changedTime.slots[2],
      frame: {...changedTime.slots[2].frame!, timeSec: 2.5},
    };
    expect(frameSignature(changedTime)).not.toBe(base);
    const changedTarget = version();
    changedTarget.slots[2] = {
      ...changedTarget.slots[2],
      frame: {...changedTarget.slots[2].frame!, targetSlotKeys: ['other']},
    };
    expect(frameSignature(changedTarget)).not.toBe(base);
    expect(frameSlotsOf(version()).map(slot => slot.key)).toEqual(['frame_1']);
  });

  it('sessionStorage 键格式与读写清理', () => {
    const sig = frameSignature(version());
    const key = frameBatchStorageKey('frame-spec', 3, sig);
    expect(key).toBe(`frame-batch:frame-spec:3:${sig}`);
    expect(readStoredBatchId(key)).toBeNull();
    writeStoredBatchId(key, 'b1');
    expect(readStoredBatchId(key)).toBe('b1');
    clearStoredBatchId(key);
    expect(readStoredBatchId(key)).toBeNull();
  });
});

describe('frameBatches：状态 / 进度 / 轮询', () => {
  it('过期判定：status expired/discarded 或 expiresAt 到点', () => {
    expect(isBatchExpired(batch(), Date.parse('2026-12-16T00:00:00Z'))).toBe(false);
    expect(isBatchExpired(batch({expiresAt: '2020-01-01T00:00:00Z'}))).toBe(true);
    expect(isBatchExpired(batch({status: 'expired'}))).toBe(true);
    expect(isBatchExpired(batch({status: 'discarded'}))).toBe(true);
    expect(isBatchExpired(null)).toBe(false);
  });

  it('只有 queued/running 且未过期才轮询（每 3s）', () => {
    expect(shouldPollFrameBatch(batch({status: 'queued'}))).toBe(true);
    expect(shouldPollFrameBatch(batch({status: 'running'}))).toBe(true);
    expect(frameBatchPollInterval(batch({status: 'queued'}))).toBe(FRAME_BATCH_POLL_MS);
    expect(frameBatchPollInterval(batch({status: 'running'}))).toBe(3000);
    expect(frameBatchPollInterval(batch({status: 'succeeded'}))).toBe(false);
    expect(frameBatchPollInterval(batch({status: 'partial'}))).toBe(false);
    expect(frameBatchPollInterval(batch({status: 'failed'}))).toBe(false);
    expect(
      frameBatchPollInterval(
        batch({status: 'running', expiresAt: '2020-01-01T00:00:00Z'}),
      ),
    ).toBe(false);
    expect(frameBatchPollInterval(null)).toBe(false);
  });

  it('latestActiveBatch 只挑当前版本未过期未丢弃的最新批次', () => {
    const older = batch({id: 'old', createdAt: '2026-12-15T00:00:00Z'});
    const newer = batch({id: 'new', createdAt: '2026-12-16T00:00:00Z'});
    const otherVersion = batch({
      id: 'other',
      specVersion: 2,
      createdAt: '2026-12-17T00:00:00Z',
    });
    const expired = batch({
      id: 'expired',
      createdAt: '2026-12-18T00:00:00Z',
      expiresAt: '2020-01-01T00:00:00Z',
    });
    const discarded = batch({
      id: 'discarded',
      status: 'discarded',
      createdAt: '2026-12-19T00:00:00Z',
    });
    expect(
      latestActiveBatch([older, newer, otherVersion, expired, discarded], 3)?.id,
    ).toBe('new');
    expect(latestActiveBatch([], 3)).toBeNull();
  });

  it('进度、状态文案与可重试失败候选', () => {
    const current = batch({
      status: 'partial',
      frames: [
        {
          ...batch().frames![0],
          candidates: [
            candidate('c1'),
            candidate('c2', {status: 'failed', attempts: 0}),
            candidate('c3', {status: 'failed', attempts: FRAME_MAX_RETRIES}),
            candidate('c4', {status: 'running', candidateIndex: 3}),
          ],
        },
      ],
    });
    expect(batchCandidates(current)).toHaveLength(4);
    expect(frameBatchProgress(current)).toEqual({
      total: 4,
      succeeded: 1,
      failed: 2,
      active: 1,
    });
    expect(frameBatchStatusText(batch({status: 'queued'}))).toContain('排队');
    expect(frameBatchStatusText(batch({status: 'running'}))).toContain('生成中');
    expect(frameBatchStatusText(current)).toContain('部分');
    expect(frameBatchStatusText(batch({status: 'failed'}))).toContain('失败');
    expect(frameBatchStatusText(batch({status: 'expired'}))).toContain('过期');
    expect(frameBatchStatusText(batch({status: 'discarded'}))).toContain('丢弃');
    expect(retryableFailedCandidates(current).map(item => item.id)).toEqual(['c2']);
  });
});

describe('frameBatches：恢复 / 提交校验 / 请求槽值', () => {
  it('restoreSelections 只回填帧槽下 succeeded 的已选候选', () => {
    const current = batch({
      selections: {frame_1: 'c1', unknown: 'x'},
    });
    expect(restoreSelections(current, frameSlotsOf(version()))).toEqual({
      frame_1: 'c1',
    });
    const stale = batch({selections: {frame_1: 'c3'}});
    expect(restoreSelections(stale, frameSlotsOf(version()))).toEqual({});
  });

  it('frameSelectionError：未选/无批次/过期/候选项失效给不同提示', () => {
    const slots = frameSlotsOf(version());
    expect(frameSelectionError([], {}, null)).toBeNull();
    expect(frameSelectionError(slots, {}, batch())).toBe(FRAME_SELECTION_MISSING_MESSAGE);
    expect(frameSelectionError(slots, {frame_1: 'c1'}, null)).toBe(
      FRAME_SELECTION_MISSING_MESSAGE,
    );
    expect(
      frameSelectionError(
        slots,
        {frame_1: 'c1'},
        batch({status: 'expired'}),
      ),
    ).toContain('过期');
    expect(
      frameSelectionError(
        slots,
        {frame_1: 'c1'},
        batch({status: 'discarded'}),
      ),
    ).toContain('过期');
    expect(
      frameSelectionError(
        slots,
        {frame_1: 'c1'},
        batch({expiresAt: '2020-01-01T00:00:00Z'}),
      ),
    ).toContain('过期');
    expect(
      frameSelectionError(slots, {frame_1: 'missing'}, batch()),
    ).toContain('失效');
    expect(frameSelectionError(slots, {frame_1: 'c1'}, batch())).toBeNull();
  });

  it('frameBatchSlotValues 取每个目标槽已填的第一张；缺失目标槽给出 key', () => {
    const slots = [
      ...frameSlotsOf(version()),
      frameSlot('frame_2', ['extra'], {position: 3, key: 'frame_2'}),
    ];
    expect(frameBatchSlotValues(slots, {hero: ['a1', 'a2'], extra: ['b1']})).toEqual({
      hero: ['a1'],
      extra: ['b1'],
    });
    expect(missingFrameTargetKeys(slots, {hero: ['a1']})).toEqual(['extra']);
    expect(missingFrameTargetKeys(slots, {})).toEqual(['hero', 'extra']);
  });
});
