import { ListChecks } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export default function MixcutTaskCenterPage() {
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="任务中心" />
      <EmptyState
        icon={<ListChecks size={28} />}
        title="还没有混剪工单"
        description="创建工单并提交后，进度和成片会出现在这里。"
      />
    </div>
  );
}