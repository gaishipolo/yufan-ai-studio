import { useEffect, useMemo, useRef, useState } from 'react';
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
} from '@app/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { describeMixcutError } from '../model/errors';
import { clampWholeNumber } from '../model/number';
import { Button, Modal, Notice } from '@/shared/ui';
import { defaultOrderConfig, normalizeDedupe } from '../model/defaults';
import { voiceoverModeOf, voiceoverPoolSignature } from '../model/voiceover';
import { ReviewerSelect } from './ReviewerSelect';
import { SegmentEditor, type SegmentRangeRow } from './SegmentEditor';
import { MixcutLimitFields } from './MixcutLimitFields';
import { MixcutDedupeFields } from './MixcutDedupeFields';
import { OrderMediaFields } from './CustomOrderPanel';
import { useVoiceoverPreparation } from './useVoiceoverPreparation';
import { AsrAutoNotice } from './AsrAutoNotice';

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
    // 旧草稿可能只有 visual/overlap：打开即换算成显式 visualLevel，保存写新字段。
    setConfig({
      ...(order.config ?? defaultOrderConfig(categories)),
      dedupe: normalizeDedupe(order.config?.dedupe),
    });
    setCutCount(order.cutCount);
    setReviewerId(order.reviewerId ?? '');
  }, [open, order, categories, seededId]);

  useEffect(() => {
    if (!open || !productId) return;
    estimateOrder({ productId, config, cutCount });
  }, [open, productId, config, cutCount, estimateOrder]);

  const productName = useMemo(() => {
    // 有缓存就先显示名字：refetch 失败不该把已知的产品名也抹掉。
    const cached = products.data?.find((product) => product.id === productId)?.name;
    if (cached) return cached;
    if (products.isLoading) return '产品加载中…';
    if (products.isError) return '读取失败';
    return '未选择';
  }, [products.data, products.isError, products.isLoading, productId]);
  const maxCuts = estimate.data?.maxCuts ?? null;
  // 成片上限输入的唯一上界是预估响应的运维全局值；预估失败时不拿上一次回包的数字。
  const globalCutMaxDurationSec = estimate.isError
    ? null
    : (estimate.data?.globalCutMaxDurationSec ?? null);
  // 保存门禁：预估中 / 预估失败 / 没有结果 / 可用条数不足都不可保存。
  // `maxCuts` 只在非 null 时参与比较，缺失不能被当成 0。
  const shortageReason = estimate.isError
    ? ''
    : (estimate.data?.shortages
        ?.map((shortage) => shortage.reason?.trim())
        .find(Boolean) ?? '');
  const maxCutsBlocked =
    estimate.data !== undefined &&
    maxCuts !== null &&
    maxCuts < cutCount;
  const maxCutsReason = `当前范围最多可出 ${maxCuts} 条，少于要出的 ${cutCount} 条`;
  const estimateBlockedReason = estimate.isPending
    ? '正在预估…'
    : estimate.isError
      ? `预估失败：${estimate.error instanceof Error ? estimate.error.message : '请稍后重试'}`
      : !estimate.data
        ? '还没有预估结果'
        : maxCuts === null
          ? '还没有可用条数'
          : maxCutsBlocked
            ? shortageReason
              ? `${shortageReason}（${maxCutsReason}）`
              : maxCutsReason
            : '';
  const canSave = !!order && !estimateBlockedReason;
  const retryEstimate = () => {
    if (!productId) return;
    estimateOrder({ productId, config, cutCount });
  };
  const voiceoverMode = voiceoverModeOf(config);
  const subtitleAuto = config.subtitle?.mode === 'auto';
  const asrNeeded = voiceoverMode !== 'off' || subtitleAuto;
  const preparation = useVoiceoverPreparation({
    productId: productId || undefined,
    config,
    onReady: retryEstimate,
  });
  const {
    cancel: cancelPreparation,
    run: runPreparation,
    polling: preparationPolling,
    pending: preparationPending,
    status: preparationStatus,
    error: preparationError,
  } = preparation;
  const poolSignature = voiceoverPoolSignature(
    productId || undefined,
    undefined,
    config,
  );
  const autoPreparedSigRef = useRef<string | null>(null);
  useEffect(() => {
    if (!asrNeeded) cancelPreparation();
  }, [asrNeeded, cancelPreparation]);
  // 未就绪自动触发转写：同一池签名只自动触发一次（失败后需显式重试）。
  useEffect(() => {
    if (!asrNeeded || !productId || !estimate.data || estimate.isError) return;
    if (estimate.data.voiceover?.ready === true) return;
    if (preparationPolling || preparationPending) return;
    if (autoPreparedSigRef.current === poolSignature) return;
    autoPreparedSigRef.current = poolSignature;
    runPreparation(false);
  }, [
    asrNeeded,
    productId,
    estimate.data,
    estimate.isError,
    poolSignature,
    preparationPolling,
    preparationPending,
    runPreparation,
  ]);
  const asrFailed =
    preparationError !== '' || (preparationStatus?.failed ?? 0) > 0;
  const showAsrNotice =
    asrNeeded &&
    !!productId &&
    (asrFailed ||
      (!!estimate.data &&
        !estimate.isError &&
        estimate.data.voiceover?.ready !== true &&
        preparationStatus?.ready !== true));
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
        ...(row.clipDurationSec == null
          ? {}
          : { clipDurationSec: row.clipDurationSec }),
        ...(row.speed == null || row.speed === 1 ? {} : { speed: row.speed }),
        ...(row.volume == null || row.volume === 1 ? {} : { volume: row.volume }),
        ...(row.transition && row.transition !== 'none'
          ? { transition: row.transition }
          : {}),
        ...(row.visualRequirement ? { visualRequirement: row.visualRequirement } : {}),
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
        {products.isError && (
          <Notice tone="error" title="产品加载失败">
            {products.error instanceof Error ? products.error.message : '请稍后重试。'}
            <div className="mt-2">
              <Button size="sm" onClick={() => void products.refetch()}>
                重试
              </Button>
            </div>
          </Notice>
        )}
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          工单名
          <input
            value={title}
            maxLength={120}
            onChange={(event) => setTitle(event.target.value)}
            className="h-8 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
        </label>
        {folders.isError && (
          <Notice tone="error" title="目录加载失败">
            {folders.error instanceof Error ? folders.error.message : '请稍后重试。'}
            <div className="mt-2">
              <Button size="sm" onClick={() => void folders.refetch()}>
                重试
              </Button>
            </div>
          </Notice>
        )}
        {folders.isLoading && <p className="text-meta text-ink-mute">目录加载中…</p>}
        <SegmentEditor
          segments={config.segments}
          categories={categories}
          tags={tags}
          // 有缓存就继续传（refetch 失败不清空已有目录）；只有没有数据时才传 undefined，
          // 不能传 [] —— 那会显示成「没有目录」。
          folders={productId ? folders.data : undefined}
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
              aria-label="出几条成片"
              value={cutCount}
              onChange={(event) =>
                setCutCount(clampWholeNumber(event.target.value, 1, 50))
              }
              className="h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs"
            />
          </label>
          <ReviewerSelect value={reviewerId} onChange={setReviewerId} />
          <span className="text-meta text-ink-mute">
            {estimateBlockedReason ||
              (maxCuts !== null ? `按当前范围最多可出 ${maxCuts} 条` : '')}
          </span>
          {estimate.isError && (
            <Button size="sm" onClick={retryEstimate}>
              重试预估
            </Button>
          )}
        </div>
        <MixcutLimitFields
          limits={config.limits}
          globalCutMaxDurationSec={globalCutMaxDurationSec}
          onChange={(limits) => setConfig((current) => ({ ...current, limits }))}
        />
        <MixcutDedupeFields
          dedupe={config.dedupe}
          assetMaxUsesPerOrder={config.limits?.assetMaxUsesPerOrder ?? 0}
          context="order"
          onChange={(dedupe) => setConfig((current) => ({ ...current, dedupe }))}
        />
        <OrderMediaFields
          config={config}
          onChange={(patch) => setConfig((current) => ({ ...current, ...patch }))}
        />
        <p className="text-meta text-ink-mute">预估仅供参考，以提交时素材为准</p>
        {showAsrNotice && (
          <AsrAutoNotice
            status={preparationStatus}
            error={preparationError}
            onRetry={(retryFailed) => {
              autoPreparedSigRef.current = poolSignature;
              runPreparation(retryFailed);
            }}
          />
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>取消</Button>
          <Button
            variant="primary"
            loading={update.isPending}
            disabled={!canSave}
            title={estimateBlockedReason || undefined}
            onClick={() => {
              if (!canSave || !order) return;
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
