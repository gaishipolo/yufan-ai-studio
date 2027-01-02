import { useParams } from 'react-router-dom';
import { ClipboardCheck } from 'lucide-react';
import { EmptyState, PageHeader, Panel } from '@/shared/ui';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { ReviewDetail } from '@app/features/teardown/reviews/ReviewDetail';
import { ReviewQueue } from '@app/features/teardown/reviews/ReviewQueue';

export default function ReviewsPage() {
  const { reviewId } = useParams<{ reviewId?: string }>();
  return (
    <TeardownShell>
      <PageHeader title="审稿台" />
      <div className="mt-4 grid items-start gap-3 xl:grid-cols-[320px_minmax(0,1fr)]">
        <ReviewQueue selectedId={reviewId} />
        {reviewId ? (
          <ReviewDetail key={reviewId} reviewId={reviewId} />
        ) : (
          <Panel>
            <EmptyState
              icon={<ClipboardCheck size={22} />}
              title="从左侧队列选择一条审稿单"
              description="只审卡审已通过版本，逐条打开审阅。"
            />
          </Panel>
        )}
      </div>
    </TeardownShell>
  );
}
