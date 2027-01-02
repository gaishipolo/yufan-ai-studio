import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Download, ExternalLink } from 'lucide-react';
import type { DeliverableDetailOut } from '@/shared/api/schema';
import {
  Button,
  Chip,
  ErrorState,
  Notice,
  Panel,
  PanelHeader,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useDeliverable,
  useDownloadDeliverableFile,
  useUpdateDeliverable,
  useUploadDeliverableFile,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { formatRange, segmentLabel } from '@app/features/teardown/content-scripts/meta';
import { submissionStatusMeta } from '@app/features/teardown/compliance/meta';
import { commentLocation, reviewStatusMeta } from '@app/features/teardown/reviews/meta';
import {
  segmentMethodLabel,
  segmentStatusMeta,
  workOrderStatusMeta,
} from '@app/features/teardown/work-orders/meta';
import {
  ACTUAL_METHOD_OPTIONS,
  actualMethodMeta,
  formatDuration,
} from './meta';

export default function DeliverableDetailPage({ deliverableId }: { deliverableId: string }) {
  const q = useDeliverable(deliverableId);
  if (q.isLoading) {
    return (
      <TeardownShell>
        <div className="flex flex-col gap-3">
          <Skeleton className="h-10 w-64" />
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </TeardownShell>
    );
  }
  if (q.isError) {
    return (
      <TeardownShell>
        <ErrorState title="成片加载失败" error={q.error} onRetry={() => void q.refetch()} />
      </TeardownShell>
    );
  }
  if (!q.data) return null;
  return (
    <TeardownShell>
      <DeliverableDetailBody key={q.data.id} data={q.data} />
    </TeardownShell>
  );
}

function DeliverableDetailBody({ data }: { data: DeliverableDetailOut }) {
  const navigate = useNavigate();
  const canProduce = useCan('teardown:produce');
  const update = useUpdateDeliverable();
  const upload = useUploadDeliverableFile();
  const download = useDownloadDeliverableFile();
  const [linkUrl, setLinkUrl] = useState(data.linkUrl ?? '');
  const [actualMethod, setActualMethod] = useState(data.actualMethod ?? 'mixcut');
  const [durationText, setDurationText] = useState(
    data.durationSec != null ? String(data.durationSec) : '',
  );
  const [note, setNote] = useState(data.note ?? '');
  const [newFile, setNewFile] = useState<File | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const methodMeta = actualMethodMeta(data.actualMethod);
  const lineage = data.lineage;

  const save = async () => {
    if (!canProduce) return;
    const link = linkUrl.trim();
    const hasFile = Boolean(data.storageKey) || Boolean(newFile);
    if (!link && !hasFile) {
      setError('成片链接和上传文件至少填一个');
      return;
    }
    let duration: number | null = null;
    if (durationText.trim()) {
      const value = Number(durationText);
      if (!Number.isFinite(value) || value < 0) {
        setError('时长应为不小于 0 的数字');
        return;
      }
      duration = value;
    }
    setError('');
    setBusy(true);
    try {
      let storageKey = data.storageKey ?? '';
      let fileName = data.fileName ?? '';
      if (newFile) {
        const uploaded = await upload.mutateAsync(newFile);
        storageKey = uploaded.storageKey;
        fileName = uploaded.fileName ?? newFile.name;
      }
      await update.mutateAsync({
        id: data.id,
        body: {
          linkUrl: link,
          storageKey,
          fileName,
          actualMethod: actualMethod as 'mixcut' | 'live' | 'aigc' | 'other',
          durationSec: duration,
          note: note.trim(),
        },
      });
      setNewFile(null);
      toast('已保存成片', 'success');
    } catch (e) {
      const message = e instanceof Error ? e.message : '保存成片失败';
      setError(message);
      toast(message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const runDownload = async () => {
    try {
      const blob = await download.mutateAsync(data.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = data.fileName || `${data.code}.mp4`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast(e instanceof Error ? e.message : '下载成片文件失败', 'error');
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start gap-2">
        <Button
          size="sm"
          variant="ghost"
          icon={<ArrowLeft size={13} />}
          onClick={() => navigate('/teardown/deliverables')}
        >
          返回列表
        </Button>
        <div className="min-w-0 flex-1">
          <h1 className="text-h1 font-serif font-light leading-[1.12] tracking-[-.01em] text-ink">
            {data.code} · {data.scriptTitle || '未命名脚本'} · v{data.versionNo ?? 0}
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-meta text-ink-mute">
            <Chip tone={methodMeta.tone}>{methodMeta.label}</Chip>
            {data.durationSec != null && <span>{formatDuration(data.durationSec)}</span>}
            {data.deliveredByName && <span>{data.deliveredByName} 回填</span>}
            {data.deliveredAt && <span>{formatDateTime(data.deliveredAt)}</span>}
            {data.workOrderCode && <span className="font-mono">{data.workOrderCode}</span>}
            {data.frameworkCode && (
              <span className="font-mono text-ink-soft">{data.frameworkCode}</span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {data.workOrderId && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => navigate(`/teardown/work-orders/${encodeURIComponent(data.workOrderId)}`)}
            >
              查看制作单
            </Button>
          )}
          {data.linkUrl && (
            <a
              href={data.linkUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-line-soft px-3 text-xs text-ink-soft transition-colors hover:bg-panel-soft hover:text-ink"
            >
              <ExternalLink size={13} />
              打开成片链接
            </a>
          )}
          {data.storageKey && (
            <Button
              size="sm"
              variant="secondary"
              icon={<Download size={13} />}
              loading={download.isPending}
              onClick={() => void runDownload()}
            >
              下载成片文件
            </Button>
          )}
        </div>
      </div>

      {!canProduce && (
        <Notice tone="info">只读：当前账号没有成片回填权限（teardown:produce）。</Notice>
      )}

      <Panel>
        <PanelHeader title="成片信息" meta={data.code} />
        <div className="grid gap-2 sm:grid-cols-2">
          <div>
            <p className="text-meta text-ink-mute">成片链接</p>
            <TextInput
              aria-label="成片链接"
              value={linkUrl}
              disabled={!canProduce}
              onChange={(e) => setLinkUrl(e.target.value)}
              maxLength={1000}
              placeholder="https://…"
              className="mt-1"
            />
          </div>
          <div>
            <p className="text-meta text-ink-mute">实际做法</p>
            <Select
              aria-label="实际做法"
              value={actualMethod}
              disabled={!canProduce}
              options={ACTUAL_METHOD_OPTIONS}
              onChange={(e) => setActualMethod(e.target.value)}
              className="mt-1"
            />
          </div>
          <div>
            <p className="text-meta text-ink-mute">成片时长（秒）</p>
            <TextInput
              aria-label="成片时长（秒）"
              type="number"
              min={0}
              step={0.1}
              value={durationText}
              disabled={!canProduce}
              onChange={(e) => setDurationText(e.target.value)}
              className="mt-1"
            />
          </div>
          <div>
            <p className="text-meta text-ink-mute">成片备注</p>
            <TextInput
              aria-label="成片备注"
              value={note}
              disabled={!canProduce}
              onChange={(e) => setNote(e.target.value)}
              maxLength={500}
              className="mt-1"
            />
          </div>
        </div>
        <div className="mt-2">
          {data.storageKey && (
            <p className="text-meta text-ink-mute">
              当前文件：{data.fileName || data.storageKey}
            </p>
          )}
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <input
              type="file"
              aria-label="更换成片文件"
              accept="video/*,.mp4,.mov,.m4v"
              disabled={!canProduce}
              onChange={(e) => setNewFile(e.target.files?.[0] ?? null)}
              className="text-xs text-ink"
            />
            {newFile && <span className="text-meta text-ink-mute">待上传：{newFile.name}</span>}
          </div>
        </div>
        {error && (
          <p role="alert" className="mt-2 text-meta text-danger">
            {error}
          </p>
        )}
        {canProduce && (
          <div className="mt-3 flex justify-end">
            <Button
              size="sm"
              variant="primary"
              loading={busy || update.isPending}
              onClick={() => void save()}
            >
              保存修改
            </Button>
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader title="来源谱系" meta="F → W → P → Q → S·v → 对标" />
        <div className="flex flex-col gap-3">
          {lineage?.workOrder && (
            <section>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xs font-medium text-ink">制作单 W</h3>
                <span className="font-mono text-meta text-ink-mute">
                  {lineage.workOrder.code}
                </span>
                <Chip tone={workOrderStatusMeta(lineage.workOrder.status).tone}>
                  {workOrderStatusMeta(lineage.workOrder.status).label}
                </Chip>
                {lineage.workOrder.ownerName && (
                  <span className="text-meta text-ink-mute">下单：{lineage.workOrder.ownerName}</span>
                )}
                {lineage.workOrder.dueAt && (
                  <span className="text-meta text-ink-mute">交期 {lineage.workOrder.dueAt}</span>
                )}
              </div>
              {lineage.workOrder.note && (
                <p className="mt-1 text-meta text-ink-soft">{lineage.workOrder.note}</p>
              )}
              <ul className="mt-1.5 flex flex-col gap-1">
                {(lineage.workOrder.segments ?? []).map((seg) => (
                  <li
                    key={`${seg.segmentKey}·${seg.seq}`}
                    className="flex flex-wrap items-center gap-x-2 text-meta text-ink-soft"
                  >
                    <span className="font-mono text-ink-mute">{seg.segmentKey}</span>
                    <span>{seg.title}</span>
                    <span>{segmentMethodLabel(seg.method)}</span>
                    {seg.assigneeId && <span>{seg.assigneeId}</span>}
                    <span>{segmentStatusMeta(seg.status).label}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {lineage?.reviewOrder && (
            <section className="border-t border-line-soft pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xs font-medium text-ink">审稿单 P</h3>
                <span className="font-mono text-meta text-ink-mute">
                  {lineage.reviewOrder.code}
                </span>
                <Chip tone={reviewStatusMeta(lineage.reviewOrder.status).tone}>
                  {reviewStatusMeta(lineage.reviewOrder.status).label}
                </Chip>
                <span className="text-meta text-ink-mute">
                  第 {lineage.reviewOrder.roundNo ?? 1} 轮
                </span>
                {lineage.reviewOrder.assigneeName && (
                  <span className="text-meta text-ink-mute">
                    审稿人：{lineage.reviewOrder.assigneeName}
                  </span>
                )}
                {lineage.reviewOrder.finishedAt && (
                  <span className="text-meta text-ink-mute">
                    {formatDateTime(lineage.reviewOrder.finishedAt)}
                  </span>
                )}
              </div>
              {lineage.reviewOrder.summaryNote && (
                <p className="mt-1 text-meta text-ink-soft">{lineage.reviewOrder.summaryNote}</p>
              )}
              {(lineage.reviewOrder.comments ?? []).length > 0 && (
                <ul className="mt-1.5 flex flex-col gap-1">
                  {(lineage.reviewOrder.comments ?? []).map((comment) => (
                    <li key={comment.id} className="text-meta leading-relaxed text-ink-soft">
                      <span className="font-medium text-ink">{commentLocation(comment)}</span>
                      <span className="ml-1">问题：{comment.issue}</span>
                      {comment.suggestion && (
                        <span className="block text-ink-mute">建议：{comment.suggestion}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {lineage?.submission && (
            <section className="border-t border-line-soft pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xs font-medium text-ink">送审单 Q</h3>
                <span className="font-mono text-meta text-ink-mute">
                  {lineage.submission.code}
                </span>
                <Chip tone={submissionStatusMeta(lineage.submission.status).tone}>
                  {submissionStatusMeta(lineage.submission.status).label}
                </Chip>
                {[lineage.submission.platform, lineage.submission.account]
                  .filter(Boolean)
                  .join(' / ') && (
                  <span className="text-meta text-ink-mute">
                    {[lineage.submission.platform, lineage.submission.account]
                      .filter(Boolean)
                      .join(' / ')}
                  </span>
                )}
              </div>
            </section>
          )}

          {lineage?.script && lineage.version && (
            <section className="border-t border-line-soft pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xs font-medium text-ink">脚本版本 S·v</h3>
                <span className="font-mono text-meta text-ink-mute">
                  {lineage.script.title} · v{lineage.version.versionNo ?? 0}
                </span>
                {lineage.version.frameworkCode && (
                  <Chip className="font-mono">{lineage.version.frameworkCode}</Chip>
                )}
                {lineage.script.ownerName && (
                  <span className="text-meta text-ink-mute">
                    {lineage.script.ownerName}
                  </span>
                )}
                {lineage.script.category && (
                  <span className="text-meta text-ink-mute">{lineage.script.category}</span>
                )}
              </div>
              <ul className="mt-2 flex flex-col gap-2">
                {(lineage.version.segments ?? []).map((seg, index) => (
                  <li
                    key={`${seg.key ?? ''}-${index}`}
                    className="rounded-md border border-line-soft px-2.5 py-2"
                  >
                    <p className="text-meta text-ink-soft">
                      <span className="font-mono text-ink-mute">{seg.key}</span>
                      <span className="ml-1.5 font-medium text-ink">
                        {segmentLabel(seg.key)}
                      </span>
                    </p>
                    <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-ink">
                      {seg.content || '—'}
                    </p>
                    <p className="mt-1 flex flex-wrap gap-x-2 text-meta text-ink-mute">
                      {seg.visual && <span>画面：{seg.visual}</span>}
                      {seg.subtitle && <span>字幕：{seg.subtitle}</span>}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="border-t border-line-soft pt-3">
            <h3 className="text-xs font-medium text-ink">对标拆解引用</h3>
            {(lineage?.references ?? []).length === 0 ? (
              <p className="mt-1.5 text-meta text-ink-mute">还没有对标引用。</p>
            ) : (
              <ul className="mt-1.5 flex flex-col gap-1.5">
                {(lineage?.references ?? []).map((ref, index) => (
                  <li
                    key={`${ref.itemId ?? ''}|${ref.segmentIndex ?? 0}|${ref.shotId ?? ''}|${index}`}
                    className="rounded-md border border-line-soft bg-panel-soft/40 px-2.5 py-2 text-meta"
                  >
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-ink-soft">
                      <span className="font-medium text-ink">
                        {ref.label || '未命名段落'}
                      </span>
                      <span className="font-mono tabular-nums text-ink-mute">
                        {formatRange(ref.startSec, ref.endSec)}
                      </span>
                      {ref.itemTitle && <span>{ref.itemTitle}</span>}
                      {ref.shotId && (
                        <span className="font-mono text-ink-mute">镜头 {ref.shotId}</span>
                      )}
                    </div>
                    {ref.excerpt && (
                      <p className="mt-0.5 leading-relaxed text-ink-soft">{ref.excerpt}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </Panel>
    </div>
  );
}
