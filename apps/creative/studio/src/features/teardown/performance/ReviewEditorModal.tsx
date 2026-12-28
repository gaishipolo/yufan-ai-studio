import { useEffect, useMemo, useState } from 'react';
import { RotateCcw, Save } from 'lucide-react';
import { Button, ErrorState, Modal, Notice, Select, Skeleton, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useCreatePerformanceReview,
  usePerformanceReviews,
} from '@app/entities/teardown/api/teardown.queries';

const UNKNOWN_SET = new Set(['待确认', '其他卖点', '未标卖点', '其他口播', '无口播记录']);

function normalize(values: unknown[] | undefined, count: number): (string | string[])[] {
  const out: (string | string[])[] = [];
  for (let i = 0; i < count; i += 1) {
    const raw = values?.[i];
    if (Array.isArray(raw)) out.push(raw.map(String));
    else out.push(typeof raw === 'string' ? raw : '');
  }
  return out;
}

function valuesText(values: unknown[] | undefined): string {
  return (values ?? [])
    .map((v) => (Array.isArray(v) ? v.join('、') : String(v ?? '')))
    .filter(Boolean)
    .join(' / ');
}

export interface ReviewContext {
  imageUrl?: string;
  title?: string;
  line?: string;
  sellingPoint?: string;
  caption?: string;
  timeRange?: string;
}

export interface ReviewEditorModalProps {
  open: boolean;
  onClose: () => void;
  reportId: string;
  shotIndex: number;
  version: string;
  baseValues?: unknown[];
  initialValues?: unknown[];
  terms: string[][];
  dimensions: string[];
  canManage: boolean;
  title?: string;
  context?: ReviewContext;
  onSaved?: () => void;
}

export function ReviewEditorModal({
  open,
  onClose,
  reportId,
  shotIndex,
  version,
  baseValues,
  initialValues,
  terms,
  dimensions,
  canManage,
  title,
  context,
  onSaved,
}: ReviewEditorModalProps) {
  const count = dimensions.length || 9;
  const [values, setValues] = useState<(string | string[])[]>([]);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const historyQ = usePerformanceReviews(
    open ? { reportId, shotIndex, version } : null,
  );
  const create = useCreatePerformanceReview();

  useEffect(() => {
    if (!open) return;
    setValues(normalize(initialValues ?? baseValues, count));
    setNote('');
    setError('');
  }, [open, reportId, shotIndex, version, initialValues, baseValues, count]);

  const history = useMemo(
    () => (historyQ.data?.items ?? []).filter((h) => (h.elementVersion ?? '') === version),
    [historyQ.data, version],
  );
  const latestRev = useMemo(
    () => history.reduce((max, h) => Math.max(max, h.rev), 0),
    [history],
  );

  const toggleMulti = (dim: number, value: string) => {
    if (!canManage) return;
    const current = Array.isArray(values[dim]) ? [...(values[dim] as string[])] : [];
    let next: string[];
    if (current.includes(value)) {
      if (current.length <= 1) {
        setError('卖点 / 口播至少保留一项');
        return;
      }
      next = current.filter((v) => v !== value);
    } else if (UNKNOWN_SET.has(value)) {
      next = [value];
    } else if (current.some((v) => UNKNOWN_SET.has(v))) {
      next = [value];
    } else {
      next = [...current, value];
    }
    setError('');
    setValues((prev) => prev.map((v, i) => (i === dim ? next : v)));
  };

  const save = () => {
    setError('');
    if (!canManage) return;
    create.mutate(
      {
        reportId,
        shotIndex,
        version,
        rev: latestRev,
        values,
        note: note.trim(),
      },
      {
        onSuccess: () => {
          toast('元素复核已保存（第 ' + (latestRev + 1) + ' 版）', 'success');
          onSaved?.();
          onClose();
        },
        onError: (e) => {
          setError(e instanceof Error ? e.message : '复核保存失败');
          void historyQ.refetch();
        },
      },
    );
  };

  return (
    <Modal open={open} onClose={onClose} title={title ?? '元素复核'} width={760}>
      <div className="flex max-h-[74vh] flex-col gap-3 overflow-y-auto p-4.5">
        <p className="text-meta text-ink-mute">
          复核只改看板使用的元素值，不改报告正文；按镜头证据摘要 + 词表版本隔离，版本变化或词表变更后旧复核不再生效。
        </p>
        {context && (
          <div className="flex gap-3 rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
            {context.imageUrl && (
              <img
                src={context.imageUrl}
                alt={'镜头 ' + shotIndex + ' 复核上下文关键帧'}
                className="h-16 w-28 shrink-0 rounded object-cover"
              />
            )}
            <div className="flex min-w-0 flex-col gap-0.5 text-meta leading-relaxed text-ink-soft">
              {context.title && <span className="font-medium text-ink">{context.title}</span>}
              {context.timeRange && <span className="font-mono text-gold-deep">镜头 {shotIndex} · {context.timeRange}</span>}
              {context.line && <span>口播：{context.line}</span>}
              {context.sellingPoint && <span>卖点：{context.sellingPoint}</span>}
              {context.caption && <span>画面文字：{context.caption}</span>}
            </div>
          </div>
        )}
        {historyQ.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : historyQ.isError ? (
          <ErrorState title="复核历史加载失败" error={historyQ.error} onRetry={() => void historyQ.refetch()} />
        ) : (
          <div className="flex flex-col gap-2">
            {dimensions.map((name, dim) => {
              const choices = terms[dim] ?? [];
              const multi = dim === 3 || dim === 4;
              const value = values[dim];
              const currentList = Array.isArray(value) ? value : [];
              const currentSingle = typeof value === 'string' ? value : '';
              const singleChoices = choices.includes(currentSingle) || !currentSingle
                ? choices
                : [currentSingle, ...choices];
              return (
                <div key={name} className="rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
                  <div className="mb-1.5 flex items-center gap-2">
                    <span className="w-20 shrink-0 text-xs font-semibold text-ink">{name}</span>
                    {multi && <span className="text-meta text-ink-mute">可多选；待确认 / 其他只能单选</span>}
                  </div>
                  {multi ? (
                    <div className="flex flex-wrap gap-1.5">
                      {choices.map((choice) => {
                        const active = currentList.includes(choice);
                        return (
                          <button
                            key={choice}
                            type="button"
                            disabled={!canManage}
                            aria-pressed={active}
                            onClick={() => toggleMulti(dim, choice)}
                            className={
                              'h-7 rounded-xs border px-2 text-meta transition-colors disabled:cursor-not-allowed ' +
                              (active
                                ? 'border-primary bg-primary text-white'
                                : 'border-line bg-panel text-ink-soft hover:border-primary hover:text-ink')
                            }
                          >
                            {choice}
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <Select
                      aria-label={name}
                      value={currentSingle}
                      disabled={!canManage}
                      onChange={(e) => {
                        setValues((prev) => prev.map((v, i) => (i === dim ? e.target.value : v)));
                        setError('');
                      }}
                      options={singleChoices.map((c) => ({ value: c, label: c }))}
                    />
                  )}
                </div>
              );
            })}
          </div>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-[220px] flex-1 text-meta text-ink-mute">
            复核备注（选填）
            <TextInput
              aria-label="复核备注（选填）"
              value={note}
              disabled={!canManage}
              onChange={(e) => setNote(e.target.value)}
              maxLength={300}
              placeholder="例如：人工核对为商品为主"
              className="mt-1 w-full"
            />
          </div>
          <Button
            size="sm"
            variant="ghost"
            icon={<RotateCcw size={13} />}
            disabled={!canManage}
            onClick={() => {
              setValues(normalize(baseValues, count));
              setError('');
            }}
          >
            恢复自动识别
          </Button>
        </div>
        <div className="rounded-lg border border-line-soft">
          <div className="border-b border-line-soft bg-panel-soft/50 px-3 py-2 text-meta font-medium text-ink-mute">
            复核历史（当前版本）
          </div>
          <div className="flex max-h-40 flex-col gap-1 overflow-y-auto p-2.5">
            {history.length === 0 ? (
              <p className="text-meta text-ink-mute">还没有复核记录。</p>
            ) : (
              history.map((h) => (
                <div key={h.rev} className="text-meta text-ink-soft">
                  <span className="font-mono text-gold-deep">第 {h.rev} 版</span>
                  {' · '}
                  {new Date(h.createdAt).toLocaleString('zh-CN')}
                  {h.note ? ' · ' + h.note : ''}
                  <div className="mt-0.5 text-ink-mute">{valuesText(h.values)}</div>
                </div>
              ))
            )}
          </div>
        </div>
        {!canManage && (
          <Notice tone="info">只读成员可查看复核历史，复核需要管理权限（teardown:manage）。</Notice>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose}>
            关闭
          </Button>
          {canManage && (
            <Button
              size="sm"
              variant="primary"
              icon={<Save size={13} />}
              loading={create.isPending}
              disabled={historyQ.isLoading}
              onClick={save}
            >
              保存复核
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}
