import { useState } from 'react';
import { Clapperboard, Plus, Settings2 } from 'lucide-react';
import type { MixcutFrameworkOut } from '@/shared/api/schema';
import { useMixcutFrameworks, useMixcutTaxonomy } from '@/entities/mixcut/api/mixcut.queries';
import { CreateOrderModal } from '@/features/mixcut/ui/CreateOrderModal';
import { FrameworkDrawer } from '@/features/mixcut/ui/FrameworkDrawer';
import { Button, Chip, EmptyState, PageHeader, Tabs } from '@/shared/ui';

type Mode = 'framework' | 'custom';

export default function MixcutCreateOrderPage() {
  const [mode, setMode] = useState<Mode>('framework');
  const taxonomy = useMixcutTaxonomy();
  const frameworks = useMixcutFrameworks();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [initialId, setInitialId] = useState<string | null>(null);
  const [orderFramework, setOrderFramework] = useState<MixcutFrameworkOut | null>(null);

  const categories = taxonomy.data?.categories ?? [];
  const tags = taxonomy.data?.tags ?? [];
  const items = frameworks.data ?? [];

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="创建工单"
        actions={
          <div className="flex gap-1.5">
            <Button
              icon={<Settings2 size={14} />}
              onClick={() => {
                setInitialId(null);
                setDrawerOpen(true);
              }}
            >
              管理框架
            </Button>
            <Button
              variant="primary"
              icon={<Plus size={14} />}
              onClick={() => {
                setInitialId(null);
                setDrawerOpen(true);
              }}
            >
              新建框架
            </Button>
          </div>
        }
      />

      <Tabs
        items={[
          { value: 'framework', label: '用框架' },
          { value: 'custom', label: '自定义' },
        ]}
        value={mode}
        onChange={(value) => setMode(value as Mode)}
      />

      {mode === 'custom' ? (
        <EmptyState
          icon={<Clapperboard size={28} />}
          title="自定义工单在下一步接入"
          description="现在可以先建框架；自定义段、手动选材和保存为框架会在后续工单里接上。"
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Clapperboard size={28} />}
          title="还没有框架"
          description="框架决定一条片由哪些段组成、每段允许哪些标签。"
          action={
            <Button
              variant="primary"
              onClick={() => {
                setInitialId(null);
                setDrawerOpen(true);
              }}
            >
              新建第一个框架
            </Button>
          }
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {items.map((framework) => (
            <div
              key={framework.id}
              className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-3"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="min-w-0 truncate text-sm font-semibold text-ink">
                  {framework.name}
                </span>
                <Chip>{framework.config.segments.length} 段</Chip>
              </div>
              <p className="text-meta text-ink-mute">
                上限：一个素材一批最多 {framework.config.limits?.assetMaxUsesPerOrder ?? 1} 次
              </p>
              <div className="mt-auto flex justify-end gap-1.5">
                <Button
                  size="sm"
                  onClick={() => {
                    setInitialId(framework.id);
                    setDrawerOpen(true);
                  }}
                >
                  编辑
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => setOrderFramework(framework)}
                >
                  使用
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      <CreateOrderModal
        open={!!orderFramework}
        framework={orderFramework}
        onClose={() => setOrderFramework(null)}
      />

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