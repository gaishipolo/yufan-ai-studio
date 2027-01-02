import type { ChipTone } from '@/shared/ui';
import type { ComplianceHitOut, ComplianceRuleOut } from '@/shared/api/schema';

export type RiskLevel = 'high' | 'medium' | 'low';
export type RuleField = 'voiceover' | 'subtitle' | 'title' | 'visual_prompt';
export type RuleMatchType = 'literal' | 'variant' | 'regex';

export interface RiskMeta {
  label: string;
  tone: ChipTone;
  rank: number;
}

const FALLBACK_RISK: RiskMeta = { label: '未分级', tone: 'default', rank: 9 };

export const RISK_META: Record<string, RiskMeta> = {
  high: { label: '高风险', tone: 'danger', rank: 0 },
  medium: { label: '中风险', tone: 'warn', rank: 1 },
  low: { label: '低风险', tone: 'default', rank: 2 },
};

export function riskMeta(level?: string | null): RiskMeta {
  return RISK_META[level ?? ''] ?? FALLBACK_RISK;
}

export const RISK_OPTIONS: { value: RiskLevel; label: string }[] = [
  { value: 'high', label: '高风险' },
  { value: 'medium', label: '中风险' },
  { value: 'low', label: '低风险' },
];

export const MATCH_TYPE_LABELS: Record<string, string> = {
  literal: '原文',
  variant: '变体',
  regex: '正则',
};

export const MATCH_TYPE_OPTIONS: { value: RuleMatchType; label: string }[] = [
  { value: 'literal', label: '原文' },
  { value: 'variant', label: '变体' },
  { value: 'regex', label: '正则' },
];

export const FIELD_LABELS: Record<string, string> = {
  voiceover: '口播',
  subtitle: '字幕',
  title: '标题',
  visual_prompt: '画面提示词',
};

export const FIELD_OPTIONS: { value: RuleField; label: string }[] = [
  { value: 'voiceover', label: '口播' },
  { value: 'subtitle', label: '字幕' },
  { value: 'title', label: '标题' },
  { value: 'visual_prompt', label: '画面提示词' },
];

export function fieldLabel(field?: string | null): string {
  return FIELD_LABELS[field ?? ''] ?? field ?? '';
}

const SEGMENT_LABELS: Record<string, string> = {
  A: 'A 段',
  B: 'B 段',
  C: 'C 段',
  D: 'D 段',
};

export function hitLocation(hit: Pick<ComplianceHitOut, 'segmentKey' | 'field'>): string {
  const field = fieldLabel(hit.field);
  if (!hit.segmentKey) return field || '未定位';
  return `${SEGMENT_LABELS[hit.segmentKey] ?? hit.segmentKey} · ${field}`;
}

export const SUBMISSION_STATUS_META: Record<string, { label: string; tone: ChipTone }> = {
  pending_submit: { label: '待提交', tone: 'default' },
  submitted: { label: '审核中', tone: 'warn' },
  approved: { label: '通过', tone: 'ok' },
  rejected: { label: '驳回', tone: 'danger' },
};

export function submissionStatusMeta(status?: string | null): { label: string; tone: ChipTone } {
  return SUBMISSION_STATUS_META[status ?? ''] ?? { label: status || '未知', tone: 'default' };
}

export function isVisualRule(rule: Pick<ComplianceRuleOut, 'fieldScope'>): boolean {
  return (rule.fieldScope ?? []).includes('visual_prompt');
}

export function ruleScopeText(rule: Pick<ComplianceRuleOut, 'fieldScope'>): string {
  const labels = (rule.fieldScope ?? []).map((field) => fieldLabel(field)).filter(Boolean);
  return labels.length ? labels.join(' / ') : '—';
}

export function ruleTermsText(rule: Pick<ComplianceRuleOut, 'terms'>): string {
  return (rule.terms ?? []).filter(Boolean).join(' · ') || '—';
}

export function ruleSourceLabel(sourceChannel?: string): string {
  if (sourceChannel === 'historical') return '历史规则';
  if (sourceChannel === 'import') return '导入';
  return '手工';
}

/** 命中按风险/段/字段排序（与后端同口径），供本地实时结果保持稳定顺序。 */
export function sortHits<T extends Pick<ComplianceHitOut, 'riskLevel' | 'segmentKey' | 'field' | 'ruleCode' | 'matchedText'>>(
  hits: T[],
): T[] {
  const segmentRank: Record<string, number> = { A: 1, B: 2, C: 3, D: 4 };
  const fieldRank: Record<string, number> = { voiceover: 0, subtitle: 1, title: 2 };
  return [...hits].sort((a, b) => {
    const risk = riskMeta(a.riskLevel).rank - riskMeta(b.riskLevel).rank;
    if (risk !== 0) return risk;
    const segA = segmentRank[a.segmentKey ?? ''] ?? (a.segmentKey ? 9 : 10);
    const segB = segmentRank[b.segmentKey ?? ''] ?? (b.segmentKey ? 9 : 10);
    if (segA !== segB) return segA - segB;
    const fieldDiff = (fieldRank[a.field ?? ''] ?? 9) - (fieldRank[b.field ?? ''] ?? 9);
    if (fieldDiff !== 0) return fieldDiff;
    return `${a.ruleCode ?? ''}${a.matchedText ?? ''}`.localeCompare(`${b.ruleCode ?? ''}${b.matchedText ?? ''}`);
  });
}
