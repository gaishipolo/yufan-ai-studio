import { useEffect, useMemo, useRef, useState } from 'react';
import { Wand2 } from 'lucide-react';
import { Button, FormField, Modal, Notice, TextInput } from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import { useCreateScript, useReport } from '@app/entities/teardown/api/teardown.queries';
import { formatClock } from '@app/entities/teardown/model/format';
import {
  MAX_DURATION_SEC,
  MAX_SHOT_SECONDS,
  formatSeconds,
  isContiguousShotIndexes,
  round2,
  shotSeconds,
} from '@app/entities/teardown/model/shotRange';
import { normalizeShotSelection } from '@app/entities/teardown/model/shotClip';
import type { ReportShot } from '@app/entities/teardown/model/types';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

/** 未传镜头编号时的稳定空数组，避免弹窗副作用每次渲染重置表单。 */
const NO_SHOT_IDS: string[] = [];

/**
 * 按镜头复刻弹窗：镜头来自拆解报告页的勾选（跟合并下载共用选区），
 * 这里只填写产品 brief、确认目标时长并发起任务；结果在翻拍片单查看/编辑。
 */
export function ScriptModal({
  open,
  onClose,
  reportId,
  shotIndices,
  shotIds = NO_SHOT_IDS,
}: {
  open: boolean;
  onClose: () => void;
  reportId: string;
  shotIndices: number[];
  shotIds?: string[];
}) {
  const canAnalyze = useCan('teardown:analyze');
  const create = useCreateScript();
  const reportQ = useReport(open ? reportId : undefined);
  const shots = useMemo<ReportShot[]>(
    () => [...(reportQ.data?.result?.shots ?? [])].sort((a, b) => a.index - b.index),
    [reportQ.data],
  );
  const hasIdSelection = shotIds.length > 0;
  const selectedShots = useMemo(() => {
    if (hasIdSelection) {
      const wantedIds = new Set(shotIds);
      return shots.filter((shot) => Boolean(shot.shotId) && wantedIds.has(shot.shotId ?? ''));
    }
    const wanted = new Set(normalizeShotSelection(shotIndices));
    return shots.filter((shot) => wanted.has(shot.index));
  }, [shots, shotIndices, shotIds, hasIdSelection]);
  const selectedIndices = useMemo(
    () => normalizeShotSelection(selectedShots.map((shot) => shot.index)),
    [selectedShots],
  );
  const selectedTotal = useMemo(
    () => round2(selectedShots.reduce((sum, shot) => sum + shotSeconds(shot), 0)),
    [selectedShots],
  );
  const expectedCount = hasIdSelection
    ? new Set(shotIds).size
    : normalizeShotSelection(shotIndices).length;
  const selectionValid =
    expectedCount > 0 &&
    isContiguousShotIndexes(selectedIndices) &&
    selectedShots.length === expectedCount &&
    selectedTotal <= MAX_SHOT_SECONDS + 0.001;

  const [productName, setProductName] = useState('');
  const [sellingPoints, setSellingPoints] = useState('');
  const [audience, setAudience] = useState('');
  const [extra, setExtra] = useState('');
  const [duration, setDuration] = useState('');
  const [error, setError] = useState('');
  const durationTouchedRef = useRef(false);

  useEffect(() => {
    if (!open) return;
    setProductName('');
    setSellingPoints('');
    setAudience('');
    setExtra('');
    setDuration('');
    setError('');
    durationTouchedRef.current = false;
  }, [open, reportId, shotIndices, shotIds]);

  useEffect(() => {
    if (!open || durationTouchedRef.current) return;
    if (!reportQ.data) return;
    if (selectionValid) setDuration(formatSeconds(selectedTotal));
  }, [open, reportQ.data, selectionValid, selectedTotal]);

  const generate = async () => {
    setError('');
    if (reportQ.isLoading) {
      setError('正在加载拆解报告，请稍候');
      return;
    }
    if (!selectionValid) {
      const message =
        selectedTotal > MAX_SHOT_SECONDS + 0.001
          ? `所选镜头合计 ${selectedTotal} 秒，超过 ${MAX_SHOT_SECONDS} 秒上限`
          : '请选择连续且不超过 15 秒的镜头';
      setError(message);
      return;
    }
    const targetSec = Number(duration);
    if (!Number.isFinite(targetSec) || targetSec < 1 || targetSec > MAX_DURATION_SEC) {
      setError(`目标时长需在 1～${MAX_DURATION_SEC} 秒之间`);
      return;
    }
    if (!sellingPoints.trim()) {
      setError('请填写核心卖点');
      return;
    }
    try {
      const res = await create.mutateAsync({
        reportId,
        brief: {
          productName: productName.trim(),
          sellingPoints: sellingPoints.trim(),
          audience: audience.trim(),
          extra: extra.trim(),
          durationSec: round2(targetSec),
          shotIndices: selectedIndices,
          shotIds: selectedShots.map((shot) => shot.shotId ?? '').filter(Boolean),
        },
      });
      if (res.status === 'failed') {
        const message = res.errorMessage || '生成失败，请稍后重试';
        setError(message);
        toast(message, 'error');
        return;
      }
      toast('已开始复刻，可在翻拍片单查看进度', 'success');
      onClose();
    } catch (e) {
      const message = e instanceof Error && e.message ? e.message : '生成失败，请稍后重试';
      setError(message);
      toast(message, 'error');
    }
  };

  const firstIndex = selectedShots[0]?.index;
  const lastIndex = selectedShots[selectedShots.length - 1]?.index;

  return (
    <Modal open={open} onClose={onClose} title="生成同款脚本" width={720}>
      <div className="flex max-h-[72vh] flex-col gap-3 overflow-y-auto p-4.5">
        <section className="rounded-lg border border-line-soft bg-panel-soft/40 px-3 py-2.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta">
            <span className="text-ink-mute">复刻镜头</span>
            {selectedShots.length > 0 ? (
              <>
                <span className="font-medium text-ink">
                  镜 {firstIndex === lastIndex ? firstIndex : `${firstIndex}–${lastIndex}`}
                </span>
                <span className="text-ink-mute">·</span>
                <span className="text-ink-soft">{selectedShots.length} 个镜头</span>
                <span className="text-ink-mute">·</span>
                <span className="font-mono tabular-nums text-ink-soft">
                  合计 {selectedTotal} / {MAX_SHOT_SECONDS} 秒
                </span>
              </>
            ) : (
              <span className="text-danger">未选择镜头</span>
            )}
          </div>
          {selectedShots.length > 0 && (
            <ul className="mt-2 flex flex-col gap-1 text-meta text-ink-soft">
              {selectedShots.map((shot) => (
                <li key={shot.index} className="flex items-baseline gap-2">
                  <span className="w-10 shrink-0 font-medium text-ink">镜 {shot.index}</span>
                  <span className="shrink-0 font-mono text-micro tabular-nums text-ink-mute">
                    {formatClock(shot.startSec)}–{formatClock(shot.endSec)} · {shotSeconds(shot)}s
                  </span>
                  <span className="min-w-0 line-clamp-1">
                    {(shot.transcriptZh || shot.transcriptOriginal || '').trim() || '（无口播）'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="产品 / 品牌" htmlFor="script-product">
            <TextInput
              id="script-product"
              value={productName}
              onChange={(e) => setProductName(e.target.value)}
              placeholder="例如：天火便携灯"
              maxLength={40}
            />
          </FormField>
          <FormField label="目标人群" htmlFor="script-audience">
            <TextInput
              id="script-audience"
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
              placeholder="例如：夜钓、露营人群"
              maxLength={40}
            />
          </FormField>
        </div>
        <FormField label="核心卖点" htmlFor="script-points" required>
          <textarea
            id="script-points"
            rows={2}
            value={sellingPoints}
            onChange={(e) => setSellingPoints(e.target.value)}
            placeholder="用逗号或顿号分隔，例如：轻小便携、亮度高、三档调光"
            className={inputCls}
          />
        </FormField>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <FormField label="额外要求" htmlFor="script-extra" className="sm:col-span-2">
            <TextInput
              id="script-extra"
              value={extra}
              onChange={(e) => setExtra(e.target.value)}
              placeholder="选填，例如：开头更反差"
              maxLength={60}
            />
          </FormField>
          <FormField
            label="目标时长（秒）"
            htmlFor="script-duration"
            hint={`1–${MAX_DURATION_SEC} 秒，默认等于所选镜头合计`}
          >
            <TextInput
              id="script-duration"
              type="number"
              min={1}
              max={MAX_DURATION_SEC}
              step={0.5}
              value={duration}
              onChange={(e) => {
                durationTouchedRef.current = true;
                setDuration(e.target.value);
              }}
            />
          </FormField>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            size="sm"
            icon={<Wand2 size={13} />}
            loading={create.isPending}
            disabled={!canAnalyze || create.isPending}
            title={!canAnalyze ? '需要拆解权限' : undefined}
            onClick={() => void generate()}
          >
            {create.isPending ? '提交中…' : '开始生成'}
          </Button>
          <span className="text-meta text-ink-mute">
            只复刻所选镜头的结构与节奏，不复用原口播原文与素材；生成只产出文字。
          </span>
        </div>

        {error && <Notice tone="error">{error}</Notice>}

        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
        </div>
      </div>
    </Modal>
  );
}
