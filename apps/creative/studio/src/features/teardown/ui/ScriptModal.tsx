import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Copy, Save, Wand2 } from 'lucide-react';
import { Button, ConfirmDialog, FormField, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCreateScript,
  useReportScripts,
  useUpdateScript,
} from '@app/entities/teardown/api/teardown.queries';
import {
  STUDIO_PROMPT_LIMIT,
  buildStudioPrompt,
  clampDuration,
  durationRangeHint,
  formatDateTime,
} from '@app/entities/teardown/model/format';
import { useModels } from '@/entities/model/api/model.queries';
import type { ScriptBody, ScriptDraft, ScriptStatus } from '@app/entities/teardown/model/types';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

function isSucceededDraft(item: ScriptDraft): boolean {
  return item.status === 'succeeded';
}

function isActiveDraftStatus(status: ScriptStatus): boolean {
  return status === 'queued' || status === 'running';
}

export function ScriptModal({
  open,
  onClose,
  reportId,
  defaultDurationSec,
  insightNotes,
}: {
  open: boolean;
  onClose: () => void;
  reportId: string;
  defaultDurationSec: number;
  insightNotes?: string[];
}) {
  const canAnalyze = useCan('teardown:analyze');
  const canManage = useCan('teardown:manage');
  const create = useCreateScript();
  const update = useUpdateScript();
  const models = useModels('video');
  const defaultModel = models.find((m) => m.isDefault) ?? models[0];
  const durationField = defaultModel?.paramSchema?.durationSec;
  const durationClampDefault = clampDuration(defaultDurationSec || 30, durationField);

  const [productName, setProductName] = useState('');
  const [sellingPoints, setSellingPoints] = useState('');
  const [audience, setAudience] = useState('');
  const [extra, setExtra] = useState('');
  const [duration, setDuration] = useState(String(durationClampDefault.value));
  const [durationAdjusted, setDurationAdjusted] = useState(durationClampDefault.adjusted);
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
      const clamped = clampDuration(
        item.brief.durationSec || defaultDurationSec || 30,
        durationField,
      );
      setDuration(String(clamped.value));
      setDurationAdjusted(clamped.adjusted);
      setError('');
      setCopyOpen(false);
      setCopied(false);
    },
    [defaultDurationSec, durationField],
  );

  useEffect(() => {
    if (!open) {
      loadedRef.current = '';
      return;
    }
    const clamped = clampDuration(defaultDurationSec || 30, durationField);
    setProductName('');
    setSellingPoints('');
    setAudience('');
    setExtra('');
    setDuration(String(clamped.value));
    setDurationAdjusted(clamped.adjusted);
    setDraft(null);
    setActiveDraftId('');
    setError('');
    touchedRef.current = false;
    loadedRef.current = '';
    prevStatusesRef.current = {};
    setSubmitted(null);
    setCopyOpen(false);
    setCopied(false);
  }, [open, reportId, defaultDurationSec, durationField]);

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

  const generate = async () => {
    setError('');
    if (!sellingPoints.trim()) {
      setError('请填写核心卖点');
      return;
    }
    try {
      const clamped = clampDuration(Number(duration) || defaultDurationSec || 30, durationField);
      if (clamped.adjusted) {
        setDuration(String(clamped.value));
        setDurationAdjusted(true);
      }
      const res = await create.mutateAsync({
        reportId,
        brief: {
          productName: productName.trim(),
          sellingPoints: sellingPoints.trim(),
          audience: audience.trim(),
          extra: extra.trim(),
          durationSec: clamped.value,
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
            <FormField label="目标时长（秒）" htmlFor="script-duration" hint={durationRangeHint(durationClampDefault)}>
              <TextInput
                id="script-duration"
                type="number"
                min={durationClampDefault.min ?? 1}
                max={durationClampDefault.max ?? 600}
                value={duration}
                onChange={(e) => {
                  touchedRef.current = true;
                  setDuration(e.target.value);
                  setDurationAdjusted(false);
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
            <span className="text-meta text-ink-mute">只迁移结构与节奏，不复用原口播原文与素材；生成只产出文字。</span>
          </div>

          {generating && (
            <Notice tone="info">
              正在生成脚本与详细提示词（约 1 分钟）；可以关闭弹窗或刷新页面，任务在后台继续，完成后新草稿会出现在历史草稿中。
            </Notice>
          )}
          {!generating && latestFailed && !error && (
            <Notice tone="error">上次生成失败：{latestFailed.errorMessage || '请稍后重试'}</Notice>
          )}
          {durationAdjusted && (
            <Notice tone="info">目标时长已按当前视频模型范围调整为 {durationClampDefault.value} 秒</Notice>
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
