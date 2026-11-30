import { Clapperboard } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export default function MixcutCreateOrderPage() {
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="创建工单" />
      <EmptyState
        icon={<Clapperboard size={28} />}
        title="创建工单还在准备中"
        description="下一步会支持用框架快速下单，或自定义每一段和标签。"
      />
    </div>
  );
}