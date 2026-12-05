import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { MixcutFrameworkOut } from '@/shared/api/schema';
import {
  useCreateMixcutOrder,
  useEstimateMixcutOrder,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Modal } from '@/shared/ui';
import { ReviewerSelect } from './ReviewerSelect';
import { ScopePicker } from './ScopePicker';

interface CreateOrderModalProps {
  open: boolean;
  framework: MixcutFrameworkOut | null;
  onClose: () => void;
}

export function CreateOrderModal({ open, framework, onClose }: CreateOrderModalProps) {
  const [title, setTitle] = useState('');
  const [cutCount, setCutCount] = useState(1);
  const [scope, setScope] = useState<string[]>([]);
  const [scopeOpen, setScopeOpen] = useState(false);
  const [reviewerId, setReviewerId] = useState('');
  const estimate = useEstimateMixcutOrder();
  const { mutate: estimateOrder } = estimate;
  const create = useCreateMixcutOrder();
  const navigate = useNavigate();

  useEffect(() => {
    if (!open || !framework) return;
    estimateOrder({
      frameworkId: framework.id,
      cutCount,
      scopeAssetIds: scope,
    });
  }, [open, framework, cutCount, scope, estimateOrder]);

  const maxCuts = estimate.data?.maxCuts ?? 0;
  const canSubmit = maxCuts >= cutCount && cutCount > 0;

  return (
    <Modal open={open} onClose={onClose} title={framework ? `用「${framework.name}」下单` : '下单'} width={520}>
      <div className="flex flex-col gap-4 p-4.5">
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          工单名
          <input
            value={title}
            maxLength={120}
            placeholder="不填则按日期命名"
            onChange={(event) => setTitle(event.target.value)}
            className="h-9 rounded-md border border-line bg-panel px-2 text-xs text-ink outline-none"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          出几条
          <input
            type="number"
            min={1}
            max={50}
            value={cutCount}
            onChange={(event) => setCutCount(Math.max(1, Number(event.target.value) || 1))}
            className="h-9 w-32 rounded-md border border-line bg-panel px-2 text-xs text-ink outline-none"
          />
        </label>

        <div className="rounded-panel border border-line bg-panel-soft p-3 text-xs">
          {estimate.isPending ? (
            <span className="text-ink-mute">正在预估…</span>
          ) : estimate.isError ? (
            <span className="text-danger">
              {estimate.error instanceof Error ? estimate.error.message : '预估失败'}
            </span>
          ) : (
            <span>
              预计可出 <b className="text-ink">{maxCuts}</b> 条
              {estimate.data?.shortages?.length ? (
                <span className="ml-1 text-ink-mute">
                  （第 {estimate.data.shortages[0]?.segmentKey} 段素材不足）
                </span>
              ) : null}
            </span>
          )}
        </div>

        <ReviewerSelect value={reviewerId} onChange={setReviewerId} />

        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-mute">
          <span>范围：{scope.length ? `已选 ${scope.length} 条` : '整个剪辑素材库'}</span>
          <Button size="sm" onClick={() => setScopeOpen(true)}>
            选范围
          </Button>
          {scope.length > 0 && (
            <Button size="sm" variant="ghost" onClick={() => setScope([])}>
              清空
            </Button>
          )}
        </div>

        <div className="flex justify-end gap-2">
          <Button onClick={onClose} disabled={create.isPending}>
            取消
          </Button>
          <Button
            disabled={!framework || !canSubmit || !estimate.data || create.isPending}
            onClick={() => {
              if (!framework || !estimate.data) return;
              create.mutate(
                {
                  title: title.trim() || undefined,
                  frameworkId: framework.id,
                  cutCount,
                  scopeAssetIds: scope,
                  previewSeed: estimate.data.previewSeed,
                  reviewerId: reviewerId || undefined,
                },
                {
                  onSuccess: () => {
                    toast('草稿已保存');
                    onClose();
                    navigate('/mixcut/tasks');
                  },
                  onError: (error) =>
                    toast(error instanceof Error ? error.message : '创建失败'),
                },
              );
            }}
          >
            存草稿
          </Button>
          <Button
            variant="primary"
            loading={create.isPending}
            disabled={!framework || !canSubmit || !estimate.data}
            onClick={() => {
              if (!framework || !estimate.data) return;
              create.mutate(
                {
                  title: title.trim() || undefined,
                  frameworkId: framework.id,
                  cutCount,
                  scopeAssetIds: scope,
                  previewSeed: estimate.data.previewSeed,
                  reviewerId: reviewerId || undefined,
                  submit: true,
                },
                {
                  onSuccess: (order) => {
                    toast('工单已提交生成');
                    onClose();
                    navigate(`/mixcut/tasks?order=${order.id}`);
                  },
                  onError: (error) =>
                    toast(error instanceof Error ? error.message : '提交失败'),
                },
              );
            }}
          >
            提交生成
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