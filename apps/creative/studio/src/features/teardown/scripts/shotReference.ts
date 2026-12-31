import type {
  CreativeScriptReferenceOut,
  CreativeScriptShotReferenceIn,
  ScriptReferenceSentenceOut,
} from '@/shared/api/schema';

/** 拖拽找参考句子时用的自定义 MIME（只有写作台的分镜参考区会接） */
export const REFERENCE_DRAG_MIME = 'application/x-yufan-script-reference';

/** 分镜行左侧的参考来源（落库字段 referenceSource 的规范化形状） */
export interface ShotReferenceSource {
  reportId: string;
  itemId: string;
  kind: 'segment' | 'shot';
  shotId: string;
  shotIndex: number;
  segmentIndex: number;
  label: string;
  excerpt: string;
}

function clipped(value: unknown, max: number): string {
  return typeof value === 'string' ? value.slice(0, max) : '';
}

function clippedInt(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

/** 后端 / 旧数据里的 referenceSource → 页面用的规范形状；没有出处返回 null */
export function referenceSourceFromApi(
  ref: CreativeScriptShotReferenceIn | null | undefined,
): ShotReferenceSource | null {
  if (!ref) return null;
  const reportId = clipped(ref.reportId, 32);
  const itemId = clipped(ref.itemId, 32);
  if (!reportId && !itemId) return null;
  return {
    reportId,
    itemId,
    kind: ref.kind === 'segment' ? 'segment' : 'shot',
    shotId: clipped(ref.shotId, 40),
    shotIndex: clippedInt(ref.shotIndex),
    segmentIndex: clippedInt(ref.segmentIndex),
    label: clipped(ref.label, 80),
    excerpt: clipped(ref.excerpt, 500),
  };
}

/** 找参考 / 句式样本的一条句子 → 分镜左侧参考来源（句子原文用来在整镜口播里高亮） */
export function referenceSourceFromSample(
  sample: ScriptReferenceSentenceOut,
): ShotReferenceSource | null {
  const reportId = clipped(sample.reportId, 32);
  const itemId = clipped(sample.itemId, 32);
  if (!reportId && !itemId) return null;
  const shotIndex = clippedInt(sample.shotIndex);
  return {
    reportId,
    itemId,
    kind: 'shot',
    shotId: clipped(sample.shotId, 40),
    shotIndex,
    segmentIndex: clippedInt(sample.segmentIndex),
    label: clipped(shotIndex ? `镜 ${shotIndex}` : (sample.segmentLabel ?? ''), 80),
    excerpt: clipped(sample.text, 500),
  };
}

/** 拖起一条参考：自定义 MIME 带完整来源，纯文本兜底（部分浏览器要求至少写一种） */
export function writeReferenceDrag(
  dataTransfer: DataTransfer | null | undefined,
  ref: ShotReferenceSource,
): void {
  if (!dataTransfer) return;
  dataTransfer.setData(REFERENCE_DRAG_MIME, JSON.stringify(ref));
  dataTransfer.setData('text/plain', ref.excerpt || ref.label || '');
  dataTransfer.effectAllowed = 'copy';
}

/** 松开拖拽：读出自定义 MIME；不是参考句子（或数据坏了）返回 null */
export function readReferenceDrag(
  dataTransfer: DataTransfer | null | undefined,
): ShotReferenceSource | null {
  if (!dataTransfer) return null;
  let raw = '';
  try {
    raw = dataTransfer.getData(REFERENCE_DRAG_MIME) || '';
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as CreativeScriptShotReferenceIn | null;
    if (!parsed || typeof parsed !== 'object') return null;
    return referenceSourceFromApi(parsed);
  } catch {
    return null;
  }
}

/**
 * 旧版「按报告生成骨架」没有写分镜级 referenceSource，只在脚本级 references 里
 * 按结构段落顺序存了引用（全为 kind=segment）。这里把旧骨架的脚本级引用回填到
 * 对应行，让旧骨架打开也能看到左侧参考，不需要重新生成。
 */
export function legacyReferenceSources(data: {
  body?: {
    shots?: { segment?: string; referenceSource?: CreativeScriptShotReferenceIn | null }[];
  };
  references?: CreativeScriptReferenceOut[];
}): (ShotReferenceSource | null)[] {
  const shots = data.body?.shots ?? [];
  const refs = data.references ?? [];
  const out: (ShotReferenceSource | null)[] = shots.map(() => null);
  if (shots.length === 0 || refs.length === 0) return out;
  // 混有镜头级引用（翻拍 / 摘录生成）的脚本不是旧骨架，不做猜测
  if (refs.some((ref) => ref.kind !== 'segment' || !ref.reportId || !ref.itemId)) return out;
  const asSource = (ref: CreativeScriptReferenceOut): ShotReferenceSource => ({
    reportId: clipped(ref.reportId, 32),
    itemId: clipped(ref.itemId, 32),
    kind: 'segment',
    shotId: '',
    shotIndex: 0,
    segmentIndex: clippedInt(ref.segmentIndex),
    label: clipped(ref.label, 80),
    excerpt: '',
  });
  if (refs.length === shots.length) {
    return shots.map(
      (shot, i) => referenceSourceFromApi(shot.referenceSource) ?? asSource(refs[i]),
    );
  }
  // 行数与引用数对不上（加过 / 删过行）：按段落名顺序往后匹配，找不到的保持空
  let cursor = 0;
  for (const ref of refs) {
    const label = ref.label ?? '';
    if (!label) continue;
    for (let i = cursor; i < shots.length; i += 1) {
      if (out[i] || shots[i].referenceSource) continue;
      if ((shots[i].segment ?? '') !== label) continue;
      out[i] = asSource(ref);
      cursor = i + 1;
      break;
    }
  }
  return out;
}
