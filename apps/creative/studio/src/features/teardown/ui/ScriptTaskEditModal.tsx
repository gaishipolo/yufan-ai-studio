import { useEffect, useState } from 'react';
import { Layers3, Save } from 'lucide-react';
import { Button, Modal, Notice } from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import { useUpdateScript } from '@app/entities/teardown/api/teardown.queries';
import {
  scriptSelectionNotice,
  scriptTaskShotRangeLabel,
} from '@app/entities/teardown/model/scriptTask';
import type { ScriptBody, ScriptTask } from '@app/entities/teardown/model/types';
import { PackageTemplateModal } from './PackageTemplateModal';
import { PackagedTemplateLink } from './PackagedTemplateLink';
import { ScriptEditorPanel } from './ScriptEditorPanel';

function cloneScript(script: ScriptBody): ScriptBody {
  return {
    ...script,
    shots: (script.shots ?? []).map((shot) => ({ ...shot })),
    referenceSlots: (script.referenceSlots ?? []).map((slot) => ({ ...slot })),
  };
}

/** 翻拍任务编辑弹窗：只编辑并保存已生成的脚本与提示词。 */
export function ScriptTaskEditModal({
  task,
  open,
  onClose,
}: {
  task: ScriptTask | null;
  open: boolean;
  onClose: () => void;
}) {
  const update = useUpdateScript();
  const canPackage = useCan('teardown:manage');
  const [script, setScript] = useState<ScriptBody | null>(null);
  const [error, setError] = useState('');
  const [packOpen, setPackOpen] = useState(false);
  const { reset } = update;

  useEffect(() => {
    if (!open || !task) return;
    setScript(cloneScript(task.script));
    setError('');
    setPackOpen(false);
    reset();
  }, [open, task, reset]);

  const patchScript = (part: Partial<ScriptBody>) => {
    setScript((prev) => (prev ? { ...prev, ...part } : prev));
  };
  const patchShot = (index: number, part: Partial<ScriptBody['shots'][number]>) => {
    setScript((prev) =>
      prev
        ? {
            ...prev,
            shots: prev.shots.map((shot, i) => (i === index ? { ...shot, ...part } : shot)),
          }
        : prev,
    );
  };
  const save = async () => {
    if (!task || !script) return;
    setError('');
    try {
      await update.mutateAsync({ id: task.id, script });
      toast('复刻任务已保存', 'success');
      onClose();
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '保存失败');
    }
  };

  if (!task || !script) return null;
  const staleNotice = scriptSelectionNotice(task);
  return (
    <Modal open={open} onClose={onClose} title="编辑复刻任务" width={880}>
      <div className="flex max-h-[72vh] flex-col gap-3 overflow-y-auto p-4.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-ink-mute">
          <span>{task.itemTitle || '参考视频'}</span>
          <span>·</span>
          <span className="font-mono tabular-nums">
            {staleNotice ? '镜头已重新拆解' : scriptTaskShotRangeLabel(task)}
          </span>
          <span>· 目标 {task.brief.durationSec} 秒</span>
          <PackagedTemplateLink script={task} />
        </div>
        {staleNotice && <Notice tone="warning">{staleNotice}</Notice>}
        <ScriptEditorPanel script={script} onPatchScript={patchScript} onPatchShot={patchShot} />
        {error && <Notice tone="error">{error}</Notice>}
        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          {canPackage && task.status === 'succeeded' && (
            <Button
              size="sm"
              icon={<Layers3 size={13} />}
              disabled={!script.videoPrompt?.trim()}
              title={
                script.videoPrompt?.trim() ? undefined : '这条脚本还没有生成的提示词'
              }
              onClick={() => setPackOpen(true)}
            >
              封装为模板
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon={<Save size={13} />}
            loading={update.isPending}
            onClick={() => void save()}
          >
            保存
          </Button>
        </div>
      </div>
      {packOpen && (
        <PackageTemplateModal
          task={task}
          script={script}
          onClose={() => setPackOpen(false)}
          onPackaged={() => {
            setPackOpen(false);
            onClose();
          }}
        />
      )}
    </Modal>
  );
}
