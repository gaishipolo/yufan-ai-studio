import { useEffect, useState } from 'react';
import type {
  MixcutCategoryOut,
  MixcutFrameworkConfig,
  MixcutOrderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { useUpdateMixcutDraft } from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Modal } from '@/shared/ui';
import { defaultConfig } from '../model/defaults';
import { ReviewerSelect } from './ReviewerSelect';
import { ScopePicker } from './ScopePicker';
import { SegmentEditor } from './SegmentEditor';

export function EditDraftModal({
  open,
  order,
  categories,
  tags,
  onClose,
}: {
  open: boolean;
  order: MixcutOrderOut | null;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
}) {
  const update = useUpdateMixcutDraft();
  const [title, setTitle] = useState('');
  const [config, setConfig] = useState<MixcutFrameworkConfig>(() => defaultConfig(categories));
  const [cutCount, setCutCount] = useState(1);
  const [scope, setScope] = useState<string[]>([]);
  const [reviewerId, setReviewerId] = useState('');
  const [scopeOpen, setScopeOpen] = useState(false);
  const [seededId, setSeededId] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !order || seededId === order.id) return;
    setSeededId(order.id);
    setTitle(order.title);
    setConfig(order.config ?? defaultConfig(categories));
    setCutCount(order.cutCount);
    setScope(order.scopeAssetIds ?? []);
    setReviewerId(order.reviewerId ?? '');
    // 只在切换到另一张草稿时回填，编辑中的状态不能被父级刷新冲掉
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, order?.id]);

  return (
    <Modal open={open} onClose={onClose} title="编辑草稿" width={980}>
      <div className="flex flex-col gap-3 p-4.5">
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          工单名
          <input
            value={title}
            maxLength={120}
            onChange={(event) => setTitle(event.target.value)}
            className="h-8 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
        </label>
        <SegmentEditor config={config} categories={categories} tags={tags} onChange={setConfig} />
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-ink-soft">
            出几条
            <input
              type="number"
              min={1}
              max={50}
              value={cutCount}
              onChange={(event) => setCutCount(Math.max(1, Number(event.target.value) || 1))}
              className="h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs"
            />
          </label>
          <ReviewerSelect value={reviewerId} onChange={setReviewerId} />
          <Button size="sm" onClick={() => setScopeOpen(true)}>
            范围：{scope.length ? `已选 ${scope.length} 条` : '全库'}
          </Button>
        </div>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>取消</Button>
          <Button
            variant="primary"
            loading={update.isPending}
            disabled={!order}
            onClick={() => {
              if (!order) return;
              update.mutate(
                {
                  id: order.id,
                  body: {
                    title,
                    config,
                    cutCount,
                    scopeAssetIds: scope,
                    reviewerId: reviewerId || undefined,
                  },
                },
                {
                  onSuccess: () => {
                    toast('草稿已更新');
                    onClose();
                  },
                  onError: (error) =>
                    toast(error instanceof Error ? error.message : '保存失败'),
                },
              );
            }}
          >
            保存草稿
          </Button>
        </div>
      </div>
      <ScopePicker
        open={scopeOpen}
        value={scope}
        onClose={() => setScopeOpen(false)}
        onConfirm={setScope}
      />
    </Modal>
  );
}
