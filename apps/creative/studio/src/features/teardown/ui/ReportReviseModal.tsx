import { useState } from 'react';
import { RotateCcw, Save } from 'lucide-react';
import { Button, FormField, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useReportOriginals,
  useRestoreReport,
  useReviseReport,
} from '@app/entities/teardown/api/teardown.queries';
import { formatRange } from '@app/entities/teardown/model/format';
import type {
  ReportRestoreInput,
  ReportRevisionInput,
  ReportRevisionShotInput,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import { lineSpeakerLabel } from '@app/entities/teardown/model/transcriptLines';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

interface ShotDraft {
  fields: Record<string, string>;
  proven: string;
  onScreen: string;
  transcriptSpeakers: Record<number, string>;
}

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

function initVideoDrafts(report: TeardownReportView): Record<string, string> {
  const map: Record<string, string> = {};
  for (const field of report.result?.videoFields ?? []) {
    map[field.key] = Array.isArray(field.value) ? field.value.join('\n') : (field.value ?? '');
  }
  return map;
}

function initShotDrafts(report: TeardownReportView): Record<number, ShotDraft> {
  const map: Record<number, ShotDraft> = {};
  for (const shot of report.result?.shots ?? []) {
    map[shot.index] = {
      fields: { ...shot.fields },
      proven: shot.provenSellingPoints ?? '',
      onScreen: shot.onScreenText.join('\n'),
      transcriptSpeakers: Object.fromEntries(
        (shot.transcriptLines ?? []).map((line, index) => [index, lineSpeakerLabel(line)]),
      ),
    };
  }
  return map;
}

export function ReportReviseModal({
  open,
  onClose,
  report,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  report: TeardownReportView;
  onSaved: (updated: TeardownReportView) => void;
}) {
  const revise = useReviseReport();
  const restore = useRestoreReport();
  const originalsQ = useReportOriginals(report.id, open);
  const originals = originalsQ.data;
  const [restoringKey, setRestoringKey] = useState<string | null>(null);
  const [videoDrafts, setVideoDrafts] = useState<Record<string, string>>(() =>
    initVideoDrafts(report),
  );
  const [shotDrafts, setShotDrafts] = useState<Record<number, ShotDraft>>(() =>
    initShotDrafts(report),
  );
  const [error, setError] = useState('');
  const result = report.result;
  if (!result) return null;

  const applyUpdated = (updated: TeardownReportView) => {
    setVideoDrafts(initVideoDrafts(updated));
    setShotDrafts(initShotDrafts(updated));
    onSaved(updated);
  };

  const doRestore = async (key: string, restoreBody: ReportRestoreInput) => {
    setError('');
    setRestoringKey(key);
    try {
      const updated = await restore.mutateAsync({ reportId: report.id, restore: restoreBody });
      applyUpdated(updated);
      toast('已恢复 AI 原值', 'success');
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '恢复 AI 原值失败，请稍后重试');
    } finally {
      setRestoringKey(null);
    }
  };

  const setVideoDraft = (key: string, value: string) =>
    setVideoDrafts((prev) => ({ ...prev, [key]: value }));
  const setShotField = (shotIndex: number, key: string, value: string) =>
    setShotDrafts((prev) => ({
      ...prev,
      [shotIndex]: {
        ...prev[shotIndex],
        fields: { ...prev[shotIndex].fields, [key]: value },
      },
    }));
  const setShotLoose = (
    shotIndex: number,
    part: Partial<Pick<ShotDraft, 'proven' | 'onScreen'>>,
  ) =>
    setShotDrafts((prev) => ({
      ...prev,
      [shotIndex]: { ...prev[shotIndex], ...part },
    }));
  const setShotSpeaker = (shotIndex: number, lineIndex: number, value: string) =>
    setShotDrafts((prev) => ({
      ...prev,
      [shotIndex]: {
        ...prev[shotIndex],
        transcriptSpeakers: { ...prev[shotIndex].transcriptSpeakers, [lineIndex]: value },
      },
    }));

  const buildRevision = (): ReportRevisionInput => {
    const videoFields: NonNullable<ReportRevisionInput['videoFields']> = [];
    for (const field of result.videoFields) {
      const original = Array.isArray(field.value) ? field.value.join('\n') : (field.value ?? '');
      const draft = videoDrafts[field.key] ?? '';
      if (draft === original) continue;
      videoFields.push({
        key: field.key,
        value:
          field.type === 'list'
            ? draft
                .split('\n')
                .map((v) => v.trim())
                .filter(Boolean)
            : draft.trim(),
      });
    }
    const shots: ReportRevisionShotInput[] = [];
    const specKeys = report.templateSnapshot.shotFields.map((f) => f.key);
    for (const shot of result.shots) {
      const draft = shotDrafts[shot.index];
      if (!draft) continue;
      const patch: ReportRevisionShotInput = { shotIndex: shot.index };
      const fields: Record<string, string> = {};
      for (const key of specKeys) {
        const before = shot.fields[key] ?? '';
        const after = (draft.fields[key] ?? '').trim();
        if (after !== before.trim()) fields[key] = after;
      }
      if (Object.keys(fields).length > 0) patch.fields = fields;
      if (draft.proven.trim() !== (shot.provenSellingPoints ?? '').trim()) {
        patch.provenSellingPoints = draft.proven.trim();
      }
      const beforeOnScreen = shot.onScreenText.map((t) => t.trim()).filter(Boolean);
      const afterOnScreen = draft.onScreen
        .split('\n')
        .map((t) => t.trim())
        .filter(Boolean);
      if (afterOnScreen.join('\n') !== beforeOnScreen.join('\n')) {
        patch.onScreenText = afterOnScreen;
      }
      const speakerChanges: NonNullable<ReportRevisionShotInput['transcriptSpeakers']> = [];
      (shot.transcriptLines ?? []).forEach((line, lineIndex) => {
        const before = lineSpeakerLabel(line).trim();
        const after = (draft.transcriptSpeakers[lineIndex] ?? '').trim();
        if (after !== before) speakerChanges.push({ lineIndex, speaker: after });
      });
      if (speakerChanges.length > 0) patch.transcriptSpeakers = speakerChanges;
      if (
        patch.fields ||
        patch.provenSellingPoints !== undefined ||
        patch.onScreenText !== undefined ||
        patch.transcriptSpeakers !== undefined
      ) {
        shots.push(patch);
      }
    }
    return { videoFields, shots };
  };

  const submit = async () => {
    setError('');
    const revision = buildRevision();
    if ((revision.videoFields?.length ?? 0) === 0 && (revision.shots?.length ?? 0) === 0) {
      setError('没有修改内容');
      return;
    }
    try {
      const updated = await revise.mutateAsync({ reportId: report.id, revision });
      toast('报告修订已保存', 'success');
      onSaved(updated);
      onClose();
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '保存修订失败，请稍后重试');
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="修订报告" width={920}>
      <div className="flex max-h-[74vh] flex-col gap-4 overflow-y-auto p-4.5">
        <p className="text-meta leading-relaxed text-ink-mute">
          直接修改 AI 识别有误的内容；保存后相关字段会标记为「人工修订」。
        </p>

        <section className="flex flex-col gap-2.5">
          <h3 className="text-xs font-semibold text-ink">整条视频字段</h3>
          {result.videoFields.length === 0 ? (
            <p className="text-meta text-ink-mute">该模板没有整条视频字段</p>
          ) : (
            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {result.videoFields.map((field) => (
                <FormField
                  key={field.key}
                  label={field.label + (field.type === 'list' ? '（每行一条）' : '')}
                  htmlFor={'revise-video-' + field.key}
                >
                  <textarea
                    id={'revise-video-' + field.key}
                    rows={field.type === 'list' ? 3 : 2}
                    aria-label={'整条字段 ' + field.label}
                    value={videoDrafts[field.key] ?? ''}
                    onChange={(e) => setVideoDraft(field.key, e.target.value)}
                    className={inputCls}
                  />
                  {originals?.videoFields[field.key] && (
                    <OriginalRow
                      text={originalText(originals.videoFields[field.key].value)}
                      busy={restoringKey === 'video:' + field.key}
                      onRestore={() =>
                        void doRestore('video:' + field.key, { videoFields: [field.key] })
                      }
                    />
                  )}
                </FormField>
              ))}
            </div>
          )}
        </section>

        <section className="flex flex-col gap-2.5">
          <h3 className="text-xs font-semibold text-ink">逐镜头字段</h3>
          {result.shots.length === 0 ? (
            <p className="text-meta text-ink-mute">没有可修订的镜头</p>
          ) : (
            result.shots.map((shot) => {
              const draft = shotDrafts[shot.index];
              const shotOrig = originals?.shots[String(shot.index)];
              if (!draft) return null;
              return (
                <div
                  key={shot.index}
                  className="rounded-lg border border-line-soft bg-panel-soft/30 p-3"
                >
                  <p className="mb-2 text-xs font-medium text-ink">
                    镜 {shot.index}
                    <span className="ml-1 font-mono text-meta text-ink-mute">
                      {formatRange(shot.startSec, shot.endSec)}
                    </span>
                  </p>
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {report.templateSnapshot.shotFields.map((f) => (
                      <FormField
                        key={f.key}
                        label={f.label}
                        htmlFor={'revise-shot-' + shot.index + '-' + f.key}
                      >
                        <textarea
                          id={'revise-shot-' + shot.index + '-' + f.key}
                          rows={2}
                          aria-label={'镜 ' + shot.index + ' ' + f.label}
                          value={draft.fields[f.key] ?? ''}
                          onChange={(e) => setShotField(shot.index, f.key, e.target.value)}
                          className={inputCls}
                        />
                        {shotOrig?.fields?.[f.key] !== undefined && (
                          <OriginalRow
                            text={originalText(shotOrig.fields[f.key])}
                            busy={restoringKey === 'shot:' + shot.index + ':' + f.key}
                            onRestore={() =>
                              void doRestore('shot:' + shot.index + ':' + f.key, {
                                shots: [{ shotIndex: shot.index, fields: [f.key] }],
                              })
                            }
                          />
                        )}
                      </FormField>
                    ))}
                    <FormField label="卖点举证" htmlFor={'revise-shot-' + shot.index + '-proven'}>
                      <textarea
                        id={'revise-shot-' + shot.index + '-proven'}
                        rows={2}
                        aria-label={'镜 ' + shot.index + ' 卖点举证'}
                        value={draft.proven}
                        onChange={(e) => setShotLoose(shot.index, { proven: e.target.value })}
                        className={inputCls}
                      />
                      {typeof shotOrig?.provenSellingPoints === 'string' && (
                        <OriginalRow
                          text={originalText(shotOrig.provenSellingPoints)}
                          busy={restoringKey === 'shot:' + shot.index + ':proven'}
                          onRestore={() =>
                            void doRestore('shot:' + shot.index + ':proven', {
                              shots: [{ shotIndex: shot.index, provenSellingPoints: true }],
                            })
                          }
                        />
                      )}
                    </FormField>
                    <FormField
                      label="画面上的字（每行一条）"
                      htmlFor={'revise-shot-' + shot.index + '-onscreen'}
                    >
                      <textarea
                        id={'revise-shot-' + shot.index + '-onscreen'}
                        rows={2}
                        aria-label={'镜 ' + shot.index + ' 画面文字'}
                        value={draft.onScreen}
                        onChange={(e) => setShotLoose(shot.index, { onScreen: e.target.value })}
                        className={inputCls}
                      />
                      {Array.isArray(shotOrig?.onScreenText) && (
                        <OriginalRow
                          text={
                            shotOrig.onScreenText.length > 0
                              ? shotOrig.onScreenText.join('、')
                              : '（空）'
                          }
                          busy={restoringKey === 'shot:' + shot.index + ':onscreen'}
                          onRestore={() =>
                            void doRestore('shot:' + shot.index + ':onscreen', {
                              shots: [{ shotIndex: shot.index, onScreenText: true }],
                            })
                          }
                        />
                      )}
                    </FormField>
                  </div>
                  {(shot.transcriptLines ?? []).length > 0 && (
                    <div className="mt-2.5">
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
                                  aria-label={
                                    '镜 ' + shot.index + ' 第 ' + (lineIndex + 1) + ' 句说话人'
                                  }
                                  value={draft.transcriptSpeakers[lineIndex] ?? ''}
                                  maxLength={40}
                                  onChange={(e) =>
                                    setShotSpeaker(shot.index, lineIndex, e.target.value)
                                  }
                                  className={inputCls}
                                />
                                {origSpeaker !== undefined && (
                                  <OriginalRow
                                    text={origSpeaker || '（空）'}
                                    busy={
                                      restoringKey ===
                                      'shot:' + shot.index + ':speaker:' + lineIndex
                                    }
                                    onRestore={() =>
                                      void doRestore(
                                        'shot:' + shot.index + ':speaker:' + lineIndex,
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
                </div>
              );
            })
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
