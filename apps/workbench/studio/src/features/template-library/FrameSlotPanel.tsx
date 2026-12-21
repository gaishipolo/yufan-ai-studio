import { useEffect, useMemo, useRef, useState } from 'react';
import type {
  FrameBatchOut,
  FrameCandidateOut,
  SpecSlotOut,
  SpecVersionOut,
} from '@/shared/api/schema';
import {
  useCreateFrameBatch,
  useDiscardFrameBatch,
  useFrameBatch,
  useFrameBatches,
  useFrameCandidateImage,
  useFramePreview,
  useRetryFrameBatch,
  useSelectFrameBatch,
} from '@app/entities/template-spec/api/spec.queries';
import {
  Button,
  ConfirmDialog,
  CoverImage,
  HoverPreview,
  useHoverPreviewArmed,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import type { ManualSlotValues } from './randomness';
import {
  FRAME_MAX_RETRIES,
  clearStoredBatchId,
  frameBatchProgress,
  frameBatchSlotValues,
  frameBatchStatusText,
  frameBatchStorageKey,
  frameSignature,
  isBatchExpired,
  latestActiveBatch,
  missingFrameTargetKeys,
  readStoredBatchId,
  restoreSelections,
  retryableFailedCandidates,
  writeStoredBatchId,
} from './frameBatches';

export interface FrameSlotPanelProps {
  specKey: string;
  version: SpecVersionOut;
  frameSlots: SpecSlotOut[];
  /** 当前已填素材（用于判断目标参考图槽是否已填） */
  values: ManualSlotValues;
  /** fillPlan 的非帧缺项（用于判断所有必填槽位是否已填） */
  missing: SpecSlotOut[];
  /** 当前帧选择（受控；帧槽 key → 候选帧 id） */
  frameSelections: Record<string, string>;
  onFrameSelectionsChange: (next: Record<string, string>) => void;
  /** 批次变化（父级提交前校验与确认框用） */
  onBatchChange?: (batch: FrameBatchOut | null) => void;
  /** 帧生图模型的友好名（确认弹窗展示用；缺省用 id） */
  imageModelLabel?: string;
}

type PanelDialog = 'generate' | 'regenerate' | 'retry' | 'discard' | null;

function FrameSourcePreview({
  assetId,
  timeSec,
  enabled,
  index,
}: {
  assetId: string;
  timeSec: number;
  enabled: boolean;
  index: number;
}) {
  const preview = useFramePreview(assetId || null, timeSec, enabled);
  const [pointer, setPointer] = useState<{ x: number; y: number } | null>(null);
  const [natural, setNatural] = useState<{ width: number; height: number } | null>(null);
  const previewArmed = useHoverPreviewArmed(
    pointer && preview.url ? `frame-source-${assetId}-${timeSec}` : null,
  );
  /* 源帧接口只回 JPEG 字节，宽高要等解码后才知道；拿到后大图按原比例显示，不裁切。 */
  useEffect(() => {
    if (!preview.url) {
      setNatural(null);
      return undefined;
    }
    let cancelled = false;
    const image = new Image();
    image.onload = () => {
      if (!cancelled && image.naturalWidth > 0 && image.naturalHeight > 0) {
        setNatural({ width: image.naturalWidth, height: image.naturalHeight });
      }
    };
    image.src = preview.url;
    return () => {
      cancelled = true;
    };
  }, [preview.url]);
  return (
    <div
      className="w-full"
      onMouseEnter={event =>
        setPointer({ x: event.clientX, y: event.clientY })
      }
      onMouseMove={event =>
        setPointer({ x: event.clientX, y: event.clientY })
      }
      onMouseLeave={() => setPointer(null)}
    >
      <CoverImage
        src={preview.url}
        seed={`frame-source-${assetId}-${timeSec}`}
        alt={`第 ${index + 1} 帧源帧预览`}
        className="aspect-video w-full rounded-lg"
      />
      <HoverPreview
        src={previewArmed && preview.url ? preview.url : undefined}
        name={`第 ${index + 1} 帧源帧`}
        width={natural?.width}
        height={natural?.height}
        pointer={pointer}
      />
    </div>
  );
}

function CandidateTile({
  specKey,
  batchId,
  candidate,
  frameIndex,
  selected,
  disabled,
  onSelect,
}: {
  specKey: string;
  batchId: string;
  candidate: FrameCandidateOut;
  frameIndex: number;
  selected: boolean;
  disabled: boolean;
  onSelect: () => void;
}) {
  const canLoad = candidate.status === 'succeeded' && !disabled;
  const image = useFrameCandidateImage(specKey, batchId, candidate.id, canLoad);
  const [pointer, setPointer] = useState<{ x: number; y: number } | null>(null);
  const label = `第 ${frameIndex + 1} 帧候选 ${(candidate.candidateIndex ?? 0) + 1}`;
  const failed = candidate.status === 'failed';
  const ready = candidate.status === 'succeeded';
  /* 缩略图只有几十像素，看不清要选哪张；悬停够久浮出同一张的大图。
     图片字节已经为缩略图取回（同一个 object URL），不额外发请求。 */
  const previewArmed = useHoverPreviewArmed(pointer && canLoad ? candidate.id : null);
  return (
    <>
      <button
        type="button"
        aria-label={label}
        aria-pressed={selected}
        disabled={disabled || !ready}
        title={
          failed
            ? candidate.error || '候选帧生成失败'
            : ready
              ? selected
                ? '已选中'
                : '选择这张候选帧'
              : '候选帧生成中'
        }
        onClick={onSelect}
        onMouseEnter={event => {
          if (!canLoad) return;
          setPointer({ x: event.clientX, y: event.clientY });
        }}
        onMouseMove={event => {
          if (!canLoad) return;
          setPointer({ x: event.clientX, y: event.clientY });
        }}
        onMouseLeave={() => setPointer(null)}
        className={cn(
          'group relative flex flex-col overflow-hidden rounded-lg border bg-panel text-left transition-all',
          'disabled:cursor-not-allowed disabled:opacity-70',
          selected
            ? 'border-primary ring-2 ring-primary/40'
            : 'border-line-soft hover:border-primary-line',
        )}
      >
        <CoverImage
          src={image.url}
          seed={candidate.id}
          alt={`${label} 预览`}
          className="aspect-[4/3] w-full"
        />
        <span className="flex items-center justify-between gap-1 px-1.5 py-1 text-micro">
          <span className="truncate text-ink-soft">候选 {(candidate.candidateIndex ?? 0) + 1}</span>
          {failed ? (
            <span className="shrink-0 text-danger">失败</span>
          ) : ready ? (
            <span className={cn('shrink-0', selected ? 'text-primary-deep' : 'text-ink-mute')}>
              {selected ? '已选' : '选择'}
            </span>
          ) : (
            <span className="shrink-0 text-ink-mute">生成中</span>
          )}
        </span>
      </button>
      <HoverPreview
        src={previewArmed && canLoad ? image.url : undefined}
        name={label}
        width={candidate.width}
        height={candidate.height}
        pointer={pointer}
      />
    </>
  );
}

/**
 * 模板库帧槽面板：
 * - 每帧展示源帧预览、目标参考图槽名、帧提示词；
 * - 生成前置：所有目标参考图槽已填且必填槽位已填，否则禁用 + 说明；
 * - 确认后创建候选批次（sessionStorage 记录批次 id，刷新可恢复；无则从列表兑底）；
 * - 轮询批次状态、展示候选网格、单选候选（失败不阻断本地选择）、重试失败项、
 *   重新生成与丢弃；过期/丢弃禁用选择并提示。
 */
export function FrameSlotPanel({
  specKey,
  version,
  frameSlots,
  values,
  missing,
  frameSelections,
  onFrameSelectionsChange,
  onBatchChange,
  imageModelLabel,
}: FrameSlotPanelProps) {
  const signature = frameSignature(version);
  const storageKey = frameBatchStorageKey(specKey, version.version, signature);
  const [batchId, setBatchId] = useState<string | null>(() =>
    readStoredBatchId(storageKey),
  );
  const [batch, setBatchState] = useState<FrameBatchOut | null>(null);
  const [deadBatch, setDeadBatch] = useState<FrameBatchOut | null>(null);
  const [listSuspended, setListSuspended] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [dialog, setDialog] = useState<PanelDialog>(null);
  const restoredRef = useRef<string | null>(null);

  /* 模板/版本/帧签名变了：重新按 sessionStorage 初始化（恢复旧批次或从列表兑底）。 */
  useEffect(() => {
    setBatchId(readStoredBatchId(storageKey));
    setBatchState(null);
    setDeadBatch(null);
    setListSuspended(false);
    setNotice('');
    setError('');
    setDialog(null);
    restoredRef.current = null;
  }, [storageKey]);

  const batchQuery = useFrameBatch(specKey, batchId, !!specKey && !!batchId);
  const listQuery = useFrameBatches(
    specKey,
    version.version,
    !!specKey && !batchId && !listSuspended,
  );
  const createMutation = useCreateFrameBatch(specKey);
  const selectMutation = useSelectFrameBatch(specKey);
  const retryMutation = useRetryFrameBatch(specKey);
  const discardMutation = useDiscardFrameBatch(specKey);

  /* sessionStorage 没记录（或旧批次已过期被清掉）→ 从本人未过期批次列表兑底。 */
  useEffect(() => {
    if (batchId || listSuspended || !listQuery.data) return;
    const latest = latestActiveBatch(listQuery.data, version.version);
    if (!latest) return;
    writeStoredBatchId(storageKey, latest.id);
    setBatchId(latest.id);
    setDeadBatch(null);
  }, [batchId, listSuspended, listQuery.data, version.version, storageKey]);

  /* 批次详情回来：正常就同步给父级并回填 selections；已过期/已丢弃/404 清理后兑底。 */
  useEffect(() => {
    if (!batchId) return;
    if (batchQuery.isError) {
      clearStoredBatchId(storageKey);
      setBatchId(null);
      setBatchState(null);
      restoredRef.current = null;
      onBatchChange?.(null);
      return;
    }
    const data = batchQuery.data;
    if (!data) return;
    if (isBatchExpired(data)) {
      clearStoredBatchId(storageKey);
      setDeadBatch(data);
      setBatchId(null);
      setBatchState(null);
      restoredRef.current = null;
      onBatchChange?.(null);
      return;
    }
    setBatchState(data);
    onBatchChange?.(data);
    const marker = `${data.id}:${signature}`;
    if (restoredRef.current !== marker) {
      restoredRef.current = marker;
      const restored = restoreSelections(data, frameSlots);
      if (Object.keys(restored).length > 0) onFrameSelectionsChange(restored);
    }
  }, [
    batchId,
    batchQuery.data,
    batchQuery.isError,
    storageKey,
    signature,
    frameSlots,
    onBatchChange,
    onFrameSelectionsChange,
  ]);

  const displayBatch = batch ?? deadBatch;
  const displayExpired = isBatchExpired(displayBatch);
  const statusText = frameBatchStatusText(displayBatch);
  const progress = frameBatchProgress(displayBatch);
  const retryable = retryableFailedCandidates(batch);
  const candidateCount = version.frameCandidateCount ?? 1;
  const imageModel = version.frameImageModel ?? '';
  const modelLabel = imageModelLabel || imageModel || '未设置';
  const totalJobs = frameSlots.length * candidateCount;

  const targetMissingKeys = useMemo(
    () => missingFrameTargetKeys(frameSlots, values),
    [frameSlots, values],
  );
  const targetLabels = targetMissingKeys.map(
    key => version.slots.find(slot => slot.key === key)?.label?.trim() || key,
  );
  const preconditionMessage = targetMissingKeys.length
    ? `请先为参考图槽位「${targetLabels.join('」「')}」选择素材再生成候选帧`
    : missing.length > 0
      ? '请先填完必填槽位再生成候选帧'
      : '';
  const canGenerate = !preconditionMessage && frameSlots.length > 0 && !!specKey;
  const mutating =
    createMutation.isPending ||
    retryMutation.isPending ||
    discardMutation.isPending;

  /* 已过期/丢弃的批次不再保留选择（父级提交校验因此必拦）。 */
  useEffect(() => {
    if (!displayBatch || !displayExpired) return;
    if (Object.keys(frameSelections).length > 0) onFrameSelectionsChange({});
  }, [displayBatch, displayExpired, frameSelections, onFrameSelectionsChange]);

  if (!frameSlots.length) return null;

  const handleSelect = (frameSlotKey: string, candidate: FrameCandidateOut) => {
    if (!batch || displayExpired || candidate.status !== 'succeeded') return;
    const next = {...frameSelections, [frameSlotKey]: candidate.id};
    onFrameSelectionsChange(next);
    setError('');
    void selectMutation
      .mutateAsync({batchId: batch.id, selections: next})
      .catch((reason: unknown) => {
        setError(
          `选择已记录在本页，但同步到服务端失败：${
            reason instanceof Error ? reason.message : String(reason)
          }`,
        );
      });
  };

  const applyNewBatch = (created: FrameBatchOut) => {
    writeStoredBatchId(storageKey, created.id);
    restoredRef.current = `${created.id}:${signature}`;
    setBatchState(created);
    setBatchId(created.id);
    setDeadBatch(null);
    setListSuspended(false);
    setNotice('');
    setError('');
    setDialog(null);
    onBatchChange?.(created);
    onFrameSelectionsChange({});
  };

  const confirmGenerate = async () => {
    setError('');
    if (dialog === 'regenerate' && batch) {
      try {
        await discardMutation.mutateAsync(batch.id);
      } catch (reason) {
        setError(
          `丢弃旧批次失败：${reason instanceof Error ? reason.message : String(reason)}`,
        );
        setDialog(null);
        return;
      }
    }
    try {
      const created = await createMutation.mutateAsync({
        version: version.version,
        slotValues: frameBatchSlotValues(frameSlots, values),
      });
      applyNewBatch(created);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      if (dialog === 'regenerate') {
        clearStoredBatchId(storageKey);
        setBatchId(null);
        setBatchState(null);
        setDeadBatch(null);
        onBatchChange?.(null);
        onFrameSelectionsChange({});
      }
      setDialog(null);
    }
  };

  const confirmRetry = async () => {
    if (!batch) return;
    const ids = retryable.map(candidate => candidate.id);
    if (!ids.length) {
      setDialog(null);
      return;
    }
    setError('');
    try {
      const updated = await retryMutation.mutateAsync({
        batchId: batch.id,
        candidateIds: ids,
      });
      setBatchState(updated);
      onBatchChange?.(updated);
      setDeadBatch(null);
      setDialog(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setDialog(null);
    }
  };

  const confirmDiscard = async () => {
    if (!batch) return;
    setError('');
    try {
      await discardMutation.mutateAsync(batch.id);
      clearStoredBatchId(storageKey);
      restoredRef.current = null;
      setBatchId(null);
      setBatchState(null);
      setDeadBatch(null);
      setListSuspended(true);
      onBatchChange?.(null);
      onFrameSelectionsChange({});
      setNotice('已丢弃当前候选批次');
      setDialog(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setDialog(null);
    }
  };

  return (
    <div className="flex flex-col gap-3 rounded-xl border border-line-soft bg-panel-soft/60 p-3">
      <div className="flex items-baseline gap-2">
        <span className="text-body font-medium text-ink">帧替换候选</span>
        <span className="text-micro text-ink-mute">
          {frameSlots.length} 帧 × 每帧 {candidateCount} 张候选
        </span>
      </div>

      <div className="flex flex-col gap-2">
        {frameSlots.map((slot, index) => {
          const frame = slot.frame!;
          const targetLabels = frame.targetSlotKeys.map(
            key => version.slots.find(item => item.key === key)?.label?.trim() || key,
          );
          const videoAssetId =
            version.slots.find(item => item.key === frame.videoSlotKey)?.assetId ?? '';
          const frameData = displayBatch?.frames?.find(
            item => item.frameSlotKey === slot.key,
          );
          const candidates = frameData?.candidates ?? [];
          return (
            <div
              key={slot.key}
              data-frame-key={slot.key}
              className="rounded-lg border border-line-soft bg-panel p-2.5"
            >
              <div className="flex items-start gap-2.5">
                <div className="w-24 shrink-0">
                  <FrameSourcePreview
                    assetId={videoAssetId}
                    timeSec={frame.timeSec}
                    enabled={!!videoAssetId}
                    index={index}
                  />
                </div>
                <div className="min-w-0 flex-1 text-meta text-ink-soft">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                    <span className="font-medium text-ink">帧 {index + 1}</span>
                    <span>时间点 {frame.timeSec} 秒</span>
                    <span>目标参考图槽{targetLabels.map(label => `「${label}」`).join('')}</span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-ink">{frame.prompt}</p>
                </div>
              </div>

              {displayBatch && (
                <div className="mt-2 grid grid-cols-3 gap-1.5 sm:grid-cols-3">
                  {candidates.length === 0 ? (
                    <p className="col-span-full text-micro text-ink-mute">
                      {displayExpired ? '候选帧批次已失效' : '候选生成中…'}
                    </p>
                  ) : (
                    candidates.map(candidate => (
                      <CandidateTile
                        key={candidate.id}
                        specKey={specKey}
                        batchId={displayBatch.id}
                        candidate={candidate}
                        frameIndex={index}
                        selected={frameSelections[slot.key] === candidate.id}
                        disabled={displayExpired}
                        onSelect={() => handleSelect(slot.key, candidate)}
                      />
                    ))
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {statusText && (
        <p
          role="status"
          className={cn(
            'rounded-lg border px-2.5 py-1.5 text-meta',
            displayExpired
              ? 'border-warn-line bg-warn-soft text-warn-deep'
              : 'border-line-soft bg-panel text-ink-soft',
          )}
        >
          {statusText}
          {progress.total > 0 && !displayExpired && (
            <span className="ml-1 tabular-nums">
              （{progress.succeeded + progress.failed}/{progress.total}）
            </span>
          )}
          {displayBatch?.error ? `：${displayBatch.error}` : ''}
        </p>
      )}

      {preconditionMessage && (
        <p className="text-meta text-warn-deep" role="note">
          {preconditionMessage}
        </p>
      )}
      {error && (
        <p className="text-meta text-danger" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="text-meta text-ink-mute" role="status">
          {notice}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {!batch ? (
          <Button
            size="sm"
            variant="primary"
            disabled={!canGenerate || mutating}
            onClick={() => setDialog('generate')}
          >
            生成候选帧
          </Button>
        ) : (
          <>
            {retryable.length > 0 && !displayExpired && (
              <Button
                size="sm"
                variant="secondary"
                disabled={mutating}
                onClick={() => setDialog('retry')}
              >
                重试失败项（{retryable.length}）
              </Button>
            )}
            <Button
              size="sm"
              variant="secondary"
              disabled={!canGenerate || mutating}
              onClick={() => setDialog('regenerate')}
            >
              重新生成
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="text-danger hover:bg-danger-soft hover:text-danger"
              disabled={mutating}
              onClick={() => setDialog('discard')}
            >
              丢弃
            </Button>
          </>
        )}
        {displayBatch && !batch && (
          <span className="text-micro text-ink-mute">
            当前无可用批次，可直接重新生成
          </span>
        )}
      </div>

      <ConfirmDialog
        open={dialog === 'generate' || dialog === 'regenerate'}
        title={dialog === 'regenerate' ? '重新生成候选帧？' : '生成候选帧？'}
        description={
          dialog === 'regenerate'
            ? '会先丢弃当前候选批次，再重新生成一批候选帧。'
            : '将生成新的候选帧供本次模板替换选择。'
        }
        details={[
          {label: '帧数', value: `${frameSlots.length} 帧`},
          {label: '候选数', value: `每帧 ${candidateCount} 张`},
          {label: '生图次数', value: `共 ${totalJobs} 次生图`},
          {label: '模型', value: modelLabel},
        ]}
        notice={`将为 ${frameSlots.length} 帧 × ${candidateCount} 张 = 共 ${totalJobs} 次生图（模型：${modelLabel}），会消耗生图额度/费用，不影响个人素材库。`}
        noticeTone="warn"
        confirmLabel={dialog === 'regenerate' ? '重新生成' : '生成候选帧'}
        busy={mutating}
        onCancel={() => setDialog(null)}
        onConfirm={() => void confirmGenerate()}
      />

      <ConfirmDialog
        open={dialog === 'retry'}
        title="重试失败候选？"
        description={`将重新生成 ${retryable.length} 个失败候选帧（上限 ${FRAME_MAX_RETRIES} 次）。`}
        details={[{label: '失败候选', value: `${retryable.length} 个`}]}
        notice="重试会重新调用生图模型，可能再次产生生图额度/费用。"
        noticeTone="warn"
        confirmLabel="重试失败项"
        busy={mutating}
        onCancel={() => setDialog(null)}
        onConfirm={() => void confirmRetry()}
      />

      <ConfirmDialog
        open={dialog === 'discard'}
        title="丢弃候选批次？"
        description="当前批次的候选帧将全部作废并清理存储（不影响个人素材库）。"
        details={[
          {label: '帧数', value: `${frameSlots.length} 帧`},
          {label: '候选', value: `${progress.total} 张`},
        ]}
        confirmTone="danger"
        confirmLabel="丢弃"
        busy={mutating}
        onCancel={() => setDialog(null)}
        onConfirm={() => void confirmDiscard()}
      />
    </div>
  );
}
