import { useState } from 'react';
import { ArrowDown, ArrowUp, Copy, FilePlus2, Plus, Trash2 } from 'lucide-react';
import {
  Button,
  Chip,
  ConfirmDialog,
  ErrorState,
  FormField,
  Modal,
  Notice,
  PageHeader,
  Panel,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCreateTemplate,
  useDeleteTemplate,
  useDuplicateTemplate,
  useTagGroups,
  useTemplates,
  useUpdateTemplate,
} from '@app/entities/teardown/api/teardown.queries';
import type {
  FieldBadge,
  TeardownTemplate,
  TemplateShotField,
  TemplateSpec,
  TemplateVideoField,
} from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { RuleBindingsPanel } from '@app/features/teardown/ui/RuleBindingsPanel';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

const TYPE_OPTIONS = [
  { value: 'text', label: '文本' },
  { value: 'list', label: '列表' },
];
const SOURCE_OPTIONS = [
  { value: 'text', label: '全片综合' },
  { value: 'audio', label: '音频' },
];
const BADGE_OPTIONS = [
  { value: '', label: '无标注' },
  { value: 'ai_guess', label: 'AI 猜的' },
  { value: 'ai_draft', label: 'AI 起草' },
];

let fieldSeq = 0;
function nextKey(prefix: string): string {
  fieldSeq += 1;
  return prefix + '_' + Date.now().toString(36) + '_' + fieldSeq;
}

interface EditorState {
  id: string | null;
  builtIn: boolean;
  name: string;
  description: string;
  analysisGuidance: string;
  structureInstruction: string;
  shotFields: TemplateShotField[];
  videoFields: TemplateVideoField[];
  videoTagGroupIds: string[];
  shotTagGroupId: string;
  readOnly: boolean;
}

function fromTemplate(tpl: TeardownTemplate, readOnly: boolean): EditorState {
  const spec = JSON.parse(JSON.stringify(tpl.spec)) as TemplateSpec;
  return {
    id: tpl.id,
    builtIn: tpl.builtIn,
    name: tpl.name,
    description: tpl.description,
    analysisGuidance: spec.analysisGuidance,
    structureInstruction: spec.structureInstruction,
    shotFields: spec.shotFields,
    videoFields: spec.videoFields,
    videoTagGroupIds: spec.videoTagGroupIds,
    shotTagGroupId: spec.shotTagGroupId,
    readOnly,
  };
}

export default function TemplatesPage() {
  const canManage = useCan('teardown:manage');
  const templatesQ = useTemplates();
  const tagGroupsQ = useTagGroups();
  const create = useCreateTemplate();
  const update = useUpdateTemplate();
  const remove = useDeleteTemplate();
  const duplicate = useDuplicateTemplate();

  const [editor, setEditor] = useState<EditorState | null>(null);
  const [formError, setFormError] = useState('');
  const [pendingDelete, setPendingDelete] = useState<TeardownTemplate | null>(null);

  const templates = templatesQ.data ?? [];
  const tagGroups = tagGroupsQ.data ?? [];
  const videoGroups = tagGroups.filter((g) => g.purpose === 'video');
  const shotGroups = tagGroups.filter((g) => g.purpose === 'shot');

  const patch = (part: Partial<EditorState>) => setEditor((prev) => (prev ? { ...prev, ...part } : prev));

  const openNew = () => {
    const base = templates.find((t) => t.builtIn) ?? templates[0];
    if (!base) return;
    const copy = JSON.parse(JSON.stringify(base)) as TeardownTemplate;
    copy.id = null as unknown as string;
    copy.builtIn = false;
    copy.name = '新模板';
    const state = fromTemplate(copy, false);
    state.id = null;
    state.builtIn = false;
    state.name = '新模板';
    setFormError('');
    setEditor(state);
  };

  const openView = (tpl: TeardownTemplate) => {
    setFormError('');
    setEditor(fromTemplate(tpl, true));
  };
  const openEdit = (tpl: TeardownTemplate) => {
    if (tpl.builtIn) {
      openView(tpl);
      return;
    }
    setFormError('');
    setEditor(fromTemplate(tpl, false));
  };

  const moveField = <T,>(list: T[], index: number, dir: -1 | 1): T[] => {
    const next = [...list];
    const target = index + dir;
    if (target < 0 || target >= next.length) return list;
    [next[index], next[target]] = [next[target], next[index]];
    return next;
  };

  const updateShot = (i: number, part: Partial<TemplateShotField>) => {
    if (!editor) return;
    patch({ shotFields: editor.shotFields.map((f, idx) => (idx === i ? { ...f, ...part } : f)) });
  };
  const updateVideo = (i: number, part: Partial<TemplateVideoField>) => {
    if (!editor) return;
    patch({ videoFields: editor.videoFields.map((f, idx) => (idx === i ? { ...f, ...part } : f)) });
  };

  const save = () => {
    if (!editor) return;
    setFormError('');
    if (!editor.name.trim()) {
      setFormError('请填写模板名称');
      return;
    }
    if (editor.shotFields.some((f) => !f.label.trim())) {
      setFormError('逐镜头字段名称不能为空');
      return;
    }
    if (editor.videoFields.some((f) => !f.label.trim())) {
      setFormError('整条字段名称不能为空');
      return;
    }
    const spec: TemplateSpec = {
      name: editor.name.trim(),
      description: editor.description.trim(),
      analysisGuidance: editor.analysisGuidance,
      structureInstruction: editor.structureInstruction,
      shotFields: editor.shotFields,
      videoFields: editor.videoFields,
      videoTagGroupIds: editor.videoTagGroupIds,
      shotTagGroupId: editor.shotTagGroupId,
    };
    if (editor.id) {
      update.mutate(
        { id: editor.id, name: spec.name, description: spec.description, spec },
        {
          onSuccess: (tpl) => {
            toast('模板已保存 · 第 ' + tpl.revision + ' 版', 'success');
            setEditor(null);
          },
          onError: (e) => setFormError(e instanceof Error ? e.message : '保存失败'),
        },
      );
    } else {
      create.mutate(
        { name: spec.name, description: spec.description, spec },
        {
          onSuccess: () => {
            toast('模板已创建', 'success');
            setEditor(null);
          },
          onError: (e) => setFormError(e instanceof Error ? e.message : '保存失败'),
        },
      );
    }
  };

  return (
    <TeardownShell>
      <PageHeader
        title="拆解模板"
        meta={<span>共 {templates.length} 套 · 内置模板只读可复制</span>}
        actions={
          canManage ? (
            <Button variant="primary" icon={<FilePlus2 size={14} />} onClick={openNew} disabled={templates.length === 0}>
              新建模板
            </Button>
          ) : undefined
        }
      />

      <RuleBindingsPanel />

      {templatesQ.isLoading ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {Array.from({ length: 2 }).map((_, i) => (
            <Skeleton key={i} className="h-32 w-full" />
          ))}
        </div>
      ) : templatesQ.isError ? (
        <ErrorState title="模板加载失败" error={templatesQ.error} onRetry={() => void templatesQ.refetch()} />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {templates.map((tpl) => (
            <Panel key={tpl.id} className="flex flex-col gap-2.5">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <h2 className="text-lead font-medium text-ink">{tpl.name}</h2>
                    <Chip tone={tpl.builtIn ? 'warn' : 'default'}>{tpl.builtIn ? '内置' : '自定义 · 第 ' + tpl.revision + ' 版'}</Chip>
                  </div>
                  {tpl.description && <p className="mt-1 text-meta text-ink-mute">{tpl.description}</p>}
                </div>
              </div>
              <p className="font-mono text-meta tabular-nums text-ink-soft">
                {tpl.spec.shotFields.length} 逐镜头 · {tpl.spec.videoFields.length} 整条字段
              </p>
              <div className="flex flex-wrap items-center gap-1.5 border-t border-line-soft pt-2.5">
                {(tpl.builtIn || canManage) && (
                  <Button size="sm" onClick={() => (tpl.builtIn ? openView(tpl) : openEdit(tpl))}>
                    {tpl.builtIn ? '查看' : '编辑'}
                  </Button>
                )}
                {canManage && (
                  <>
                    <Button
                      size="sm"
                      icon={<Copy size={12} />}
                      loading={duplicate.isPending}
                      onClick={() =>
                        duplicate.mutate(tpl.id, {
                          onSuccess: (copy) => {
                            toast('已复制为自定义模板', 'success');
                            setEditor(fromTemplate(copy, false));
                          },
                          onError: (e) => toast(e instanceof Error ? e.message : '复制失败', 'error'),
                        })
                      }
                    >
                      复制
                    </Button>
                    {!tpl.builtIn && (
                      <Button size="sm" variant="ghost" icon={<Trash2 size={12} />} onClick={() => setPendingDelete(tpl)}>
                        删除
                      </Button>
                    )}
                  </>
                )}
              </div>
            </Panel>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(editor)}
        onClose={() => setEditor(null)}
        title={!editor ? '' : editor.readOnly ? '查看模板' : editor.id ? '编辑模板' : '新建模板'}
        width={940}
      >
        {editor && (
          <div className="flex max-h-[70vh] flex-col gap-3 overflow-y-auto p-4.5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <FormField label="模板名称" htmlFor="tpl-name" required>
                <TextInput id="tpl-name" value={editor.name} disabled={editor.readOnly} onChange={(e) => patch({ name: e.target.value })} maxLength={40} />
              </FormField>
              <FormField label="说明" htmlFor="tpl-desc">
                <TextInput id="tpl-desc" value={editor.description} disabled={editor.readOnly} onChange={(e) => patch({ description: e.target.value })} maxLength={80} />
              </FormField>
            </div>
            <FormField label="整体拆解指导" htmlFor="tpl-guide" hint="最多 2000 字">
              <textarea
                id="tpl-guide"
                rows={2}
                value={editor.analysisGuidance}
                disabled={editor.readOnly}
                onChange={(e) => patch({ analysisGuidance: e.target.value })}
                className={inputCls}
              />
            </FormField>
            <FormField label="结构分段说明" htmlFor="tpl-structure" hint="段落名从「结构段落名」标签组里选">
              <textarea
                id="tpl-structure"
                rows={2}
                value={editor.structureInstruction}
                disabled={editor.readOnly}
                onChange={(e) => patch({ structureInstruction: e.target.value })}
                className={inputCls}
              />
            </FormField>

            <div className="grid grid-cols-1 gap-2 rounded-lg border border-line bg-panel-soft/50 p-3 sm:grid-cols-2">
              <div>
                <p className="text-meta font-medium text-ink-soft">启用的整条标签组</p>
                <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">
                  {videoGroups.map((g) => (
                    <label key={g.id} className="flex items-center gap-1.5 text-meta text-ink-soft">
                      <input
                        type="checkbox"
                        className="h-3.5 w-3.5 accent-cta"
                        disabled={editor.readOnly}
                        checked={editor.videoTagGroupIds.includes(g.id)}
                        onChange={() =>
                          patch({
                            videoTagGroupIds: editor.videoTagGroupIds.includes(g.id)
                              ? editor.videoTagGroupIds.filter((x) => x !== g.id)
                              : [...editor.videoTagGroupIds, g.id],
                          })
                        }
                      />
                      {g.name}
                      {!g.aiSelectable && <span className="text-ink-mute">（人工）</span>}
                    </label>
                  ))}
                </div>
              </div>
              <div>
                <p className="text-meta font-medium text-ink-soft">逐镜头功能标签组</p>
                <Select
                  aria-label="逐镜头功能标签组"
                  className="mt-1.5 w-full"
                  disabled={editor.readOnly}
                  value={editor.shotTagGroupId}
                  options={shotGroups.map((g) => ({ value: g.id, label: g.name }))}
                  onChange={(e) => patch({ shotTagGroupId: e.target.value })}
                />
                <p className="mt-1 text-meta text-ink-mute">标签词表在报告页「改标签」里维护</p>
              </div>
            </div>

            <section>
              <div className="mb-2 flex items-center gap-2">
                <h3 className="text-xs font-medium text-ink">逐镜头字段</h3>
                <span className="text-meta text-ink-mute">在「画面上的字」之后按此顺序展示</span>
                {!editor.readOnly && (
                  <Button
                    size="sm"
                    className="ml-auto"
                    icon={<Plus size={12} />}
                    disabled={editor.shotFields.length >= 15}
                    onClick={() =>
                      patch({
                        shotFields: [...editor.shotFields, { key: nextKey('shot'), label: '', type: 'text', instruction: '' }],
                      })
                    }
                  >
                    添加字段
                  </Button>
                )}
              </div>
              <div className="flex flex-col gap-1.5">
                {editor.shotFields.map((f, i) => (
                  <div key={f.key} className="grid grid-cols-12 items-center gap-1.5 rounded-lg border border-line-soft bg-panel p-2">
                    <TextInput
                      aria-label={'逐镜头字段名称 ' + (i + 1)}
                      className="col-span-3"
                      value={f.label}
                      disabled={editor.readOnly}
                      maxLength={20}
                      placeholder="字段名"
                      onChange={(e) => updateShot(i, { label: e.target.value })}
                    />
                    <Select
                      aria-label={'逐镜头字段类型 ' + (i + 1)}
                      className="col-span-2 w-full"
                      value={f.type}
                      disabled={editor.readOnly}
                      options={TYPE_OPTIONS}
                      onChange={(e) => updateShot(i, { type: e.target.value as 'text' | 'list' })}
                    />
                    <TextInput
                      aria-label={'逐镜头字段提取说明 ' + (i + 1)}
                      className="col-span-5"
                      value={f.instruction}
                      disabled={editor.readOnly}
                      maxLength={300}
                      placeholder="提取说明 / 提示词"
                      onChange={(e) => updateShot(i, { instruction: e.target.value })}
                    />
                    {!editor.readOnly && (
                      <div className="col-span-2 flex items-center justify-end gap-0.5">
                        <button type="button" aria-label="上移" disabled={i === 0} onClick={() => patch({ shotFields: moveField(editor.shotFields, i, -1) })} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-panel-soft disabled:opacity-30">
                          <ArrowUp size={12} />
                        </button>
                        <button type="button" aria-label="下移" disabled={i === editor.shotFields.length - 1} onClick={() => patch({ shotFields: moveField(editor.shotFields, i, 1) })} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-panel-soft disabled:opacity-30">
                          <ArrowDown size={12} />
                        </button>
                        <button type="button" aria-label="删除字段" onClick={() => patch({ shotFields: editor.shotFields.filter((_, idx) => idx !== i) })} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-danger-soft hover:text-danger">
                          <Trash2 size={12} />
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>

            <section>
              <div className="mb-2 flex items-center gap-2">
                <h3 className="text-xs font-medium text-ink">整条视频字段</h3>
                {!editor.readOnly && (
                  <Button
                    size="sm"
                    className="ml-auto"
                    icon={<Plus size={12} />}
                    disabled={editor.videoFields.length >= 15}
                    onClick={() =>
                      patch({
                        videoFields: [...editor.videoFields, { key: nextKey('video'), label: '', type: 'text', source: 'text', badge: '', instruction: '' }],
                      })
                    }
                  >
                    添加字段
                  </Button>
                )}
              </div>
              <div className="flex flex-col gap-1.5">
                {editor.videoFields.map((f, i) => (
                  <div key={f.key} className="grid grid-cols-12 items-center gap-1.5 rounded-lg border border-line-soft bg-panel p-2">
                    <TextInput
                      aria-label={'整条字段名称 ' + (i + 1)}
                      className="col-span-2"
                      value={f.label}
                      disabled={editor.readOnly}
                      maxLength={20}
                      placeholder="字段名"
                      onChange={(e) => updateVideo(i, { label: e.target.value })}
                    />
                    <Select
                      aria-label={'整条字段类型 ' + (i + 1)}
                      className="col-span-1 w-full"
                      value={f.type}
                      disabled={editor.readOnly}
                      options={TYPE_OPTIONS}
                      onChange={(e) => updateVideo(i, { type: e.target.value as 'text' | 'list' })}
                    />
                    <Select
                      aria-label={'整条字段依据 ' + (i + 1)}
                      className="col-span-2 w-full"
                      value={f.source}
                      disabled={editor.readOnly}
                      options={SOURCE_OPTIONS}
                      onChange={(e) => updateVideo(i, { source: e.target.value as 'text' | 'audio' })}
                    />
                    <Select
                      aria-label={'整条字段 AI 标注 ' + (i + 1)}
                      className="col-span-2 w-full"
                      value={f.badge}
                      disabled={editor.readOnly}
                      options={BADGE_OPTIONS}
                      onChange={(e) => updateVideo(i, { badge: e.target.value as FieldBadge })}
                    />
                    <TextInput
                      aria-label={'整条字段提取说明 ' + (i + 1)}
                      className="col-span-3"
                      value={f.instruction}
                      disabled={editor.readOnly}
                      maxLength={300}
                      placeholder="提取说明 / 提示词"
                      onChange={(e) => updateVideo(i, { instruction: e.target.value })}
                    />
                    {!editor.readOnly && (
                      <div className="col-span-2 flex items-center justify-end gap-0.5">
                        <button type="button" aria-label="上移" disabled={i === 0} onClick={() => patch({ videoFields: moveField(editor.videoFields, i, -1) })} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-panel-soft disabled:opacity-30">
                          <ArrowUp size={12} />
                        </button>
                        <button type="button" aria-label="下移" disabled={i === editor.videoFields.length - 1} onClick={() => patch({ videoFields: moveField(editor.videoFields, i, 1) })} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-panel-soft disabled:opacity-30">
                          <ArrowDown size={12} />
                        </button>
                        <button type="button" aria-label="删除字段" onClick={() => patch({ videoFields: editor.videoFields.filter((_, idx) => idx !== i) })} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-danger-soft hover:text-danger">
                          <Trash2 size={12} />
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>

            {formError && <Notice tone="error">{formError}</Notice>}

            <div className="sticky bottom-0 flex items-center justify-end gap-2 border-t border-line-soft bg-panel pt-3">
              <Button size="sm" variant="ghost" onClick={() => setEditor(null)}>
                {editor.readOnly ? '关闭' : '取消'}
              </Button>
              {!editor.readOnly && (
                <Button size="sm" variant="primary" loading={create.isPending || update.isPending} onClick={save}>
                  保存
                </Button>
              )}
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="删除这个拆解模板？"
        description="旧报告保留当时的模板快照，不受影响；删除后新拆解不能再选它。"
        details={pendingDelete ? [{ label: '模板', value: pendingDelete.name }] : undefined}
        confirmLabel="删除"
        confirmTone="danger"
        busy={remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          remove.mutate(pendingDelete.id, {
            onSuccess: () => {
              toast('模板已删除', 'success');
              setPendingDelete(null);
            },
            onError: (e) => {
              toast(e instanceof Error ? e.message : '删除失败', 'error');
              setPendingDelete(null);
            },
          });
        }}
      />
    </TeardownShell>
  );
}
