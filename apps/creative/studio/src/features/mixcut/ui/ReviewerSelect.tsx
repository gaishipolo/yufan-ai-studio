import { useMixcutReviewers } from '@app/entities/mixcut/api/mixcut.queries';
import { Button, Select } from '@/shared/ui';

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
  /* 加载/失败只影响提示，**不动已选值**：默认「自己」永远可选，不能因为查询失败
     把 reviewerId 悄悄清空或改成别人。 */
  const status = reviewers.isError ? (
    <div className="flex flex-wrap items-center gap-2 text-meta text-danger">
      <span>
        审片人加载失败
        {reviewers.error instanceof Error ? `：${reviewers.error.message}` : ''}
      </span>
      <Button size="sm" variant="ghost" onClick={() => void reviewers.refetch()}>
        重试
      </Button>
    </div>
  ) : reviewers.isLoading ? (
    <span className="text-meta text-ink-mute">审片人加载中…</span>
  ) : null;

  if (inline) {
    return (
      <div className="flex flex-col gap-1">
        {select}
        {status}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-1 text-xs text-ink-soft">
      <span>审片人</span>
      {select}
      {status}
    </div>
  );
}
