import type {
  ContentScriptAssignIn,
  ContentScriptBenchmarkIn,
  ContentScriptSegmentIn,
  ContentScriptVersionOut,
} from '@/shared/api/schema';

export type SegmentKey = 'A' | 'B' | 'C' | 'D';
export type AssignMode = NonNullable<ContentScriptAssignIn['mode']>;

export interface EditableSegment {
  uid: string;
  key: SegmentKey;
  benchmark: ContentScriptBenchmarkIn[];
  content: string;
  visual: string;
  subtitle: string;
  assignMode: AssignMode;
  assigneeId: string | null;
}

export const SEGMENT_KEYS: SegmentKey[] = ['A', 'B', 'C', 'D'];

/** 每段最多对标条数：与后端 ContentScriptSegmentIn.benchmark(max_length=10) 对齐 */
export const MAX_BENCHMARKS_PER_SEGMENT = 10;

export const SEGMENT_META: Record<SegmentKey, { name: string; short: string; label: string }> = {
  A: { name: '开头钩子', short: 'A 开头', label: 'A 开头钩子' },
  B: { name: '开头补充', short: 'B 开头补充', label: 'B 开头补充' },
  C: { name: '卖点口播', short: 'C 卖点', label: 'C 卖点口播' },
  D: { name: '活动 CTA', short: 'D 活动', label: 'D 活动' },
};

export const ASSIGN_VALUES: AssignMode[] = ['', 'aigc', 'live', 'edit', 'existing'];

export const ASSIGN_OPTIONS: { value: AssignMode; label: string }[] = [
  { value: '', label: '未选' },
  { value: 'aigc', label: 'AIGC' },
  { value: 'live', label: '实拍' },
  { value: 'edit', label: '剪辑混剪' },
  { value: 'existing', label: '已有素材' },
];

export function assignLabel(mode?: string): string {
  return ASSIGN_OPTIONS.find((item) => item.value === (mode ?? ''))?.label ?? '未选';
}

export function segmentLabel(key?: string): string {
  return SEGMENT_META[(key ?? '') as SegmentKey]?.label ?? (key || '未命名段');
}

let uidSeq = 0;

export function nextUid(): string {
  uidSeq += 1;
  return `seg-${Date.now().toString(36)}-${uidSeq}`;
}

function isSegmentKey(value: string | undefined): value is SegmentKey {
  return value === 'A' || value === 'B' || value === 'C' || value === 'D';
}

function isAssignMode(value: string | undefined): value is AssignMode {
  return ASSIGN_VALUES.includes((value ?? '') as AssignMode);
}

export function newSegment(key: SegmentKey): EditableSegment {
  return {
    uid: nextUid(),
    key,
    benchmark: [],
    content: '',
    visual: '',
    subtitle: '',
    assignMode: '',
    assigneeId: null,
  };
}

/** 新建空白脚本的默认段位：A/C/D 留空占位，中后段可先不写。 */
export function blankScriptSegments(): EditableSegment[] {
  return [newSegment('A'), newSegment('C'), newSegment('D')];
}

export function segmentsFromVersion(version?: ContentScriptVersionOut | null): EditableSegment[] {
  return (version?.segments ?? []).map((seg) => {
    const key: SegmentKey = isSegmentKey(seg.key) ? seg.key : 'A';
    const mode = seg.assign?.mode;
    return {
      uid: nextUid(),
      key,
      benchmark: (seg.benchmark ?? []).map((item) => ({ ...item })),
      content: seg.content ?? '',
      visual: seg.visual ?? '',
      subtitle: seg.subtitle ?? '',
      assignMode: isAssignMode(mode) ? mode : '',
      assigneeId: seg.assign?.assigneeId ?? null,
    };
  });
}

export function segmentsPayload(segments: EditableSegment[]): ContentScriptSegmentIn[] {
  return segments.map((seg) => ({
    key: seg.key,
    benchmark: seg.benchmark,
    content: seg.content,
    visual: seg.visual,
    subtitle: seg.subtitle,
    assign: { mode: seg.assignMode, assigneeId: seg.assigneeId },
  }));
}

export function formatClock(sec?: number | null): string {
  const total = Math.max(0, Math.round(sec ?? 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function formatRange(start?: number | null, end?: number | null): string {
  return `${formatClock(start)}–${formatClock(end)}`;
}
