import { Chip } from '@/shared/ui';
import type { ComplianceHitOut } from '@/shared/api/schema';
import { hitLocation, riskMeta } from './meta';

export function HitList({
  hits,
  emptyText = '没有命中',
}: {
  hits?: ComplianceHitOut[];
  emptyText?: string;
}) {
  const items = hits ?? [];
  if (items.length === 0) {
    return <p className="text-meta text-ink-mute">{emptyText}</p>;
  }
  return (
    <ul className="flex flex-col gap-1.5">
      {items.map((hit, index) => {
        const meta = riskMeta(hit.riskLevel);
        return (
          <li
            key={`${hit.ruleId ?? hit.ruleCode ?? ''}|${hit.segmentKey ?? ''}|${hit.field ?? ''}|${hit.matchedText ?? ''}|${index}`}
            className="rounded-md border border-line-soft bg-panel-soft/40 px-2.5 py-2"
          >
            <div className="flex flex-wrap items-center gap-1.5 text-meta">
              <span className="font-medium text-ink-soft">{hitLocation(hit)}</span>
              <span className="font-mono text-ink-mute">{hit.ruleCode || '—'}</span>
              <Chip tone={meta.tone}>{meta.label}</Chip>
              {hit.violationType && <span className="text-ink-mute">{hit.violationType}</span>}
            </div>
            <p className="mt-1 break-words text-xs leading-relaxed text-ink">
              <mark className="rounded-xs bg-danger-soft/70 px-0.5 text-ink">
                {hit.matchedText}
              </mark>
              {hit.quote && hit.quote !== hit.matchedText && (
                <span className="ml-1.5 text-meta text-ink-mute">“{hit.quote}”</span>
              )}
            </p>
            {hit.suggestion && (
              <p className="mt-1 break-words text-meta leading-relaxed text-ink-soft">
                改法：{hit.suggestion}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function CheckStats({
  high = 0,
  medium = 0,
  low = 0,
  passed,
}: {
  high?: number;
  medium?: number;
  low?: number;
  passed?: boolean;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Chip tone={passed ? 'ok' : 'danger'}>{passed ? '通过' : '未通过'}</Chip>
      <Chip tone="danger">高 {high}</Chip>
      <Chip tone="warn">中 {medium}</Chip>
      <Chip>低 {low}</Chip>
    </div>
  );
}
