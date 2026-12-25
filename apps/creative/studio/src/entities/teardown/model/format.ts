import type {
  CreativeItemView,
  DisplayStatus,
  ReportResult,
  ReportShot,
  ScriptBody,
  StructureSegment,
  TagStage,
  TeardownReportView,
} from './types';

export const STAGE_LABEL: Record<'opening' | 'middle' | 'ending', string> = {
  opening: '开头',
  middle: '中段',
  ending: '结尾',
};

export const STAGE_OPTIONS: { value: string; label: string }[] = [
  { value: 'opening', label: '开头' },
  { value: 'middle', label: '中段' },
  { value: 'ending', label: '结尾' },
  { value: '', label: '不标' },
];

export const STATUS_META: Record<DisplayStatus, { label: string; dot: string; text: string }> = {
  importing: { label: '导入中', dot: 'bg-gold', text: 'text-gold-deep' },
  import_failed: { label: '导入失败', dot: 'bg-danger', text: 'text-danger' },
  pending: { label: '待拆解', dot: 'bg-ink-mute', text: 'text-ink-mute' },
  analyzing: { label: '拆解中', dot: 'bg-brand', text: 'text-brand-deep' },
  completed: { label: '完成', dot: 'bg-ok', text: 'text-ok-deep' },
  failed: { label: '失败', dot: 'bg-danger', text: 'text-danger' },
};

export function formatClock(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
}

export function formatSec(sec: number): string {
  return (Math.round(sec * 10) / 10).toString();
}

export function formatRange(startSec: number, endSec: number): string {
  return formatSec(startSec) + '–' + formatSec(endSec) + 's';
}

export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

export function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, '0');
  return p(d.getMonth() + 1) + '-' + p(d.getDate());
}

export function stageBlockClass(stage: TagStage): string {
  if (stage === 'opening') return 'border-warn-line bg-warn-soft text-warn-deep';
  if (stage === 'middle') return 'border-primary-line bg-primary-soft text-primary-deep';
  if (stage === 'ending') return 'border-ok-line bg-ok-soft text-ok-deep';
  return 'border-line bg-panel-soft text-ink-mute';
}

/* ---------------- 整条结构时间条：显示层合并（不改报告数据） ---------------- */

export interface ShotBlockView {
  shot: ReportShot;
  label: string;
  stage: TagStage;
  /** 用于 flexGrow 的镜头时长（最短 0.4s，避免极短镜头宽为 0） */
  span: number;
}

export interface ShotGroupView {
  key: string;
  label: string;
  stage: TagStage;
  /** 合块内的功能标签（段落 + 功能标签 合块；无则为空串） */
  tag: string;
  span: number;
  blocks: ShotBlockView[];
}

/**
 * 时间条显示分组：连续「同段落标签 + 同阶段 + 同功能标签」的镜头并成一个色带块，块内仍保留每个镜头块
 * （可点击、按各自时长占宽、播放高亮当前镜头）。只影响显示，不合并镜头数据。
 */
export function groupShotsBySegmentLabel(
  shots: readonly ReportShot[],
  segments: readonly StructureSegment[],
): ShotGroupView[] {
  const segById = new Map(segments.map((s) => [s.index, s]));
  const groups: ShotGroupView[] = [];
  for (const shot of shots) {
    const seg = segById.get(shot.segmentIndex);
    const label = seg?.label || '未命名';
    const stage = seg?.stage ?? null;
    const tag = (shot.functionTags ?? [])
      .map((t) => t.name)
      .filter(Boolean)
      .join('、');
    const span = Math.max(0.4, shot.endSec - shot.startSec);
    const block: ShotBlockView = { shot, label, stage, span };
    const last = groups[groups.length - 1];
    if (last && last.label === label && last.stage === stage && last.tag === tag) {
      last.blocks.push(block);
      last.span += span;
      continue;
    }
    groups.push({ key: 'group-' + shot.index, label, stage, tag, span, blocks: [block] });
  }
  return groups;
}

export interface MergedSegmentView {
  key: string;
  label: string;
  stage: TagStage;
  startSec: number;
  endSec: number;
}

/**
 * 上方公式行显示合并：相邻「同名 + 同阶段」的结构段落合成一段（如两个「卖点强化」合成
 * 33.1–72s），底层段落数据与边界保持不变。
 */
export function mergeAdjacentSegments(segments: readonly StructureSegment[]): MergedSegmentView[] {
  const out: MergedSegmentView[] = [];
  for (const seg of segments) {
    const label = seg.label || '未命名';
    const stage = seg.stage ?? null;
    const last = out[out.length - 1];
    if (last && last.label === label && last.stage === stage) {
      last.endSec = Math.max(last.endSec, seg.endSec);
      continue;
    }
    out.push({
      key: 'seg-' + seg.index,
      label,
      stage,
      startSec: seg.startSec,
      endSec: seg.endSec,
    });
  }
  return out;
}

export function badgeLabel(badge: string): string {
  if (badge === 'ai_guess') return 'AI 猜的';
  if (badge === 'ai_draft') return 'AI 起草';
  if (badge === 'manual') return '人工修订';
  return '';
}

export function stageToValue(stage: TagStage): string {
  return stage ?? '';
}
export function valueToStage(value: string): TagStage {
  if (value === 'opening' || value === 'middle' || value === 'ending') return value;
  return null;
}


/* ---------- 生成时长按视频模型档位对齐（避免脚本写 67 秒、生成工作台却只给 5 秒） ---------- */

export interface DurationFieldLike {
  type?: string;
  min?: number;
  max?: number;
  step?: number;
  default?: unknown;
  options?: Array<string | number>;
}

export interface DurationClampResult {
  value: number;
  min: number | null;
  max: number | null;
  defaultValue: number;
  options: number[];
  adjusted: boolean;
}

export function clampDuration(raw: number, field?: DurationFieldLike): DurationClampResult {
  const wanted = Number.isFinite(raw) && raw > 0 ? raw : 0;
  const options = (field?.options ?? []).map(Number).filter((n) => Number.isFinite(n) && n > 0);
  const defRaw = Number(field?.default);
  const defaultValue = Number.isFinite(defRaw) && defRaw > 0 ? defRaw : options[0] ?? (wanted || 5);
  if (options.length > 0) {
    const pick = options.reduce((best, cur) => (Math.abs(cur - wanted) < Math.abs(best - wanted) ? cur : best), options[0]);
    return {
      value: pick,
      min: Math.min(...options),
      max: Math.max(...options),
      defaultValue,
      options,
      adjusted: pick !== wanted,
    };
  }
  const min = typeof field?.min === 'number' && field.min > 0 ? field.min : null;
  const max = typeof field?.max === 'number' && field.max > 0 ? field.max : null;
  if (min === null && max === null) {
    return { value: wanted || defaultValue, min: null, max: null, defaultValue, options: [], adjusted: false };
  }
  let value = wanted || defaultValue;
  if (min !== null && value < min) value = min;
  if (max !== null && value > max) value = max;
  if (field?.type === 'int' || field?.type === 'integer') value = Math.round(value);
  return { value, min, max, defaultValue, options: [], adjusted: value !== wanted };
}

export function durationRangeHint(clamped: DurationClampResult): string {
  if (clamped.options.length > 0) return '当前视频模型可选 ' + clamped.options.join(' / ') + ' 秒';
  if (clamped.min !== null && clamped.max !== null) return '当前视频模型支持 ' + clamped.min + '–' + clamped.max + ' 秒';
  if (clamped.min !== null) return '当前视频模型最少 ' + clamped.min + ' 秒';
  if (clamped.max !== null) return '当前视频模型最多 ' + clamped.max + ' 秒';
  return '';
}

/* ---------- 同款脚本 → /studio 预填 ---------- */

export const STUDIO_PROMPT_LIMIT = 7000;

export function buildStudioPrompt(script: ScriptBody, aspectLabel = '竖屏 9:16'): string {
  const lines = [
    '【生成目标】按以下分镜脚本生成一条' + aspectLabel + '短视频，总时长约 ' + Math.round(script.shots.reduce((n, s) => n + s.durationSec, 0)) + ' 秒。',
    '【整体概述】' + (script.summary || script.title),
    '【分镜脚本】',
  ];
  script.shots.forEach((s, i) => {
    lines.push('镜' + (s.index || i + 1) + '（' + formatSec(s.durationSec) + 's）口播：' + (s.voiceover || '无') + '；画面：' + (s.visualPrompt || '无'));
  });
  lines.push('【整体要求】口播自然、镜头与文案对应、不要出现原参考视频的品牌/人物/水印。');
  return lines.join('\n');
}

/* ---------- 导出表格（前端直出文件） ---------- */

function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function safeName(text: string): string {
  return text.replace(/[\\/:*?"<>|]+/g, '_').slice(0, 40) || '拆解报告';
}

interface ExportColumn {
  key: string;
  label: string;
  value: (shot: ReportResult['shots'][number], res: ReportResult) => string;
}

function exportColumns(report: TeardownReportView): ExportColumn[] {
  const res = report.result as ReportResult;
  const cols: ExportColumn[] = [
    { key: 'index', label: '#', value: (s) => String(s.index) },
    { key: 'time', label: '时间', value: (s) => formatRange(s.startSec, s.endSec) },
    { key: 'segment', label: '段落', value: (s) => res.structureSegments.find((g) => g.index === s.segmentIndex)?.label || '未命名' },
    { key: 'functionTags', label: '功能标签', value: (s) => s.functionTags.map((t) => t.name).join('、') },
    { key: 'selling', label: '证明的卖点', value: (s) => s.provenSellingPoints },
    { key: 'transcript', label: '台词·原文/中文', value: (s) => (s.transcriptOriginal === s.transcriptZh ? s.transcriptZh : (s.transcriptOriginal || '') + ' / ' + (s.transcriptZh || '')) },
    { key: 'onScreen', label: '画面上的字', value: (s) => s.onScreenText.join('、') },
  ];
  const specFields = report.templateSnapshot?.shotFields ?? [];
  const known = new Set<string>();
  specFields.forEach((f) => {
    known.add(f.key);
    cols.push({ key: f.key, label: f.label, value: (s) => s.fields[f.key] ?? '' });
  });
  // 兜底：模板快照里没有的字段 key 也不能丢
  Object.keys(res.shots[0]?.fields ?? {}).forEach((key) => {
    if (known.has(key)) return;
    cols.push({ key, label: key, value: (s) => s.fields[key] ?? '' });
  });
  return cols;
}

export function reportToRows(report: TeardownReportView): { header: string[]; rows: string[][] } {
  const res = report.result as ReportResult;
  const cols = exportColumns(report);
  return {
    header: cols.map((c) => c.label),
    rows: res.shots.map((shot) => cols.map((c) => c.value(shot, res))),
  };
}

export function exportReportCsv(report: TeardownReportView, item: CreativeItemView): void {
  if (!report.result) return;
  const res = report.result;
  const { header, rows } = reportToRows(report);
  const escape = (v: string) => '"' + v.replace(/"/g, '""') + '"';
  const lines: string[] = [];
  lines.push([report.templateName, item.title].map(escape).join(','));
  lines.push(header.map(escape).join(','));
  rows.forEach((r) => lines.push(r.map(escape).join(',')));
  lines.push('');
  lines.push(['整条分析'].map(escape).join(','));
  lines.push(['字段', '内容'].map(escape).join(','));
  res.videoFields.forEach((f) => {
    const val = Array.isArray(f.value) ? f.value.join('、') : f.value === null ? '未识别' : f.value;
    lines.push([f.label, val].map(escape).join(','));
  });
  lines.push('');
  lines.push(['标签组', '标签'].map(escape).join(','));
  res.videoTags.forEach((g) => lines.push([g.groupName, g.tags.map((t) => t.name).join('、') || '—'].map(escape).join(',')));
  const blob = new Blob(['\uFEFF' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
  downloadBlob(safeName(item.title) + '.csv', blob);
}

export function exportReportXls(report: TeardownReportView, item: CreativeItemView): void {
  if (!report.result) return;
  const res = report.result;
  const { header, rows } = reportToRows(report);
  const esc = (v: string) => v.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\n/g, '<br/>');
  const htmlRows: string[] = [];
  htmlRows.push('<tr><th colspan="' + header.length + '">' + esc(item.title) + ' · ' + esc(report.templateName) + '</th></tr>');
  htmlRows.push('<tr>' + header.map((h) => '<th>' + esc(h) + '</th>').join('') + '</tr>');
  rows.forEach((r) => htmlRows.push('<tr>' + r.map((c) => '<td>' + esc(c) + '</td>').join('') + '</tr>'));
  htmlRows.push('<tr><th colspan="' + header.length + '">整条分析</th></tr>');
  res.videoFields.forEach((f) => {
    const val = Array.isArray(f.value) ? f.value.join('、') : f.value === null ? '未识别' : f.value;
    htmlRows.push('<tr><td>' + esc(f.label) + '</td><td colspan="' + (header.length - 1) + '">' + esc(val) + '</td></tr>');
  });
  htmlRows.push('<tr><th colspan="' + header.length + '">标签</th></tr>');
  res.videoTags.forEach((g) => htmlRows.push('<tr><td>' + esc(g.groupName) + '</td><td colspan="' + (header.length - 1) + '">' + esc(g.tags.map((t) => t.name).join('、') || '—') + '</td></tr>'));
  const html = '<html><head><meta charset="utf-8" /></head><body><table border="1">' + htmlRows.join('') + '</table></body></html>';
  const blob = new Blob(['\uFEFF' + html], { type: 'application/vnd.ms-excel;charset=utf-8' });
  downloadBlob(safeName(item.title) + '.xls', blob);
}
