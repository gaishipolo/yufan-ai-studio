import { useMixcutReviewers } from '@/entities/mixcut/api/mixcut.queries';
import { Select } from '@/shared/ui';

export interface ReviewerSelectProps {
  value: string;
  onChange: (value: string) => void;
}

export function ReviewerSelect({ value, onChange }: ReviewerSelectProps) {
  const reviewers = useMixcutReviewers();
  return (
    <div className="flex flex-col gap-1 text-xs text-ink-soft">
      <span>审片人</span>
      <Select
        block
        aria-label="审片人"
        value={value}
        options={[
          { value: '', label: '自己（默认）' },
          ...(reviewers.data ?? []).map((reviewer) => ({
            value: reviewer.id,
            label: reviewer.name,
          })),
        ]}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}