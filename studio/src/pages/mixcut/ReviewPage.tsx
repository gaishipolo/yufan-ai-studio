import { BadgeCheck } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export default function MixcutReviewPage() {
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="审片" />
      <EmptyState
        icon={<BadgeCheck size={28} />}
        title="没有待审的成片"
        description="工单生成完成后，指派给你的成片会在这里等待审核。"
      />
    </div>
  );
}