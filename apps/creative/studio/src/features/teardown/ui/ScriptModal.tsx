import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Copy, Save, Wand2 } from 'lucide-react';
import { Button, ConfirmDialog, FormField, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import { cn } from '@/shared/lib/cn';
import {
  useCreateScript,
  useReport,
  useReportScripts,
  useUpdateScript,
} from '@app/entities/teardown/api/teardown.queries';
import {
  STUDIO_PROMPT_LIMIT,
  buildStudioPrompt,
  formatClock,
  formatDateTime,
} from '@app/entities/teardown/model/format';
import type {
  ReportShot,
  ScriptBody,
  ScriptDraft,
  ScriptStatus,
} from '@app/entities/teardown/model/types';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

function isSucceededDraft(item: ScriptDraft): boolean {
  return item.status === 'succeeded';
}

function isActiveDraftStatus(status: ScriptStatus): boolean {
  return status === 'queued' || status === 'running';
}

const MAX_SHOT_SECONDS = 15;
const MAX_DURATION_SEC = 15;

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

function formatSeconds(value: number): string {
  return String(round2(value));
}

function shotSeconds(shot: ReportShot): number {
  const duration = Number(shot.endSec) - Number(shot.startSec);
  return Number.isFinite(duration) && duration > 0 ? round2(duration) : 0;
}

function rangeTotalFor(shots: ReportShot[], start: number, end: number): number {
  return round2(
    shots
      .filter((shot) => shot.index >= start && shot.index <= end)
      .reduce((sum, shot) => sum + shotSeconds(shot), 0),
  );
}

function validEndsFor(shots: ReportShot[], start: number): number[] {
  const ends: number[] = [];
  let total = 0;
  for (const shot of shots) {
    if (shot.index < start) continue;
    total += shotSeconds(shot);
    if (total > MAX_SHOT_SECONDS + 0.001) break;
    ends.push(shot.index);
  }
  return ends;
}

function defaultShotRange(shots: ReportShot[]): { start: number; end: number } | null {
  const first = shots.find((shot) => shotSeconds(shot) <= MAX_SHOT_SECONDS + 0.001);
  if (!first) return null;
  let total = 0;
  let end = first.index;
  for (const shot of shots) {
    if (shot.index < first.index) continue;
    total += shotSeconds(shot);
    if (total > MAX_SHOT_SECONDS + 0.001) break;
    end = shot.index;
  }
  return { start: first.index, end };
}

function restoreRange(
  shots: ReportShot[],
  indices: number[] | undefined,
): { start: number; end: number } | null {
  if (!indices?.length) return null;
  const wanted = [...new Set(indices)].sort((a, b) => a - b);
  if (wanted[wanted.length - 1] - wanted[0] + 1 !== wanted.length) return null;
  const existing = new Set(shots.map((shot) => shot.index));
  if (!wanted.every((index) => existing.has(index))) return null;
  if (rangeTotalFor(shots, wanted[0], wanted[wanted.length - 1]) > MAX_SHOT_SECONDS + 0.001) {
    return null;
  }
  return { start: wanted[0], end: wanted[wanted.length - 1] };
}

function shotSnippet(shot: ReportShot): string {
  const firstField = Object.values(shot.fields ?? {}).find((value) => value.trim());
  return (shot.transcriptZh || shot.transcriptOriginal || firstField || '').trim();
}

export function ScriptModal({
  open,
  onClose,
  reportId,
  insightNotes,
}: {
  open: boolean;
  onClose: () => void;
  reportId: string;
  insightNotes?: string[];
}) {
  const canAnalyze = useCan('teardown:analyze');
  const canManage = useCan('teardown:manage');
  const create = useCreateScript();
  const update = useUpdateScript();
  const reportQ = useReport(open ? reportId : undefined);
  const shots = useMemo(
    () => [...(reportQ.data?.result?.shots ?? [])].sort((a, b) => a.index - b.index),
    [reportQ.data],
  );

  const [productName, setProductName] = useState('');
  const [sellingPoints, setSellingPoints] = useState('');
  const [audience, setAudience] = useState('');
  const [extra, setExtra] = useState('');
  const [duration, setDuration] = useState('');
  const [shotStart, setShotStart] = useState<number | null>(null);
  const [shotEnd, setShotEnd] = useState<number | null>(null);
  const [draft, setDraft] = useState<ScriptDraft | null>(null);
  const [error, setError] = useState('');
  const [overwriteOpen, setOverwriteOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [activeDraftId, setActiveDraftId] = useState('');
  const [submitted, setSubmitted] = useState<ScriptDraft | null>(null);
  const [copyOpen, setCopyOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const scriptsQ = useReportScripts(reportId, open);
  const queryDrafts = scriptsQ.data;
  /* POST 刚返回的 queued 草稿先本地兜底展示；列表一旦带回同一行就以列表为准 */
  const drafts = useMemo(() => {
    const list = queryDrafts ?? [];
    return submitted && !list.some((d) => d.id === submitted.id) ? [submitted, ...list] : list;
  }, [queryDrafts, submitted]);
  const succeededDrafts = drafts.filter(isSucceededDraft);
  const generating = drafts.some((d) => isActiveDraftStatus(d.status));
  const latestFailed = drafts[0]?.status === 'failed' ? drafts[0] : null;
  const loadedRef = useRef('');
  const rangeInitRef = useRef('');
  const touchedRef = useRef(false);
  const prevStatusesRef = useRef<Record<string, ScriptStatus>>({});

  const applyDraft = useCallback(
    (item: ScriptDraft) => {
      setDraft(item);
      setActiveDraftId(item.id);
      touchedRef.current = false;
      setProductName(item.brief.productName ?? '');
      setSellingPoints(item.brief.sellingPoints ?? '');
      setAudience(item.brief.audience ?? '');
      setExtra(item.brief.extra ?? '');
      const restored = restoreRange(shots, item.brief.shotIndices);
      if (restored) {
        setShotStart(restored.start);
        setShotEnd(restored.end);
      }
      const rawDuration = Number(item.brief.durationSec);
      const fallback = restored
        ? rangeTotalFor(shots, restored.start, restored.end)
        : MAX_SHOT_SECONDS;
      setDuration(
        formatSeconds(
          Number.isFinite(rawDuration) && rawDuration > 0
            ? Math.min(Math.max(rawDuration, 1), MAX_DURATION_SEC)
            : fallback,
        ),
      );
      setError('');
      setCopyOpen(false);
      setCopied(false);
    },
    [shots],
  );

  useEffect(() => {
    if (!open) {
      loadedRef.current = '';
      rangeInitRef.current = '';
      return;
    }
    setProductName('');
    setSellingPoints('');
    setAudience('');
    setExtra('');
    setDuration('');
    setShotStart(null);
    setShotEnd(null);
    setDraft(null);
    setActiveDraftId('');
    setError('');
    touchedRef.current = false;
    loadedRef.current = '';
    rangeInitRef.current = '';
    prevStatusesRef.current = {};
    setSubmitted(null);
    setCopyOpen(false);
    setCopied(false);
  }, [open, reportId]);

  useEffect(() => {
    if (!open) return;
    if (rangeInitRef.current === reportId) return;
    if (!reportQ.data) return;
    rangeInitRef.current = reportId;
    const restored = restoreRange(shots, draft?.brief.shotIndices);
    const range = restored ?? defaultShotRange(shots);
    setShotStart(range?.start ?? null);
    setShotEnd(range?.end ?? null);
    if (range) {
      const rawDuration = Number(draft?.brief.durationSec);
      const total = rangeTotalFor(shots, range.start, range.end);
      setDuration(
        formatSeconds(
          Number.isFinite(rawDuration) && rawDuration > 0
            ? Math.min(Math.max(rawDuration, 1), MAX_DURATION_SEC)
            : total,
        ),
      );
    }
  }, [open, reportId, reportQ.data, shots, draft]);

  useEffect(() => {
    if (!open) return;
    if (loadedRef.current === reportId) return;
    if (scriptsQ.isFetching) return;
    if (!scriptsQ.data && !scriptsQ.isError) return;
    loadedRef.current = reportId;
    if (touchedRef.current) return;
    const latest = (scriptsQ.data ?? []).find(isSucceededDraft);
    if (latest) applyDraft(latest);
  }, [open, reportId, scriptsQ.data, scriptsQ.isError, scriptsQ.isFetching, applyDraft]);

  /* 轮询到草稿从 queued/running 变成 succeeded/failed：完成即刷新编辑区，
     失败落错误提示；用户正在编辑旧草稿时不覆盖输入，只提示去历史草稿查看。 */
  useEffect(() => {
    if (!open || drafts.length === 0) return;
    const prev = prevStatusesRef.current;
    const next: Record<string, ScriptStatus> = {};
    let settledSubmittedId: string | null = null;
    for (const item of drafts) {
      next[item.id] = item.status;
      const before = prev[item.id];
      if (!before || !isActiveDraftStatus(before)) continue;
      if (isActiveDraftStatus(item.status)) continue;
      if (item.id === submitted?.id) settledSubmittedId = item.id;
      if (item.status === 'succeeded') {
        if (!touchedRef.current) {
          applyDraft(item);
          toast('同款脚本已生成，可继续修改', 'success');
        } else {
          toast('同款脚本已生成，可在历史草稿中切换查看', 'success');
        }
      } else if (item.status === 'failed') {
        const message = item.errorMessage || '生成失败，请稍后重试';
        setError(message);
        toast(message, 'error');
      }
    }
    prevStatusesRef.current = next;
    if (settledSubmittedId) setSubmitted(null);
  }, [open, drafts, applyDraft, submitted]);

  const script = draft?.script ?? null;
  const fallbackPrompt = script ? buildStudioPrompt(script, '竖屏 9:16') : '';
  const prompt = script ? script.videoPrompt?.trim() || fallbackPrompt : '';
  const tooLong = prompt.length > STUDIO_PROMPT_LIMIT;
  const referenceSlots = script?.referenceSlots ?? [];

  const startOptions = useMemo(
    () =>
      shots
        .filter((shot) => shotSeconds(shot) <= MAX_SHOT_SECONDS + 0.001)
        .map((shot) => ({
          value: String(shot.index),
          label: `镜 ${shot.index} · ${formatClock(shot.startSec)}–${formatClock(shot.endSec)}`,
        })),
    [shots],
  );
  const endOptions = useMemo(() => {
    if (shotStart == null) return [];
    const byIndex = new Map(shots.map((shot) => [shot.index, shot]));
    return validEndsFor(shots, shotStart).map((index) => ({
      value: String(index),
      label: `镜 ${index} · ${formatClock(byIndex.get(index)?.endSec ?? 0)}`,
    }));
  }, [shots, shotStart]);
  const rangeShots = useMemo(
    () =>
      shotStart == null || shotEnd == null
        ? []
        : shots.filter((shot) => shot.index >= shotStart && shot.index <= shotEnd),
    [shots, shotStart, shotEnd],
  );
  const rangeTotal = useMemo(
    () => round2(rangeShots.reduce((sum, shot) => sum + shotSeconds(shot), 0)),
    [rangeShots],
  );
  const rangeContiguous =
    rangeShots.length > 0 &&
    rangeShots[rangeShots.length - 1].index - rangeShots[0].index + 1 === rangeShots.length;
  const rangeTooLong = rangeTotal > MAX_SHOT_SECONDS + 0.001;

  const applyRange = (start: number, end: number) => {
    touchedRef.current = true;
    setShotStart(start);
    setShotEnd(end);
    setDuration(formatSeconds(rangeTotalFor(shots, start, end)));
  };

  const generate = async () => {
    setError('');
    if (reportQ.isLoading) {
      setError('正在加载拆解镜头，请稍候');
      return;
    }
    if (!rangeContiguous) {
      setError('请选择要复刻的连续镜头');
      return;
    }
    if (rangeTooLong) {
      setError(`所选镜头合计 ${rangeTotal} 秒，超过 ${MAX_SHOT_SECONDS} 秒上限`);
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
          shotIndices: rangeShots.map((shot) => shot.index),
          insightNotes: insightNotes ?? [],
        },
      });
      if (res.status === 'failed') {
        const message = res.errorMessage || '生成失败，请稍后重试';
        setError(message);
        toast(message, 'error');
        return;
      }
      /* 提交时的简报就是基线：之后用户再改表单才算「正在编辑」，完成时才不覆盖 */
      touchedRef.current = false;
      /* 立即进入生成中，并预记状态供轮询到终态时识别完成 */
      prevStatusesRef.current[res.id] = res.status;
      setSubmitted(res);
    } catch (e) {
      const message = e instanceof Error && e.message ? e.message : '生成失败，请稍后重试';
      setError(message);
      setOverwriteOpen(false);
      toast(message, 'error');
    }
  };

  const patchScript = (part: Partial<ScriptBody>) => {
    touchedRef.current = true;
    setCopied(false);
    setDraft((prev) => (prev ? { ...prev, script: { ...prev.script, ...part } } : prev));
  };
  const patchShot = (index: number, part: Partial<ScriptBody['shots'][number]>) => {
    touchedRef.current = true;
    setCopied(false);
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            script: {
              ...prev.script,
              shots: prev.script.shots.map((s, i) => (i === index ? { ...s, ...part } : s)),
            },
          }
        : prev,
    );
  };

  const persist = async (): Promise<ScriptDraft | null> => {
    if (!draft) return null;
    setError('');
    setSaving(true);
    try {
      const res = await update.mutateAsync({ id: draft.id, script: draft.script });
      setDraft(res);
      return res;
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败');
      return null;
    } finally {
      setSaving(false);
    }
  };

  const saveDraft = async () => {
    const res = await persist();
    if (res) toast('脚本草稿已保存', 'success');
  };

  const copyPrompt = async (text: string): Promise<boolean> => {
    try {
      if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) return false;
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      return false;
    }
  };

  const copyForStudio = async () => {
    if (!draft || tooLong) return;
    const res = await persist();
    if (!res) return;
    const text = res.script.videoPrompt?.trim() || buildStudioPrompt(res.script, '竖屏 9:16');
    const ok = await copyPrompt(text);
    setCopyOpen(true);
    setCopied(ok);
    toast(
      ok ? '提示词已复制，可到生成工作台粘贴使用' : '草稿已保存，请手动复制下方提示词到生成工作台',
      ok ? 'success' : 'info',
    );
  };

  return (
    <>
      <Modal open={open} onClose={onClose} title="生成同款脚本" width={880}>
        <div className="flex max-h-[72vh] flex-col gap-3 overflow-y-auto p-4.5">
          {succeededDrafts.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line-soft bg-panel-soft/40 px-3 py-2">
              <span className="text-meta text-ink-mute">历史草稿</span>
              <Select
                aria-label="历史脚本草稿"
                value={activeDraftId}
                onChange={(e) => {
                  const found = succeededDrafts.find((d) => d.id === e.target.value);
                  if (found) applyDraft(found);
                }}
                options={succeededDrafts.map((d) => ({
                  value: d.id,
                  label: (d.script.title || '未命名脚本') + ' · ' + formatDateTime(d.updatedAt),
                }))}
                className="w-72"
              />
              <span className="font-mono text-meta tabular-nums text-ink-mute">
                {succeededDrafts.length} 条
              </span>
            </div>
          )}
          <FormField label="复刻镜头" required>
            {reportQ.isLoading ? (
              <p className="text-meta text-ink-mute">加载镜头中…</p>
            ) : reportQ.isError ? (
              <p className="text-meta text-danger">拆解报告加载失败，无法选择镜头</p>
            ) : shots.length === 0 ? (
              <p className="text-meta text-ink-mute">该报告没有镜头数据</p>
            ) : startOptions.length === 0 ? (
              <p className="text-meta text-danger">没有不超过 {MAX_SHOT_SECONDS} 秒的单个镜头可选</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Select
                    aria-label="起始镜头"
                    value={shotStart == null ? '' : String(shotStart)}
                    options={startOptions}
                    onChange={(e) => {
                      const nextStart = Number(e.target.value);
                      const ends = validEndsFor(shots, nextStart);
                      const end = shotEnd != null && ends.includes(shotEnd) ? shotEnd : nextStart;
                      applyRange(nextStart, end);
                    }}
                    className="w-48"
                  />
                  <span className="text-meta text-ink-mute">到</span>
                  <Select
                    aria-label="结束镜头"
                    value={shotEnd == null ? '' : String(shotEnd)}
                    options={endOptions}
                    onChange={(e) => {
                      if (shotStart == null) return;
                      applyRange(shotStart, Number(e.target.value));
                    }}
                    className="w-48"
                  />
                  <span
                    className={cn(
                      'font-mono text-meta tabular-nums',
                      rangeTooLong ? 'text-danger' : 'text-ink-mute',
                    )}
                  >
                    已选 {rangeShots.length} 镜 · {rangeTotal} / {MAX_SHOT_SECONDS} 秒
                  </span>
                </div>
                {rangeTooLong && (
                  <p className="mt-1 text-meta text-danger">
                    所选镜头合计 {rangeTotal} 秒，超过 {MAX_SHOT_SECONDS} 秒上限
                  </p>
                )}
                <ul
                  aria-label="报告镜头列表"
                  className="mt-2 flex max-h-36 flex-col gap-1 overflow-y-auto rounded-md border border-line-soft bg-panel p-1.5"
                >
                  {shots.map((shot) => {
                    const selected =
                      shotStart != null &&
                      shotEnd != null &&
                      shot.index >= shotStart &&
                      shot.index <= shotEnd;
                    const snippet = shotSnippet(shot);
                    return (
                      <li
                        key={shot.index}
                        className={cn(
                          'flex items-baseline gap-2 rounded px-1.5 py-1 text-meta',
                          selected ? 'bg-primary-soft/30 text-ink' : 'text-ink-mute',
                        )}
                      >
                        <span className="w-9 shrink-0 font-medium">镜 {shot.index}</span>
                        <span className="shrink-0 font-mono text-micro tabular-nums">
                          {formatClock(shot.startSec)}–{formatClock(shot.endSec)}
                        </span>
                        <span className="shrink-0 font-mono text-micro tabular-nums">
                          {shotSeconds(shot)}s
                        </span>
                        <span className="min-w-0 line-clamp-1">{snippet || '（无口播）'}</span>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </FormField>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField label="产品 / 品牌" htmlFor="script-product">
              <TextInput
                id="script-product"
                value={productName}
                onChange={(e) => {
                  touchedRef.current = true;
                  setProductName(e.target.value);
                }}
                placeholder="例如：天火便携灯"
                maxLength={40}
              />
            </FormField>
            <FormField label="目标人群" htmlFor="script-audience">
              <TextInput
                id="script-audience"
                value={audience}
                onChange={(e) => {
                  touchedRef.current = true;
                  setAudience(e.target.value);
                }}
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
              onChange={(e) => {
                touchedRef.current = true;
                setSellingPoints(e.target.value);
              }}
              placeholder="用逗号或顿号分隔，例如：轻小便携、亮度高、三档调光"
              className={inputCls}
            />
          </FormField>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <FormField label="额外要求" htmlFor="script-extra" className="sm:col-span-2">
              <TextInput
                id="script-extra"
                value={extra}
                onChange={(e) => {
                  touchedRef.current = true;
                  setExtra(e.target.value);
                }}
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
                  touchedRef.current = true;
                  setDuration(e.target.value);
                }}
              />
            </FormField>
          </div>
          {insightNotes && insightNotes.length > 0 && (
            <div className="rounded-lg border border-line-soft bg-panel-soft/40 px-3 py-2">
              <p className="text-meta text-ink-mute">已带入 AI 洞察（{insightNotes.length} 条）</p>
              <ul className="mt-1 flex list-disc flex-col gap-1 pl-4 text-meta leading-relaxed text-ink-soft">
                {insightNotes.map((note, i) => (
                  <li key={i} className="line-clamp-2" title={note}>
                    {note}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              size="sm"
              icon={<Wand2 size={13} />}
              loading={create.isPending || generating}
              disabled={!canAnalyze || generating || create.isPending}
              title={!canAnalyze ? '需要拆解权限' : undefined}
              onClick={() => {
                if (draft) setOverwriteOpen(true);
                else void generate();
              }}
            >
              {create.isPending || generating ? '正在生成…' : draft ? '按当前简报重写' : '生成脚本'}
            </Button>
            <span className="text-meta text-ink-mute">只复刻所选镜头的结构与节奏，不复用原口播原文与素材；生成只产出文字。</span>
          </div>

          {generating && (
            <Notice tone="info">
              正在生成脚本与详细提示词（约 1 分钟）；可以关闭弹窗或刷新页面，任务在后台继续，完成后新草稿会出现在历史草稿中。
            </Notice>
          )}
          {!generating && latestFailed && !error && (
            <Notice tone="error">上次生成失败：{latestFailed.errorMessage || '请稍后重试'}</Notice>
          )}
          {error && <Notice tone="error">{error}</Notice>}

          {draft && script && (
            <section className="rounded-lg border border-line bg-panel-soft/40 p-3">
              <FormField label="脚本标题" htmlFor="script-title">
                <TextInput
                  id="script-title"
                  value={script.title}
                  onChange={(e) => patchScript({ title: e.target.value })}
                  maxLength={80}
                />
              </FormField>
              {script.summary && <p className="mt-2 text-meta leading-relaxed text-ink-mute">{script.summary}</p>}

              <div className="mt-3 flex flex-col gap-2.5">
                {script.shots.map((shot, i) => (
                  <div key={shot.index} className="rounded-lg border border-line-soft bg-panel p-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-medium text-ink">镜 {shot.index}</span>
                      <label className="flex items-center gap-1 text-meta text-ink-mute" htmlFor={'shot-dur-' + i}>
                        时长
                        <TextInput
                          id={'shot-dur-' + i}
                          type="number"
                          step="0.5"
                          min="1"
                          className="h-7 w-16 px-2 text-xs"
                          value={shot.durationSec}
                          onChange={(e) => patchShot(i, { durationSec: Number(e.target.value) || 1 })}
                        />
                        秒
                      </label>
                    </div>
                    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <FormField label="口播文案" htmlFor={'shot-voice-' + i}>
                        <textarea
                          id={'shot-voice-' + i}
                          rows={2}
                          value={shot.voiceover}
                          onChange={(e) => patchShot(i, { voiceover: e.target.value })}
                          className={inputCls}
                        />
                      </FormField>
                      <FormField label="画面提示词" htmlFor={'shot-visual-' + i}>
                        <textarea
                          id={'shot-visual-' + i}
                          rows={2}
                          value={shot.visualPrompt}
                          onChange={(e) => patchShot(i, { visualPrompt: e.target.value })}
                          className={inputCls}
                        />
                      </FormField>
                    </div>
                  </div>
                ))}
              </div>

              <div className="mt-3 border-t border-line-soft pt-2.5">
                <FormField label="详细提示词" htmlFor="script-video-prompt">
                  <textarea
                    id="script-video-prompt"
                    rows={10}
                    value={script.videoPrompt ?? ''}
                    onChange={(e) => patchScript({ videoPrompt: e.target.value })}
                    placeholder="生成后按分段格式展示，可继续编辑；留空则回退使用上方分镜拼接的提示词"
                    maxLength={8000}
                    className={inputCls}
                  />
                </FormField>
                {referenceSlots.length > 0 && (
                  <div className="mt-2 flex flex-col gap-1.5">
                    <span className="text-meta text-ink-mute">参考图清单</span>
                    <div className="flex min-w-0 flex-col gap-1.5">
                      {referenceSlots.map((slot) => (
                        <span
                          key={slot.index}
                          className="inline-flex max-w-full min-w-0 items-start rounded-xs border border-line-soft bg-panel-soft px-1.5 py-px text-left text-meta leading-[16px] text-ink-soft"
                        >
                          <span className="min-w-0 break-words">
                            {`参考图${slot.index} · ${slot.role}${slot.note ? '：' + slot.note : ''}`}
                          </span>
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line-soft pt-2.5">
                <span className={tooLong ? 'font-mono text-meta text-danger' : 'font-mono text-meta text-ink-mute'}>
                  提示词 {prompt.length} / {STUDIO_PROMPT_LIMIT} 字
                </span>
                {tooLong && (
                  <span className="inline-flex items-center gap-1 text-meta text-danger">
                    <AlertTriangle size={12} /> 超过生成工作台上限，请精简口播或画面描述
                  </span>
                )}
              </div>
            </section>
          )}

          {copyOpen && draft && (
            <section className="rounded-lg border border-primary-line bg-primary-soft/20 p-3">
              <Notice tone="info">
                生成工作台在独立应用，当前页面不自动跳转；请到生成工作台新建视频，粘贴下方提示词并按参考图清单添加参考图。
              </Notice>
              <FormField label="待粘贴提示词" htmlFor="script-copy-prompt" className="mt-2">
                <textarea
                  id="script-copy-prompt"
                  readOnly
                  rows={5}
                  value={prompt}
                  className={inputCls + ' font-mono text-meta'}
                />
              </FormField>
              {copied && <p className="mt-1 text-meta text-ok-deep">已复制到剪贴板</p>}
            </section>
          )}

          <div className="sticky bottom-0 flex flex-wrap items-center justify-end gap-2 border-t border-line-soft bg-panel pt-3">
            <Button size="sm" variant="ghost" onClick={onClose}>
              关闭
            </Button>
            <Button
              size="sm"
              icon={<Save size={13} />}
              loading={saving}
              disabled={!draft || !canManage}
              title={!canManage ? '需要管理权限' : undefined}
              onClick={() => void saveDraft()}
            >
              保存草稿
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon={<Copy size={13} />}
              loading={saving}
              disabled={!draft || tooLong || !canManage}
              title={!canManage ? '需要管理权限' : undefined}
              onClick={() => void copyForStudio()}
            >
              复制提示词
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={overwriteOpen}
        title="按当前简报重写脚本？"
        description="会生成一条新草稿并替换下方编辑区内容，旧草稿保留在历史草稿中。"
        confirmLabel="重写"
        onCancel={() => setOverwriteOpen(false)}
        onConfirm={() => {
          setOverwriteOpen(false);
          void generate();
        }}
      />
    </>
  );
}
