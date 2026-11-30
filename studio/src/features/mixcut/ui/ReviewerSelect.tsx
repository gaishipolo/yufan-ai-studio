import { useMixcutReviewers } from '@/entities/mixcut/api/mixcut.queries';

export function ReviewerSelect({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const reviewers = useMixcutReviewers();
  return (
    <label className="flex flex-col gap-1 text-xs text-ink-soft">
      审片人
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-8 rounded-md border border-line bg-panel px-2 text-xs"
      >
        <option value="">自己（默认）</option>
        {(reviewers.data ?? []).map((reviewer) => (
          <option key={reviewer.id} value={reviewer.id}>
            {reviewer.name}
          </option>
        ))}
      </select>
    </label>
  );
}
