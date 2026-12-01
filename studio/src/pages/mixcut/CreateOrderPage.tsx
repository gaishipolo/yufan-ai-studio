import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Clapperboard, Settings2 } from 'lucide-react';
import type { MixcutFrameworkOut } from '@/shared/api/schema';
import {
  useMixcutFrameworks,
  useMixcutOrderReuse,
  useMixcutTaxonomy,
} from '@/entities/mixcut/api/mixcut.queries';
import { CreateOrderModal } from '@/features/mixcut/ui/CreateOrderModal';
import { CustomOrderPanel } from '@/features/mixcut/ui/CustomOrderPanel';
import { FrameworkDrawer } from '@/features/mixcut/ui/FrameworkDrawer';
import { formatDateTime } from '@/shared/lib/format';
import { Button, Chip, EmptyState, Notice, PageHeader, Panel, Tabs } from '@/shared/ui';

type Mode = 'framework' | 'custom';

export default function MixcutCreateOrderPage() {
  const [params] = useSearchParams();
  const reuseId = params.get('reuse');
  const [mode, setMode] = useState<Mode>('framework');
  const taxonomy = useMixcutTaxonomy();
  const frameworks = useMixcutFrameworks();
  const reuse = useMixcutOrderReuse(reuseId);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [initialId, setInitialId] = useState<string | null>(null);
  const [orderFramework, setOrderFramework] = useState<MixcutFrameworkOut | null>(null);

  const categories = taxonomy.data?.categories ?? [];
  const tags = taxonomy.data?.tags ?? [];
  const items = frameworks.data ?? [];

  useEffect(() => {
    if (reuseId) setMode('custom');
  }, [reuseId]);

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="创建工单"
        actions={
          <Button
            icon={<Settings2 size={14} />}
            onClick={() => {
              setInitialId(null);
              setDrawerOpen(true);
            }}
          >
            管理框架
          </Button>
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
        reuseId ? (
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
              preset={{
                title: reuse.data.title,
                config: reuse.data.config,
                cutCount: reuse.data.cutCount,
                scopeAssetIds: reuse.data.scopeAssetIds ?? [],
                reviewerId: reuse.data.reviewerId,
                droppedScopeAssetIds: reuse.data.droppedScopeAssetIds ?? [],
              }}
            />
          )
        ) : categories.length > 0 ? (
          <CustomOrderPanel categories={categories} tags={tags} />
        ) : (
          <p className="py-16 text-center text-xs text-ink-mute">类别加载中…</p>
        )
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
            <Panel key={framework.id} className="flex flex-col gap-2">
              <div className="flex items-start justify-between gap-2">
                <span className="min-w-0 truncate text-sm font-semibold text-ink">
                  {framework.name}
                </span>
                <Chip>{framework.config.segments.length} 段</Chip>
              </div>
              <p className="text-meta text-ink-mute">
                上限：一个素材一批最多 {framework.config.limits?.assetMaxUsesPerOrder ?? 1} 次
              </p>
              <p className="text-meta text-ink-mute">
                {framework.lastUsedAt
                  ? `最近使用 ${formatDateTime(framework.lastUsedAt)}`
                  : '尚未使用'}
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
            </Panel>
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