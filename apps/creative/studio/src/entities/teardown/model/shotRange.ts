/** 按镜头复刻的区间辅助（纯函数）：连续镜头、合计 15 秒上限与默认选区。 */
import { normalizeShotSelection } from './shotClip';

export const MAX_SHOT_SECONDS = 15;
export const MAX_DURATION_SEC = 15;

export interface ShotTiming {
  index: number;
  startSec: number;
  endSec: number;
}

export interface ShotRange {
  start: number;
  end: number;
}

export function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

export function formatSeconds(value: number): string {
  return String(round2(value));
}

export function shotSeconds(shot: ShotTiming): number {
  const duration = Number(shot.endSec) - Number(shot.startSec);
  return Number.isFinite(duration) && duration > 0 ? round2(duration) : 0;
}

export function isContiguousShotIndexes(indexes: number[]): boolean {
  const sorted = normalizeShotSelection(indexes);
  return sorted.length > 0 && sorted[sorted.length - 1] - sorted[0] + 1 === sorted.length;
}

export function indexesBetween(start: number, end: number): number[] {
  const low = Math.min(start, end);
  const high = Math.max(start, end);
  const result: number[] = [];
  for (let index = low; index <= high; index += 1) result.push(index);
  return result;
}

export function rangeTotalFor(shots: ShotTiming[], start: number, end: number): number {
  return round2(
    shots
      .filter((shot) => shot.index >= start && shot.index <= end)
      .reduce((sum, shot) => sum + shotSeconds(shot), 0),
  );
}

/** 从 start 开始，按顺序可选的结束镜头（累计不超过 15 秒）。 */
export function validEndsFor(shots: ShotTiming[], start: number): number[] {
  const ends: number[] = [];
  let total = 0;
  for (const shot of shots) {
    if (shot.index < start) continue;
    total += shotSeconds(shot);
    if (total > MAX_SHOT_SECONDS + 0.001) break;
    ends.push(shot.index);
  }
  return ends;
}

/** 默认选区：从第一个不超过 15 秒的镜头开始，向后选到 15 秒以内最远的镜头。 */
export function defaultShotRange(shots: ShotTiming[]): ShotRange | null {
  const first = shots.find((shot) => shotSeconds(shot) <= MAX_SHOT_SECONDS + 0.001);
  if (!first) return null;
  let total = 0;
  let end = first.index;
  for (const shot of shots) {
    if (shot.index < first.index) continue;
    total += shotSeconds(shot);
    if (total > MAX_SHOT_SECONDS + 0.001) break;
    end = shot.index;
  }
  return { start: first.index, end };
}

/** 校验并恢复已保存的连续镜头序号；不连续/不存在/超过 15 秒返回 null。 */
export function restoreRange(shots: ShotTiming[], indices: number[] | undefined): ShotRange | null {
  if (!indices?.length) return null;
  const wanted = normalizeShotSelection(indices);
  if (!isContiguousShotIndexes(wanted)) return null;
  const existing = new Set(shots.map((shot) => shot.index));
  if (!wanted.every((index) => existing.has(index))) return null;
  if (rangeTotalFor(shots, wanted[0], wanted[wanted.length - 1]) > MAX_SHOT_SECONDS + 0.001) {
    return null;
  }
  return { start: wanted[0], end: wanted[wanted.length - 1] };
}
