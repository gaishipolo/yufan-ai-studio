import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Settings2 } from 'lucide-react';
import {
  useMixcutFrameworks,
  useMixcutOrderReuse,
  useMixcutTaxonomy,
} from '@/entities/mixcut/api/mixcut.queries';
import { CustomOrderPanel } from '@/features/mixcut/ui/CustomOrderPanel';
import { FrameworkDrawer } from '@/features/mixcut/ui/FrameworkDrawer';
import { Button, Notice, PageHeader } from '@/shared/ui';

export default function MixcutCreateOrderPage() {
  const [params] = useSearchParams();
  const reuseId = params.get('reuse');
  const taxonomy = useMixcutTaxonomy();
  const frameworks = useMixcutFrameworks();
  const reuse = useMixcutOrderReuse(reuseId);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [initialId, setInitialId] = useState<string | null>(null);

  const categories = taxonomy.data?.categories ?? [];
  const tags = taxonomy.data?.tags ?? [];
  const items = frameworks.data ?? [];

  const openFrameworkDrawer = (id: string | null = null) => {
    setInitialId(id);
    setDrawerOpen(true);
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="创建工单"
        actions={
          <Button
            icon={<Settings2 size={14} />}
            onClick={() => openFrameworkDrawer()}
          >
            管理框架
          </Button>
        }
      />

      {reuseId ? (
        reuse.isLoading || categories.length === 0 ? (
          <p className="py-16 text-center text-xs text-ink-mute">正在读取原工单…</p>
        ) : reuse.isError || !reuse.data ? (
          <Notice tone="error" title="无法复用这张工单">
            {reuse.error instanceof Error
              ? reuse.error.message
              : '原工单已不可复用，请返回任务中心重新选择。'}
          </Notice>
        ) : (
          <CustomOrderPanel
            key={reuseId}
            categories={categories}
            tags={tags}
            frameworks={items}
            onManageFrameworks={() => openFrameworkDrawer()}
            preset={{
              title: reuse.data.title,
              productId: reuse.data.productId,
              config: reuse.data.config,
              cutCount: reuse.data.cutCount,
              reviewerId: reuse.data.reviewerId,
              // 产品没改时把它带回后端：归档产品只能靠来源工单新建
              reuseOrderId: reuseId ?? undefined,
            }}
          />
        )
      ) : categories.length > 0 ? (
        <CustomOrderPanel
          categories={categories}
          tags={tags}
          frameworks={items}
          onManageFrameworks={() => openFrameworkDrawer()}
        />
      ) : (
        <p className="py-16 text-center text-xs text-ink-mute">类别加载中…</p>
      )}

      <FrameworkDrawer
        open={drawerOpen}
        initialId={initialId}
        categories={categories}
        tags={tags}
        onClose={() => setDrawerOpen(false)}
      />
    </div>
  );
}