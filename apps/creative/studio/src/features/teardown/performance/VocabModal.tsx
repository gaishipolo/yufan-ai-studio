import { useEffect, useState } from 'react';
import { Plus, RotateCcw, Save, X } from 'lucide-react';
import {
  Button,
  ConfirmDialog,
  ErrorState,
  Modal,
  Notice,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import type { TeardownPerformanceKeywordOut } from '@/shared/api/schema';
import {
  usePerformanceVocab,
  useSavePerformanceVocab,
} from '@app/entities/teardown/api/teardown.queries';
import { useQueryClient } from '@tanstack/react-query';
import { performanceKeys } from '@app/entities/teardown/api/teardown.queries';

const REQUIRED: Record<number, string[]> = {
  3: ['其他卖点', '未标卖点'],
  4: ['其他口播', '无口播记录'],
  7: ['有画面文字', '未识别字幕'],
};

export function VocabModal({
  open,
  onClose,
  canManage,
}: {
  open: boolean;
  onClose: () => void;
  canManage: boolean;
}) {
  const q = usePerformanceVocab(open);
  const save = useSavePerformanceVocab();
  const qc = useQueryClient();
  const [options, setOptions] = useState<string[][]>([]);
  const [points, setPoints] = useState<TeardownPerformanceKeywordOut[]>([]);
  const [speech, setSpeech] = useState<TeardownPerformanceKeywordOut[]>([]);
  const [newOption, setNewOption] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [resetOpen, setResetOpen] = useState(false);
  const dimensions = q.data?.dimensions ?? [];
  const version = q.data?.version ?? '';

  useEffect(() => {
    if (!q.data) return;
    setOptions((q.data.options ?? []).map((list) => [...list]));
    setPoints((q.data.points ?? []).map((k) => ({ ...k })));
    setSpeech((q.data.speech ?? []).map((k) => ({ ...k })));
    setNewOption(Array.from({ length: q.data.dimensions?.length ?? 9 }, () => ''));
    setError('');
  }, [q.data]);

  const addOption = (dim: number) => {
    const value = (newOption[dim] ?? '').trim();
    if (!value) return;
    if (options[dim]?.includes(value)) {
      setError('选项「' + value + '」已存在');
      return;
    }
    setOptions((prev) => prev.map((list, i) => (i === dim ? [...list, value] : list)));
    setNewOption((prev) => prev.map((v, i) => (i === dim ? '' : v)));
    setError('');
  };

  const removeOption = (dim: number, value: string) => {
    if ((REQUIRED[dim] ?? []).includes(value)) return;
    setOptions((prev) => prev.map((list, i) => (i === dim ? list.filter((v) => v !== value) : list)));
  };

  const updateKeyword = (
    kind: 'points' | 'speech',
    index: number,
    field: 'label' | 'pattern',
    value: string,
  ) => {
    const setter = kind === 'points' ? setPoints : setSpeech;
    setter((prev) => prev.map((k, i) => (i === index ? { ...k, [field]: value } : k)));
  };

  const saveVocab = () => {
    setError('');
    if (!canManage) return;
    const cleanPoints = points.filter((k) => k.label.trim() || k.pattern.trim());
    const cleanSpeech = speech.filter((k) => k.label.trim() || k.pattern.trim());
    for (const [label, list] of [
      ['卖点', cleanPoints],
      ['口播', cleanSpeech],
    ] as const) {
      for (const item of list) {
        if (!item.label.trim() || !item.pattern.trim()) {
          setError(label + '关键词需要同时填写名称和匹配规则');
          return;
        }
      }
    }
    save.mutate(
      { options, points: cleanPoints, speech: cleanSpeech },
      {
        onSuccess: () => {
          toast('元素词表已保存；新报告与复核按新词表生效', 'success');
          onClose();
        },
        onError: (e) => setError(e instanceof Error ? e.message : '保存失败'),
      },
    );
  };

  const resetVocab = () => {
    setResetOpen(false);
    save.mutate(
      { reset: true },
      {
        onSuccess: () => {
          toast('已恢复 tang 默认词表', 'success');
          void qc.invalidateQueries({ queryKey: performanceKeys.root });
          onClose();
        },
        onError: (e) => setError(e instanceof Error ? e.message : '恢复失败'),
      },
    );
  };

  return (
    <>
      <Modal open={open} onClose={onClose} title="元素词表" width={920}>
        <div className="flex max-h-[74vh] flex-col gap-3 overflow-y-auto p-4.5">
          {q.isLoading ? (
            <div className="flex flex-col gap-2">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-14 w-full" />
              ))}
            </div>
          ) : q.isError ? (
            <ErrorState title="词表加载失败" error={q.error} onRetry={() => void q.refetch()} />
          ) : (
            <>
              <p className="text-meta leading-relaxed text-ink-mute">
                九维默认选项与卖点 / 口播关键词以 tang-studio 雨范实例为准；修改后元素版本摘要随之变化，旧复核不会覆盖新版本。版本 {version}
                {q.data?.isDefault ? ' · 当前为默认' : ' · 已自定义'}。
              </p>
              <div className="flex flex-col gap-2.5">
                {dimensions.map((name, dim) => (
                  <div key={name} className="rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="mr-1 w-20 shrink-0 text-xs font-semibold text-ink">{name}</span>
                      {(options[dim] ?? []).map((opt) => {
                        const locked = (REQUIRED[dim] ?? []).includes(opt) || !canManage;
                        return (
                          <span
                            key={opt}
                            className="inline-flex h-7 items-center gap-1 rounded-xs border border-line bg-panel px-2 text-meta text-ink-soft"
                          >
                            {opt}
                            {!locked && (
                              <button
                                type="button"
                                aria-label={'删除选项 ' + opt}
                                className="text-ink-mute hover:text-danger"
                                onClick={() => removeOption(dim, opt)}
                              >
                                <X size={12} />
                              </button>
                            )}
                          </span>
                        );
                      })}
                      {canManage && (
                        <span className="inline-flex items-center gap-1">
                          <TextInput
                            value={newOption[dim] ?? ''}
                            onChange={(e) =>
                              setNewOption((prev) =>
                                prev.map((v, i) => (i === dim ? e.target.value : v)),
                              )
                            }
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                addOption(dim);
                              }
                            }}
                            placeholder="新选项"
                            aria-label={name + '新选项'}
                            maxLength={20}
                            className="h-7 w-28 text-meta"
                          />
                          <Button size="sm" variant="ghost" icon={<Plus size={12} />} onClick={() => addOption(dim)}>
                            添加
                          </Button>
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
              {(
                [
                  ['卖点', 'points', points, setPoints, options[3] ?? []],
                  ['口播', 'speech', speech, setSpeech, options[4] ?? []],
                ] as const
              ).map(([title, kind, list, setter, allowed]) => (
                <section key={kind} className="rounded-lg border border-line-soft p-3">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold text-ink">{title}关键词（映射到选项）</h3>
                    {canManage && (
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Plus size={12} />}
                        onClick={() =>
                          setter((prev: TeardownPerformanceKeywordOut[]) => [
                            ...prev,
                            { label: allowed[0] ?? '', pattern: '' },
                          ])
                        }
                      >
                        加关键词
                      </Button>
                    )}
                  </div>
                  <div className="flex flex-col gap-1.5">
                    {list.length === 0 && (
                      <p className="text-meta text-ink-mute">暂无关键词（全部落「其他」）。</p>
                    )}
                    {list.map((item, index) => (
                      <div key={index} className="flex flex-wrap items-center gap-1.5">
                        <select
                          aria-label={title + '关键词选项'}
                          disabled={!canManage}
                          value={item.label}
                          onChange={(e) => updateKeyword(kind, index, 'label', e.target.value)}
                          className="h-8 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft"
                        >
                          {!allowed.includes(item.label) && item.label && (
                            <option value={item.label}>{item.label}</option>
                          )}
                          {allowed
                            .filter((v) => v !== '待确认')
                            .map((v) => (
                              <option key={v} value={v}>
                                {v}
                              </option>
                            ))}
                        </select>
                        <TextInput
                          aria-label={title + '关键词匹配规则'}
                          disabled={!canManage}
                          value={item.pattern}
                          onChange={(e) => updateKeyword(kind, index, 'pattern', e.target.value)}
                          placeholder="正则，如 支撑|聚拢"
                          maxLength={120}
                          className="h-8 min-w-[220px] flex-1 text-meta font-mono"
                        />
                        {canManage && (
                          <button
                            type="button"
                            aria-label={'删除' + item.label + '关键词'}
                            className="text-ink-mute hover:text-danger"
                            onClick={() =>
                              setter((prev: TeardownPerformanceKeywordOut[]) =>
                                prev.filter((_, i) => i !== index),
                              )
                            }
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </section>
              ))}
              {!canManage && (
                <Notice tone="info">当前账号只能查看词表，保存需要管理权限。</Notice>
              )}
              {error && <Notice tone="error">{error}</Notice>}
            </>
          )}
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-soft pt-3">
            {canManage && (
              <Button
                size="sm"
                variant="ghost"
                icon={<RotateCcw size={13} />}
                loading={save.isPending}
                onClick={() => setResetOpen(true)}
              >
                恢复 tang 默认
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={onClose}>
              关闭
            </Button>
            {canManage && (
              <Button
                size="sm"
                variant="primary"
                icon={<Save size={13} />}
                loading={save.isPending}
                onClick={saveVocab}
              >
                保存词表
              </Button>
            )}
          </div>
        </div>
      </Modal>
      <ConfirmDialog
        open={resetOpen}
        title="恢复 tang 默认词表？"
        description="当前自定义的选项与关键词会被默认词表覆盖；元素版本摘要会变化，已有复核记录仍按旧版本保留但不再生效。"
        confirmLabel="恢复默认"
        confirmTone="danger"
        busy={save.isPending}
        onCancel={() => setResetOpen(false)}
        onConfirm={resetVocab}
      />
    </>
  );
}
