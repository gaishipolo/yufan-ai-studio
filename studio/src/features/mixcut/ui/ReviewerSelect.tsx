import { useMixcutReviewers } from '@/entities/mixcut/api/mixcut.queries';
import { Select } from '@/shared/ui';

export interface ReviewerSelectProps {
  value: string;
  onChange: (value: string) => void;
  inline?: boolean;
}

export function ReviewerSelect({ value, onChange, inline = false }: ReviewerSelectProps) {
  const reviewers = useMixcutReviewers();
  const select = (
    <Select
      block={!inline}
      aria-label="审片人"
      value={value}
      className={inline ? 'min-w-40' : undefined}
      options={[
        { value: '', label: '自己（默认）' },
        ...(reviewers.data ?? []).map((reviewer) => ({
          value: reviewer.id,
          label: reviewer.name,
        })),
      ]}
      onChange={(event) => onChange(event.target.value)}
    />
  );
  if (inline) return select;
  return (
    <div className="flex flex-col gap-1 text-xs text-ink-soft">
      <span>审片人</span>
      {select}
    </div>
  );
}
