import { useEffect, useRef, useState } from 'react';
import { Pencil, RotateCcw } from 'lucide-react';
import type { ReportShot } from '@app/entities/teardown/model/types';
import { lineSpeakerLabel } from '@app/entities/teardown/model/transcriptLines';

/** 报告里的逐句台词：每句带说话人标签；有管理权限时可点击标签直接修改。 */
export function ShotTranscriptLines({
  shot,
  canManage = false,
  onSaveSpeaker,
  originalSpeakers,
  onRestoreSpeaker,
  restoringIndex = null,
  compact = false,
}: {
  shot: ReportShot;
  canManage?: boolean;
  onSaveSpeaker?: (lineIndex: number, speaker: string) => Promise<void> | void;
  originalSpeakers?: Record<string, string>;
  onRestoreSpeaker?: (lineIndex: number) => Promise<void> | void;
  restoringIndex?: number | null;
  compact?: boolean;
}) {
  const lines = shot.transcriptLines ?? [];
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const cancelRef = useRef(false);

  useEffect(() => {
    if (editingIndex === null) return;
    const el = inputRef.current;
    if (el) {
      el.focus();
      el.select();
    }
  }, [editingIndex]);

  if (lines.length === 0) {
    const both = shot.transcriptOriginal !== shot.transcriptZh;
    return (
      <>
        {both && <span className="block text-ink-mute">{shot.transcriptOriginal}</span>}
        <span className="block text-ink-soft">{shot.transcriptZh || shot.transcriptOriginal || '—'}</span>
      </>
    );
  }

  const startEdit = (index: number) => {
    if (!canManage || !onSaveSpeaker || saving) return;
    cancelRef.current = false;
    setEditingIndex(index);
    setDraft(lineSpeakerLabel(lines[index]));
  };

  const commit = async () => {
    if (editingIndex === null || saving) return;
    if (cancelRef.current) {
      cancelRef.current = false;
      return;
    }
    const index = editingIndex;
    const next = draft.trim();
    const before = lineSpeakerLabel(lines[index]);
    if (!next || next === before) {
      setEditingIndex(null);
      return;
    }
    setSaving(true);
    try {
      await onSaveSpeaker?.(index, next);
      setEditingIndex(null);
    } catch {
      // 保存失败保留输入框，错误提示由调用方 toast 负责
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col gap-1">
      {lines.map((line, index) => {
        const speaker = lineSpeakerLabel(line);
        const both = Boolean(line.original && line.zh && line.original !== line.zh);
        const original = originalSpeakers?.[String(index)];
        const editing = editingIndex === index;
        return (
          <div key={index} className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
            {editing ? (
              <input
                ref={inputRef}
                aria-label={'镜 ' + shot.index + ' 第 ' + (index + 1) + ' 句说话人'}
                value={draft}
                maxLength={40}
                disabled={saving}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => void commit()}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    void commit();
                  } else if (e.key === 'Escape') {
                    cancelRef.current = true;
                    setEditingIndex(null);
                  }
                }}
                className="h-6 w-24 min-w-0 rounded-xs border border-primary/60 bg-panel px-1.5 text-meta text-ink outline-none focus:ring-2 focus:ring-primary/70 disabled:opacity-60"
              />
            ) : speaker || canManage ? (
              <button
                type="button"
                disabled={!canManage || !onSaveSpeaker}
                title={canManage && onSaveSpeaker ? '修改说话人' : undefined}
                aria-label={'镜 ' + shot.index + ' 第 ' + (index + 1) + ' 句说话人：' + (speaker || '未标注')}
                onClick={() => startEdit(index)}
                className={
                  'inline-flex shrink-0 items-center gap-0.5 rounded-xs border border-line bg-panel-soft px-1.5 py-px text-meta leading-[16px] text-ink-soft transition-colors ' +
                  (canManage && onSaveSpeaker
                    ? 'hover:border-primary/50 hover:text-ink'
                    : 'cursor-default')
                }
              >
                {speaker || '未标注'}
                {canManage && onSaveSpeaker && <Pencil size={9} />}
              </button>
            ) : null}
            {canManage && original !== undefined && onRestoreSpeaker && !editing && (
              <button
                type="button"
                aria-label={'恢复镜 ' + shot.index + ' 第 ' + (index + 1) + ' 句说话人原值'}
                title={'AI 原值：' + (original || '（空）') + '（点击恢复）'}
                disabled={restoringIndex === index}
                onClick={() => void onRestoreSpeaker(index)}
                className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-ink-mute hover:bg-panel-soft hover:text-ink disabled:opacity-40"
              >
                <RotateCcw size={10} />
              </button>
            )}
            <span className="min-w-0 flex-1 break-words text-meta leading-relaxed">
              {both && !compact && <span className="block text-ink-mute">{line.original}</span>}
              <span className={compact ? 'text-ink-mute' : 'text-ink-soft'}>
                {line.zh || line.original || '—'}
              </span>
            </span>
          </div>
        );
      })}
    </div>
  );
}
