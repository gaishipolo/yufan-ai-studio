import { Library } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export default function MixcutAssetsPage() {
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="剪辑素材库" />
      <EmptyState
        icon={<Library size={28} />}
        title="剪辑素材库还没有素材"
        description="下一步会支持从素材库挑选视频，设好类别和标签后在这里管理。"
      />
    </div>
  );
}