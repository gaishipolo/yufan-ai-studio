import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Settings2 } from 'lucide-react';
import {
  useMixcutFrameworks,
  useMixcutOrderReuse,
  useMixcutTaxonomy,
} from '@app/entities/mixcut/api/mixcut.queries';
import { CustomOrderPanel } from '@app/features/mixcut/ui/CustomOrderPanel';
import { FrameworkDrawer } from '@app/features/mixcut/ui/FrameworkDrawer';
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

  /* 类别是建单的前提：加载中 / 加载失败 / 确实没有，三种状态必须分开说。
     失败时给出重试入口，不能永远停在「类别加载中…」。 */
  const taxonomyError = (
    <Notice tone="error" title="类别加载失败">
      无法读取类别与标签，建单需要它们。
      {taxonomy.error instanceof Error ? `（${taxonomy.error.message}）` : ''}
      <div className="mt-2">
        <Button size="sm" onClick={() => void taxonomy.refetch()}>
          重试
        </Button>
      </div>
    </Notice>
  );
  const noCategories = (
    <Notice tone="warning" title="还没有类别">
      先去「镜头库」建一个类别（前段/中段/后段），再回来创建工单。
    </Notice>
  );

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
        taxonomy.isError ? (
          taxonomyError
        ) : reuse.isLoading || taxonomy.isPending ? (
          <p className="py-16 text-center text-xs text-ink-mute">正在读取原工单…</p>
        ) : reuse.isError || !reuse.data ? (
          <Notice tone="error" title="无法复用这张工单">
            {reuse.error instanceof Error
              ? reuse.error.message
              : '原工单已不可复用，请返回任务中心重新选择。'}
          </Notice>
        ) : categories.length === 0 ? (
          noCategories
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
      ) : taxonomy.isError ? (
        taxonomyError
      ) : taxonomy.isPending ? (
        <p className="py-16 text-center text-xs text-ink-mute">类别加载中…</p>
      ) : categories.length > 0 ? (
        <CustomOrderPanel
          categories={categories}
          tags={tags}
          frameworks={items}
          onManageFrameworks={() => openFrameworkDrawer()}
        />
      ) : (
        noCategories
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