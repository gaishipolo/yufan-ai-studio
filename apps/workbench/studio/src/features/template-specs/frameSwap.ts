import type { SpecFrameIn, SpecSlotIn } from '@/shared/api/schema';
import { SLOT_TYPE_LABELS, frameTargetKeys, nextSlotKey } from './specDraft';

/**
 * 模板帧替换（截帧换元素）的纯函数与共享类型。
 *
 * 截帧弹窗、槽位卡片、草稿操作共用这里的规则：
 * - 帧元数据就是契约里的 `SpecFrameIn`（`{videoSlotKey, timeSec, targetSlotKeys, prompt}`）；
 * - 最多 3 帧、候选数 1–5（默认 1，超范围自动夹到 1 或 5）、帧提示词 ≤ 500 字；
 * - 每帧可选多个目标参考图槽（最多 3 个）：原视频帧固定占第 1 张，参考图按所选槽顺序排后面；
 * - 尾帧时间 = `max(0, duration - 0.1)`（保留两位小数）；
 * - 目标参考图槽只能是「用户填」的图片槽（不能是固定槽 / 视频 / 帧槽）。
 */

export const FRAME_MAX_COUNT = 3;
export const FRAME_PROMPT_MAX = 500;
export const FRAME_CANDIDATE_MIN = 1;
export const FRAME_CANDIDATE_MAX = 5;
export const FRAME_CANDIDATE_DEFAULT = 1;
/** 每帧最多选几个目标参考图槽（与后端 MAX_FRAME_TARGET_SLOTS 一致；实际张数还受所选帧生图模型上限约束）。 */
export const FRAME_TARGET_MAX = 3;

/** 候选数一律收敛到 1–5 的整数：超过 5 变 5、低于 1 变 1，空/非数字回默认值 1。 */
export function clampFrameCandidateCount(value: unknown): number {
  if (value === '' || value === null || value === undefined) {
    return FRAME_CANDIDATE_DEFAULT;
  }
  const numeric = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(numeric)) return FRAME_CANDIDATE_DEFAULT;
  const rounded = Math.round(numeric);
  return Math.min(FRAME_CANDIDATE_MAX, Math.max(FRAME_CANDIDATE_MIN, rounded));
}
export const FRAME_BADGE_LABEL = '帧替换';

/** 弹窗里的一帧：`key` 用于编辑已有帧时保留原帧槽 key；`previewUrl` 仅界面预览。 */
export interface FrameDraft {
  key?: string;
  videoSlotKey?: string;
  timeSec: number;
  /** 目标参考图槽 key 列表：顺序即传给模型的参考图顺序（原帧之后依次是图2、图3…）。 */
  targetSlotKeys: string[];
  prompt: string;
  previewUrl?: string;
  /** 预览图对应的 `videoSlotKey|timeSec`，时间点改动后据此重新取图 */
  previewSig?: string;
}

export interface FrameSwapPayload {
  videoSlotKey: string;
  frames: FrameDraft[];
  candidateCount: number;
  imageModel: string;
}

export interface FrameSlotOption {
  value: string;
  label: string;
}

export interface FrameSwapAvailability {
  ok: boolean;
  message?: string;
}

/** 帧时间点统一保留两位小数，且不为负。 */
export function roundFrameTime(sec: number): number {
  if (!Number.isFinite(sec)) return 0;
  return Math.max(0, Math.round(sec * 100) / 100);
}

/** 尾帧快捷：取视频结束前 0.1 秒；时长未知/为 0 时回落到 0。 */
export function tailFrameTime(durationSec?: number | null): number {
  if (durationSec == null || !Number.isFinite(durationSec) || durationSec <= 0) {
    return 0;
  }
  return roundFrameTime(Math.max(0, durationSec - 0.1));
}

/** 目标参考图槽候选：只认 `type=image`、`binding=user`（缺省即 user）且非帧槽。 */
export function targetSlotOptions(imageSlots: readonly SpecSlotIn[]): FrameSlotOption[] {
  return imageSlots
    .filter(
      slot =>
        slot.type === 'image' &&
        (slot.binding ?? 'user') === 'user' &&
        !slot.frame,
    )
    .map((slot, index) => ({
      value: slot.key,
      label: slot.label?.trim() || `${SLOT_TYPE_LABELS.image} ${index + 1}`,
    }));
}

/** 校验帧草稿；返回 null = 可保存，否则返回给作者看的第一条错误。 */
export function frameValidationError(
  frames: readonly FrameDraft[],
  targetOptions?: readonly FrameSlotOption[],
): string | null {
  if (frames.length > FRAME_MAX_COUNT) {
    return `最多添加 ${FRAME_MAX_COUNT} 帧`;
  }
  for (let index = 0; index < frames.length; index += 1) {
    const frame = frames[index];
    const label = index + 1;
    if (!Number.isFinite(frame.timeSec) || frame.timeSec < 0) {
      return `第 ${label} 帧的时间点无效，请填不小于 0 的秒数`;
    }
    const targets = (frame.targetSlotKeys ?? []).map(key => key.trim()).filter(Boolean);
    if (!targets.length) {
      return `请为第 ${label} 帧选择目标参考图槽`;
    }
    if (targets.length > FRAME_TARGET_MAX) {
      return `第 ${label} 帧最多选择 ${FRAME_TARGET_MAX} 个目标参考图槽`;
    }
    if (new Set(targets).size !== targets.length) {
      return `第 ${label} 帧的目标参考图槽不能重复`;
    }
    if (
      targetOptions &&
      targets.some(target => !targetOptions.some(option => option.value === target))
    ) {
      return `第 ${label} 帧选择的目标参考图槽不可用，请重新选择`;
    }
    const prompt = (frame.prompt ?? '').trim();
    if (!prompt) {
      return `请填写第 ${label} 帧的提示词`;
    }
    if (frame.prompt.length > FRAME_PROMPT_MAX) {
      return `第 ${label} 帧提示词不能超过 ${FRAME_PROMPT_MAX} 字`;
    }
  }
  return null;
}

/** 从草稿槽位里提取帧草稿（保留已有 key 与顺序）；可按视频槽过滤。 */
export function frameDraftsFromSlots(
  slots: readonly SpecSlotIn[],
  videoSlotKey?: string,
): FrameDraft[] {
  return slots
    .filter(slot => slot.frame && (!videoSlotKey || slot.frame.videoSlotKey === videoSlotKey))
    .map(slot => ({
      key: slot.key,
      videoSlotKey: slot.frame?.videoSlotKey,
      timeSec: slot.frame?.timeSec ?? 0,
      targetSlotKeys: frameTargetKeys(slot.frame),
      prompt: slot.frame?.prompt ?? '',
    }));
}

export interface FrameSlotSummary {
  timeSec: number;
  /** 各目标参考图槽的显示名，顺序与 `frame.targetSlotKeys` 一致。 */
  targetLabels: string[];
  prompt: string;
}

/** 帧槽只读摘要：时间点 / 目标槽显示名列表 / 帧提示词。 */
export function frameSlotSummary(
  frame: SpecFrameIn,
  slots: readonly SpecSlotIn[],
): FrameSlotSummary {
  return {
    timeSec: frame.timeSec,
    targetLabels: frameTargetKeys(frame).map(
      key => slots.find(slot => slot.key === key)?.label?.trim() || key,
    ),
    prompt: frame.prompt,
  };
}

/** 弹窗/入口的可用性：固定视频槽与图片参考槽缺一不可。 */
export function frameSwapAvailability(
  videoSlots: readonly SpecSlotIn[],
  imageSlots: readonly SpecSlotIn[],
): FrameSwapAvailability {
  if (!videoSlots.length) {
    return {
      ok: false,
      message: '没有可用的固定参考视频槽：请先把视频槽设为「已固定」并选择素材',
    };
  }
  if (!targetSlotOptions(imageSlots).length) {
    return {
      ok: false,
      message: '没有可用的图片参考槽位（需要「用户填」的图片槽），无法设置帧替换目标',
    };
  }
  return {ok: true};
}

/** 按当前槽位生成下一个帧槽 key（`frame_N`，避免冲突）。 */
export function nextFrameSlotKey(slots: readonly SpecSlotIn[]): string {
  return nextSlotKey([...slots], 'frame');
}

/** 其他帧是否共用了同一目标槽：返回共用者的 1-based 序号，用于界面提示。 */
export function sharedTargetFrames(
  frames: readonly FrameDraft[],
  index: number,
): number[] {
  const targets = new Set(frames[index]?.targetSlotKeys ?? []);
  if (!targets.size) return [];
  return frames
    .map((frame, at) =>
      at !== index && (frame.targetSlotKeys ?? []).some(key => targets.has(key)) ? at + 1 : 0,
    )
    .filter(item => item > 0);
}
