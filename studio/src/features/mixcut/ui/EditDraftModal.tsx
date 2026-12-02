import { useEffect, useMemo, useState } from 'react';
import type {
  MixcutCategoryOut,
  MixcutOrderConfig,
  MixcutOrderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import {
  useEstimateMixcutOrder,
  useMixcutFolders,
  useMixcutProducts,
  useUpdateMixcutDraft,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { describeMixcutError } from '../model/errors';
import { Button, Modal } from '@/shared/ui';
import { defaultOrderConfig } from '../model/defaults';
import { ReviewerSelect } from './ReviewerSelect';
import { SegmentEditor, type SegmentRangeRow } from './SegmentEditor';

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
  const estimate = useEstimateMixcutOrder();
  const { mutate: estimateOrder } = estimate;
  const [title, setTitle] = useState('');
  const [config, setConfig] = useState<MixcutOrderConfig>(() => defaultOrderConfig(categories));
  const [cutCount, setCutCount] = useState(1);
  const [reviewerId, setReviewerId] = useState('');
  const [seededId, setSeededId] = useState<string | null>(null);
  const productId = order?.productId ?? '';
  // 草稿只展示产品名（不能换产品）：归档产品也要显示名字，否则历史草稿显示「未选择」
  const products = useMixcutProducts({ includeArchived: true });
  const folders = useMixcutFolders(productId, { enabled: !!productId });

  useEffect(() => {
    if (!open || !order || seededId === order.id) return;
    setSeededId(order.id);
    setTitle(order.title);
    setConfig(order.config ?? defaultOrderConfig(categories));
    setCutCount(order.cutCount);
    setReviewerId(order.reviewerId ?? '');
  }, [open, order, categories, seededId]);

  useEffect(() => {
    if (!open || !productId) return;
    estimateOrder({ productId, config, cutCount });
  }, [open, productId, config, cutCount, estimateOrder]);

  const productName = useMemo(
    () => products.data?.find((product) => product.id === productId)?.name ?? '未选择',
    [products.data, productId],
  );
  const poolCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const segment of estimate.data?.segments ?? []) {
      counts[segment.segmentKey] = segment.candidateCount;
    }
    return estimate.data ? counts : undefined;
  }, [estimate.data]);

  const updateSegments = (rows: SegmentRangeRow[]) => {
    setConfig((current) => ({
      ...current,
      segments: rows.map((row) => ({
        key: row.key,
        categoryId: row.categoryId,
        tagIds: row.tagIds,
        folderIds: row.folderIds ?? [],
        includeAssetIds: row.includeAssetIds ?? [],
        excludeAssetIds: row.excludeAssetIds ?? [],
      })),
    }));
  };

  return (
    <Modal open={open} onClose={onClose} title="编辑草稿" width={980}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          产品：{productName}（草稿不能换产品；要换产品用「同款再下单」）
        </p>
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          工单名
          <input
            value={title}
            maxLength={120}
            onChange={(event) => setTitle(event.target.value)}
            className="h-8 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
        </label>
        <SegmentEditor
          segments={config.segments}
          categories={categories}
          tags={tags}
          folders={folders.data ?? []}
          productId={productId || undefined}
          poolCounts={poolCounts}
          onChange={updateSegments}
        />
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
          <span className="text-meta text-ink-mute">
            {estimate.data
              ? `按当前范围最多可出 ${estimate.data.maxCuts} 条`
              : '正在预估…'}
          </span>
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
                    reviewerId: reviewerId || undefined,
                  },
                },
                {
                  onSuccess: () => {
                    toast('草稿已更新');
                    onClose();
                  },
                  onError: (error) => toast(describeMixcutError(error)),
                },
              );
            }}
          >
            保存草稿
          </Button>
        </div>
      </div>
    </Modal>
  );
}
