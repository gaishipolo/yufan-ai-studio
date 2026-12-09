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
import { Button, Notice, PageHeader, Tabs, type TabItem } from '@/shared/ui';

const ENTRY_TABS: TabItem<'framework' | 'custom'>[] = [
  { value: 'framework', label: '用框架' },
  { value: 'custom', label: '自定义' },
];

export default function MixcutCreateOrderPage() {
  const [params] = useSearchParams();
  const reuseId = params.get('reuse');
  const taxonomy = useMixcutTaxonomy();
  const frameworks = useMixcutFrameworks();
  const reuse = useMixcutOrderReuse(reuseId);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [initialId, setInitialId] = useState<string | null>(null);
  // 入口形态只影响面板顶部的入口区；普通新建默认「用框架」，即使列表为空也停留。
  const [entryMode, setEntryMode] = useState<'framework' | 'custom'>('framework');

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
      先去「剪辑素材库」建一个类别（前段/中段/后段），再回来创建工单。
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
        <div className="flex flex-col gap-4">
          {/* Tab 只切入口区；面板始终是同一个实例，切 Tab 不重挂载、不清空输入 */}
          <div role="group" aria-label="建单方式">
            <Tabs items={ENTRY_TABS} value={entryMode} onChange={setEntryMode} />
          </div>
          <CustomOrderPanel
            categories={categories}
            tags={tags}
            frameworks={items}
            entryMode={entryMode}
            onManageFrameworks={() => openFrameworkDrawer()}
          />
        </div>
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