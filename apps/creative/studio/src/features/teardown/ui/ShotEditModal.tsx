import { useEffect, useRef, useState } from 'react';
import { Pencil, RotateCcw, Save, Scissors } from 'lucide-react';
import { Button, FormField, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useReportOriginals,
  useResplitReport,
  useRestoreReport,
  useReviseReport,
} from '@app/entities/teardown/api/teardown.queries';
import { formatRange, formatSec } from '@app/entities/teardown/model/format';
import { round2 } from '@app/entities/teardown/model/shotRange';
import { lineSpeakerLabel } from '@app/entities/teardown/model/transcriptLines';
import type {
  ReportRestoreInput,
  ReportRevisionInput,
  ReportRevisionShotInput,
  ReportShot,
  TeardownReportView,
} from '@app/entities/teardown/model/types';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

const MAX_BREAKPOINTS = 4;
const MIN_BREAKPOINT_GAP = 0.1;

function originalText(value: string | string[] | null): string {
  if (Array.isArray(value)) return value.length > 0 ? value.join('、') : '（空）';
  return value && value.trim() ? value : '（空）';
}

function OriginalRow({
  text,
  busy,
  onRestore,
}: {
  text: string;
  busy: boolean;
  onRestore: () => void;
}) {
  return (
    <div className="mt-1 flex items-start gap-2 rounded-md border border-line-soft bg-panel-soft/50 px-2 py-1.5 text-meta leading-relaxed text-ink-mute">
      <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">AI 原值：{text}</span>
      <Button
        size="sm"
        variant="ghost"
        icon={<RotateCcw size={11} />}
        loading={busy}
        onClick={onRestore}
        className="shrink-0"
      >
        恢复
      </Button>
    </div>
  );
}

/** 单个镜头编辑：逐镜头字段/卖点/画面文字/逐句说话人修订 + 按断点重新拆解镜头。 */
export function ShotEditModal({
  open,
  onClose,
  report,
  shot,
  videoUrl = '',
  onSaved,
  onResplitStarted,
}: {
  open: boolean;
  onClose: () => void;
  report: TeardownReportView;
  shot: ReportShot;
  videoUrl?: string;
  onSaved: (updated: TeardownReportView) => void;
  onResplitStarted: (updated: TeardownReportView) => void;
}) {
  const revise = useReviseReport();
  const restore = useRestoreReport();
  const resplit = useResplitReport();
  const originalsQ = useReportOriginals(report.id, open);
  const originals = originalsQ.data;
  const result = report.result;
  const shotOrig = originals?.shots[String(shot.index)];
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const [fields, setFields] = useState<Record<string, string>>({ ...shot.fields });
  const [proven, setProven] = useState(shot.provenSellingPoints ?? '');
  const [onScreen, setOnScreen] = useState(shot.onScreenText.join('\n'));
  const [speakers, setSpeakers] = useState<Record<number, string>>({});
  const [previewTime, setPreviewTime] = useState(shot.startSec);
  const [breakpoints, setBreakpoints] = useState<number[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [bpError, setBpError] = useState('');
  const [error, setError] = useState('');
  const [restoringKey, setRestoringKey] = useState<string | null>(null);

  const applyShotDrafts = (target: ReportShot) => {
    setFields({ ...target.fields });
    setProven(target.provenSellingPoints ?? '');
    setOnScreen(target.onScreenText.join('\n'));
    setSpeakers(
      Object.fromEntries(
        (target.transcriptLines ?? []).map((line, index) => [index, lineSpeakerLabel(line)]),
      ),
    );
  };

  useEffect(() => {
    if (!open) return;
    applyShotDrafts(shot);
    setPreviewTime(shot.startSec);
    setBreakpoints([]);
    setConfirming(false);
    setBpError('');
    setError('');
    // 仅在切换报告/镜头或重新打开时重置草稿
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, report.id, shot.index]);

  if (!result) return null;

  const seekPreview = (next: number) => {
    const clamped = Math.min(shot.endSec, Math.max(shot.startSec, round2(next)));
    setPreviewTime(clamped);
    const video = videoRef.current;
    if (video) {
      try {
        video.currentTime = clamped;
      } catch {
        // 无视频实现的环境（如测试）忽略
      }
    }
  };

  const addBreakpoint = () => {
    const t = round2(previewTime);
    if (breakpoints.length >= MAX_BREAKPOINTS) {
      setBpError(`最多设置 ${MAX_BREAKPOINTS} 个断点（最多拆成 ${MAX_BREAKPOINTS + 1} 个镜头）`);
      return;
    }
    if (
      t < round2(shot.startSec + MIN_BREAKPOINT_GAP) - 1e-9 ||
      t > round2(shot.endSec - MIN_BREAKPOINT_GAP) + 1e-9
    ) {
      setBpError(`断点需在镜头内，距离镜头两端至少 ${MIN_BREAKPOINT_GAP} 秒`);
      return;
    }
    if (breakpoints.some((bp) => Math.abs(bp - t) < MIN_BREAKPOINT_GAP - 1e-9)) {
      setBpError(`断点之间至少间隔 ${MIN_BREAKPOINT_GAP} 秒`);
      return;
    }
    setBreakpoints((prev) => [...prev, t].sort((a, b) => a - b));
    setConfirming(false);
    setBpError('');
  };

  const removeBreakpoint = (target: number) => {
    setBreakpoints((prev) => prev.filter((bp) => bp !== target));
    setConfirming(false);
    setBpError('');
  };

  const doRestore = async (key: string, restoreBody: ReportRestoreInput) => {
    setError('');
    setRestoringKey(key);
    try {
      const updated = await restore.mutateAsync({ reportId: report.id, restore: restoreBody });
      const updatedShot = updated.result?.shots.find((s) => s.index === shot.index);
      if (updatedShot) applyShotDrafts(updatedShot);
      onSaved(updated);
      toast('已恢复 AI 原值', 'success');
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '恢复 AI 原值失败，请稍后重试');
    } finally {
      setRestoringKey(null);
    }
  };

  const buildPatch = (): ReportRevisionShotInput | null => {
    const patch: ReportRevisionShotInput = { shotIndex: shot.index };
    const specKeys = report.templateSnapshot.shotFields.map((f) => f.key);
    const fieldChanges: Record<string, string> = {};
    for (const key of specKeys) {
      const before = (shot.fields[key] ?? '').trim();
      const after = (fields[key] ?? '').trim();
      if (after !== before) fieldChanges[key] = after;
    }
    if (Object.keys(fieldChanges).length > 0) patch.fields = fieldChanges;
    if (proven.trim() !== (shot.provenSellingPoints ?? '').trim()) {
      patch.provenSellingPoints = proven.trim();
    }
    const beforeOnScreen = shot.onScreenText.map((t) => t.trim()).filter(Boolean);
    const afterOnScreen = onScreen
      .split('\n')
      .map((t) => t.trim())
      .filter(Boolean);
    if (afterOnScreen.join('\n') !== beforeOnScreen.join('\n')) {
      patch.onScreenText = afterOnScreen;
    }
    const speakerChanges: NonNullable<ReportRevisionShotInput['transcriptSpeakers']> = [];
    (shot.transcriptLines ?? []).forEach((line, lineIndex) => {
      const before = lineSpeakerLabel(line).trim();
      const after = (speakers[lineIndex] ?? '').trim();
      if (after !== before) speakerChanges.push({ lineIndex, speaker: after });
    });
    if (speakerChanges.length > 0) patch.transcriptSpeakers = speakerChanges;
    if (
      patch.fields ||
      patch.provenSellingPoints !== undefined ||
      patch.onScreenText !== undefined ||
      patch.transcriptSpeakers !== undefined
    ) {
      return patch;
    }
    return null;
  };

  const submit = async () => {
    setError('');
    const patch = buildPatch();
    if (!patch) {
      setError('没有修改内容');
      return;
    }
    const revision: ReportRevisionInput = { shots: [patch] };
    try {
      const updated = await revise.mutateAsync({ reportId: report.id, revision });
      toast('镜头修订已保存', 'success');
      onSaved(updated);
      onClose();
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '保存修订失败，请稍后重试');
    }
  };

  const confirmResplit = async () => {
    setError('');
    const shotId = (shot.shotId ?? '').trim();
    if (!shotId || breakpoints.length < 1) return;
    try {
      const updated = await resplit.mutateAsync({
        reportId: report.id,
        shotId,
        breakpoints: [...breakpoints].sort((a, b) => a - b),
      });
      toast('已开始重新拆解该镜头', 'success');
      onResplitStarted(updated);
      onClose();
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '重新拆解失败，请稍后重试');
    }
  };

  const canAddBreakpoint = breakpoints.length < MAX_BREAKPOINTS;
  const canResplit = Boolean(shot.shotId) && breakpoints.length >= 1 && !resplit.isPending;
  const nextShotCount = breakpoints.length + 1;

  return (
    <Modal open={open} onClose={onClose} title={`编辑镜头 ${shot.index}`} width={840}>
      <div className="flex max-h-[78vh] flex-col gap-4 overflow-y-auto p-4.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-ink-mute">
          <span className="font-mono tabular-nums">{formatRange(shot.startSec, shot.endSec)}</span>
        </div>

        <section className="flex flex-col gap-2.5">
          <h3 className="flex items-center gap-1.5 text-xs font-semibold text-ink">
            <Pencil size={12} /> 镜头内容
          </h3>
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {report.templateSnapshot.shotFields.map((f) => (
              <FormField
                key={f.key}
                label={f.label}
                htmlFor={'shot-edit-' + shot.index + '-' + f.key}
              >
                <textarea
                  id={'shot-edit-' + shot.index + '-' + f.key}
                  rows={2}
                  aria-label={`镜 ${shot.index} ${f.label}`}
                  value={fields[f.key] ?? ''}
                  onChange={(e) =>
                    setFields((prev) => ({ ...prev, [f.key]: e.target.value }))
                  }
                  className={inputCls}
                />
                {shotOrig?.fields?.[f.key] !== undefined && (
                  <OriginalRow
                    text={originalText(shotOrig.fields[f.key])}
                    busy={restoringKey === 'field:' + shot.index + ':' + f.key}
                    onRestore={() =>
                      void doRestore('field:' + shot.index + ':' + f.key, {
                        shots: [{ shotIndex: shot.index, fields: [f.key] }],
                      })
                    }
                  />
                )}
              </FormField>
            ))}
            <FormField label="卖点举证" htmlFor={'shot-edit-' + shot.index + '-proven'}>
              <textarea
                id={'shot-edit-' + shot.index + '-proven'}
                rows={2}
                aria-label={`镜 ${shot.index} 卖点举证`}
                value={proven}
                onChange={(e) => setProven(e.target.value)}
                className={inputCls}
              />
              {typeof shotOrig?.provenSellingPoints === 'string' && (
                <OriginalRow
                  text={originalText(shotOrig.provenSellingPoints)}
                  busy={restoringKey === 'proven:' + shot.index}
                  onRestore={() =>
                    void doRestore('proven:' + shot.index, {
                      shots: [{ shotIndex: shot.index, provenSellingPoints: true }],
                    })
                  }
                />
              )}
            </FormField>
            <FormField
              label="画面上的字（每行一条）"
              htmlFor={'shot-edit-' + shot.index + '-onscreen'}
            >
              <textarea
                id={'shot-edit-' + shot.index + '-onscreen'}
                rows={2}
                aria-label={`镜 ${shot.index} 画面文字`}
                value={onScreen}
                onChange={(e) => setOnScreen(e.target.value)}
                className={inputCls}
              />
              {Array.isArray(shotOrig?.onScreenText) && (
                <OriginalRow
                  text={
                    shotOrig.onScreenText.length > 0
                      ? shotOrig.onScreenText.join('、')
                      : '（空）'
                  }
                  busy={restoringKey === 'onscreen:' + shot.index}
                  onRestore={() =>
                    void doRestore('onscreen:' + shot.index, {
                      shots: [{ shotIndex: shot.index, onScreenText: true }],
                    })
                  }
                />
              )}
            </FormField>
          </div>
          {(shot.transcriptLines ?? []).length > 0 && (
            <div>
              <p className="mb-1.5 text-meta font-medium text-ink-mute">逐句说话人</p>
              <div className="flex flex-col gap-1.5">
                {(shot.transcriptLines ?? []).map((line, lineIndex) => {
                  const origSpeaker = shotOrig?.transcriptSpeakers?.[String(lineIndex)];
                  return (
                    <div key={lineIndex} className="flex items-start gap-2">
                      <span className="min-w-0 flex-1 break-words text-meta leading-relaxed text-ink-soft">
                        {line.zh || line.original || '—'}
                      </span>
                      <div className="w-36 shrink-0">
                        <input
                          aria-label={`镜 ${shot.index} 第 ${lineIndex + 1} 句说话人`}
                          value={speakers[lineIndex] ?? ''}
                          maxLength={40}
                          onChange={(e) =>
                            setSpeakers((prev) => ({
                              ...prev,
                              [lineIndex]: e.target.value,
                            }))
                          }
                          className={inputCls}
                        />
                        {origSpeaker !== undefined && (
                          <OriginalRow
                            text={origSpeaker || '（空）'}
                            busy={
                              restoringKey === 'speaker:' + shot.index + ':' + lineIndex
                            }
                            onRestore={() =>
                              void doRestore(
                                'speaker:' + shot.index + ':' + lineIndex,
                                {
                                  shots: [
                                    {
                                      shotIndex: shot.index,
                                      transcriptSpeakers: [lineIndex],
                                    },
                                  ],
                                },
                              )
                            }
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </section>

        <section className="flex flex-col gap-2.5 rounded-lg border border-line-soft bg-panel-soft/30 p-3">
          <h3 className="flex items-center gap-1.5 text-xs font-semibold text-ink">
            <Scissors size={12} /> 重新拆解镜头
          </h3>
          {videoUrl ? (
            <video
              ref={videoRef}
              src={videoUrl}
              controls
              preload="metadata"
              className="max-h-64 w-full rounded-lg bg-black object-contain"
              onLoadedMetadata={() => seekPreview(shot.startSec)}
              onTimeUpdate={(e) => {
                const t = Number(e.currentTarget.currentTime);
                if (t >= shot.startSec - 0.05 && t <= shot.endSec + 0.05) {
                  setPreviewTime(Math.min(shot.endSec, Math.max(shot.startSec, round2(t))));
                }
              }}
            >
              {/* 拆解视频无字幕文件：空轨道只为满足 jsx-a11y/media-has-caption */}
              <track kind="captions" />
            </video>
          ) : (
            <p className="text-meta text-ink-mute">无法预览视频，可拖动下方时间条选择断点</p>
          )}
          <div className="flex flex-col gap-1">
            <input
              type="range"
              aria-label="镜头预览位置"
              min={shot.startSec}
              max={shot.endSec}
              step={0.01}
              value={previewTime}
              onChange={(e) => seekPreview(Number(e.target.value))}
              className="w-full accent-cta"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-meta tabular-nums text-ink-soft">
                当前帧 {formatSec(previewTime)}s
              </span>
              <Button
                size="sm"
                icon={<Scissors size={12} />}
                disabled={!canAddBreakpoint}
                title={
                  canAddBreakpoint
                    ? '把当前帧设为拆分断点'
                    : `最多设置 ${MAX_BREAKPOINTS} 个断点`
                }
                onClick={addBreakpoint}
              >
                添加断点
              </Button>
            </div>
          </div>
          {breakpoints.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              {breakpoints.map((bp) => (
                <span
                  key={bp}
                  className="inline-flex items-center gap-1 rounded-xs border border-primary-line bg-primary-soft px-1.5 py-0.5 font-mono text-meta text-primary-deep"
                >
                  {formatSec(bp)}s
                  <button
                    type="button"
                    aria-label={`删除断点 ${formatSec(bp)}s`}
                    title="删除断点"
                    onClick={() => removeBreakpoint(bp)}
                    className="inline-flex h-4 w-4 items-center justify-center rounded-full hover:bg-panel"
                  >
                    ×
                  </button>
                </span>
              ))}
              <span className="text-meta text-ink-mute">拆成 {nextShotCount} 个镜头</span>
            </div>
          )}
          {bpError && <p className="text-meta text-danger-deep">{bpError}</p>}
          {!confirming ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                icon={<Scissors size={12} />}
                disabled={!canResplit}
                title={
                  !shot.shotId
                    ? '当前镜头缺少编号，请刷新报告'
                    : breakpoints.length < 1
                      ? '请先在视频帧上添加断点'
                      : undefined
                }
                onClick={() => setConfirming(true)}
              >
                重新拆解该镜头{breakpoints.length >= 1 ? `（拆成 ${nextShotCount} 个）` : ''}
              </Button>
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              <Notice tone="warning">
                重新拆解会用 AI 新结果替换该镜头，该镜头的人工修订不会保留；其他镜头不受影响。
              </Notice>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  icon={<Scissors size={12} />}
                  loading={resplit.isPending}
                  onClick={() => void confirmResplit()}
                >
                  确认重新拆解（拆成 {nextShotCount} 个）
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={resplit.isPending}
                  onClick={() => setConfirming(false)}
                >
                  取消
                </Button>
              </div>
            </div>
          )}
        </section>

        {error && <Notice tone="error">{error}</Notice>}

        <div className="sticky bottom-0 flex justify-end gap-2 border-t border-line-soft bg-panel pt-3">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon={<Save size={13} />}
            loading={revise.isPending}
            onClick={() => void submit()}
          >
            保存修订
          </Button>
        </div>
      </div>
    </Modal>
  );
}
