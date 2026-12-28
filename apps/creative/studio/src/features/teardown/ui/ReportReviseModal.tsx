import { useState } from 'react';
import { RotateCcw, Save } from 'lucide-react';
import { Button, FormField, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useReportOriginals,
  useRestoreReport,
  useReviseReport,
} from '@app/entities/teardown/api/teardown.queries';
import type {
  ReportRestoreInput,
  ReportRevisionInput,
  TeardownReportView,
} from '@app/entities/teardown/model/types';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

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

/** 整条视频字段修订；逐镜头字段在镜头行的「编辑」入口（ShotEditModal）。 */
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
  const [error, setError] = useState('');
  const result = report.result;
  if (!result) return null;

  const applyUpdated = (updated: TeardownReportView) => {
    setVideoDrafts(initVideoDrafts(updated));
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
    return { videoFields };
  };

  const submit = async () => {
    setError('');
    const revision = buildRevision();
    if ((revision.videoFields?.length ?? 0) === 0) {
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
    <Modal open={open} onClose={onClose} title="修订报告" width={760}>
      <div className="flex max-h-[74vh] flex-col gap-4 overflow-y-auto p-4.5">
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
