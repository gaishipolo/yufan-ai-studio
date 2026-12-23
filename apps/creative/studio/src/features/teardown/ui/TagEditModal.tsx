import { useState } from 'react';
import { Plus, RotateCcw, Trash2 } from 'lucide-react';
import {
  Button,
  Chip,
  ConfirmDialog,
  Modal,
  Notice,
  Select,
  TextInput,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import {
  useAddTag,
  useDeleteTag,
  useReportOriginals,
  useRestoreReport,
  useTagGroups,
  useUpdateReportTags,
  useUpdateTag,
} from '@app/entities/teardown/api/teardown.queries';
import {
  STAGE_LABEL,
  STAGE_OPTIONS,
  formatRange,
  stageBlockClass,
  stageToValue,
  valueToStage,
} from '@app/entities/teardown/model/format';
import type {
  ReportRestoreInput,
  ReportTagUpdateInput,
  Tag,
  TagGroupWithTags,
  TagStage,
  TeardownReportView,
} from '@app/entities/teardown/model/types';

function buildPayload(
  report: TeardownReportView,
  groups: TagGroupWithTags[],
  videoSel: Record<string, string[]>,
  segSel: Record<number, string | null>,
  stripTagId?: string,
): ReportTagUpdateInput {
  const res = report.result!;
  const activeByGroup = new Map(groups.map((g) => [g.id, new Set(g.tags.map((t) => t.id))]));
  const videoGroups = groups.filter((g) => g.purpose === 'video');
  return {
    videoTags: videoGroups.map((g) => ({
      groupId: g.id,
      tagIds: (videoSel[g.id] ?? []).filter((id) => id !== stripTagId && (activeByGroup.get(g.id)?.has(id) ?? false)),
    })),
    segmentTags: res.structureSegments.map((seg) => {
      const chosen = segSel[seg.index] ?? null;
      return { segmentIndex: seg.index, tagId: chosen === stripTagId ? null : chosen };
    }),
    shotFunctionTags: res.shots.map((shot) => ({
      shotIndex: shot.index,
      tagIds: shot.functionTags.map((t) => t.tagId).filter((id) => id !== stripTagId),
    })),
  };
}

export function TagEditModal({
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
  const groupsQ = useTagGroups();
  if (!open) return null;
  return (
    <Modal open={open} onClose={onClose} title="改标签" width={880}>
      <div className="p-4.5">
        {groupsQ.isLoading || !groupsQ.data ? (
          <p className="py-8 text-center text-meta text-ink-mute">标签词表加载中…</p>
        ) : (
          <TagEditBody report={report} groups={groupsQ.data} onClose={onClose} onSaved={onSaved} />
        )}
      </div>
    </Modal>
  );
}

function TagEditBody({
  report,
  groups,
  onClose,
  onSaved,
}: {
  report: TeardownReportView;
  groups: TagGroupWithTags[];
  onClose: () => void;
  onSaved: (updated: TeardownReportView) => void;
}) {
  const updateReportTags = useUpdateReportTags();
  const restoreReport = useRestoreReport();
  const originalsQ = useReportOriginals(report.id, true);
  const originals = originalsQ.data;
  const [restoringKey, setRestoringKey] = useState<string | null>(null);
  const addTag = useAddTag();
  const updateTag = useUpdateTag();
  const deleteTag = useDeleteTag();

  const res = report.result!;
  const videoGroups = groups.filter((g) => g.purpose === 'video');
  const structureGroup = groups.find((g) => g.purpose === 'structure');
  const structureTags = structureGroup?.tags ?? [];

  const [videoSel, setVideoSel] = useState<Record<string, string[]>>(() => {
    const init: Record<string, string[]> = {};
    videoGroups.forEach((g) => {
      init[g.id] = res.videoTags.find((x) => x.groupId === g.id)?.tags.map((t) => t.tagId) ?? [];
    });
    return init;
  });
  const [segSel, setSegSel] = useState<Record<number, string | null>>(() => {
    const init: Record<number, string | null> = {};
    res.structureSegments.forEach((seg) => {
      init[seg.index] = seg.tagId;
    });
    return init;
  });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<{ tag: Tag; group: TagGroupWithTags } | null>(null);
  const [addingGroup, setAddingGroup] = useState<string | null>(null);
  const [newName, setNewName] = useState('');
  const [newStage, setNewStage] = useState<TagStage>(null);

  const resetSelections = (updated: TeardownReportView) => {
    const next = updated.result!;
    const initVideo: Record<string, string[]> = {};
    videoGroups.forEach((g) => {
      initVideo[g.id] = next.videoTags.find((x) => x.groupId === g.id)?.tags.map((t) => t.tagId) ?? [];
    });
    setVideoSel(initVideo);
    const initSeg: Record<number, string | null> = {};
    next.structureSegments.forEach((seg) => {
      initSeg[seg.index] = seg.tagId;
    });
    setSegSel(initSeg);
  };

  const doRestore = async (key: string, body: ReportRestoreInput) => {
    setError('');
    setRestoringKey(key);
    try {
      const updated = await restoreReport.mutateAsync({ reportId: report.id, restore: body });
      resetSelections(updated);
      onSaved(updated);
      toast('已恢复 AI 原标签', 'success');
    } catch (e) {
      setError(e instanceof Error ? e.message : '恢复 AI 原标签失败');
    } finally {
      setRestoringKey(null);
    }
  };

  const toggleVideo = (g: TagGroupWithTags, tagId: string) => {
    setVideoSel((prev) => {
      const cur = prev[g.id] ?? [];
      if (g.selectionMode === 'single') return { ...prev, [g.id]: cur.includes(tagId) ? [] : [tagId] };
      return { ...prev, [g.id]: cur.includes(tagId) ? cur.filter((x) => x !== tagId) : [...cur, tagId] };
    });
  };

  const saveSelections = async () => {
    setError('');
    if (!structureTags.length && res.structureSegments.some((s) => segSel[s.index])) {
      setError('结构段落标签词表为空');
      return;
    }
    setBusy(true);
    try {
      const updated = await updateReportTags.mutateAsync({
        reportId: report.id,
        update: buildPayload(report, groups, videoSel, segSel),
      });
      onSaved(updated);
      toast('标签已保存', 'success');
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存标签失败');
    } finally {
      setBusy(false);
    }
  };

  const applyAfterVocabChange = async (nextVideo: Record<string, string[]>, nextSeg: Record<number, string | null>, stripTagId?: string) => {
    const updated = await updateReportTags.mutateAsync({
      reportId: report.id,
      update: buildPayload(report, groups, nextVideo, nextSeg, stripTagId),
    });
    onSaved(updated);
  };

  const submitDelete = async () => {
    if (!pendingDelete) return;
    const { tag, group } = pendingDelete;
    setBusy(true);
    setError('');
    try {
      await deleteTag.mutateAsync(tag.id);
      let nextVideo = videoSel;
      let nextSeg = segSel;
      if (group.purpose === 'video') {
        nextVideo = { ...videoSel, [group.id]: (videoSel[group.id] ?? []).filter((id) => id !== tag.id) };
        setVideoSel(nextVideo);
      }
      if (group.purpose === 'structure') {
        nextSeg = { ...segSel };
        Object.keys(nextSeg).forEach((k) => {
          if (nextSeg[Number(k)] === tag.id) nextSeg[Number(k)] = null;
        });
        setSegSel(nextSeg);
      }
      await applyAfterVocabChange(nextVideo, nextSeg, tag.id);
      toast('已从全局词表删除「' + tag.name + '」，本报告已同步', 'success');
      setPendingDelete(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '删除标签失败');
    } finally {
      setBusy(false);
    }
  };

  const changeStage = async (tag: Tag, stage: TagStage) => {
    setBusy(true);
    setError('');
    try {
      await updateTag.mutateAsync({ tagId: tag.id, stage });
      await applyAfterVocabChange(videoSel, segSel);
      toast('阶段属性已更新，时间轴颜色已同步', 'success');
    } catch (e) {
      setError(e instanceof Error ? e.message : '修改阶段失败');
    } finally {
      setBusy(false);
    }
  };

  const submitAdd = async () => {
    if (!addingGroup) return;
    const group = groups.find((g) => g.id === addingGroup);
    if (!group) return;
    const name = newName.trim();
    if (!name) {
      setError('请填写标签名称');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const tag = await addTag.mutateAsync({
        groupId: group.id,
        name,
        stage: group.purpose === 'structure' ? newStage : undefined,
      });
      if (group.purpose === 'video') {
        const cur = videoSel[group.id] ?? [];
        const next = group.selectionMode === 'single' ? [tag.id] : [...cur, tag.id];
        setVideoSel((prev) => ({ ...prev, [group.id]: next }));
      }
      setAddingGroup(null);
      setNewName('');
      setNewStage(null);
      toast('已新增标签「' + tag.name + '」并写入全局词表', 'success');
    } catch (e) {
      setError(e instanceof Error ? e.message : '新增标签失败');
    } finally {
      setBusy(false);
    }
  };

  const renderAddRow = (group: TagGroupWithTags) => (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
      <TextInput
        aria-label={'新增' + group.name + '标签名称'}
        className="h-8 w-44 text-xs"
        value={newName}
        maxLength={20}
        placeholder="新标签名称"
        onChange={(e) => setNewName(e.target.value)}
      />
      {group.purpose === 'structure' && (
        <Select
          aria-label="新标签阶段"
          value={stageToValue(newStage)}
          options={STAGE_OPTIONS}
          onChange={(e) => setNewStage(valueToStage(e.target.value))}
        />
      )}
      <Button size="sm" variant="primary" loading={busy} onClick={() => void submitAdd()}>
        添加
      </Button>
      <Button size="sm" variant="ghost" onClick={() => { setAddingGroup(null); setNewName(''); setNewStage(null); }}>
        取消
      </Button>
    </div>
  );

  return (
    <div className="flex max-h-[68vh] flex-col gap-3 overflow-y-auto">
      {/* 整条视频标签 */}
      <section>
        <h3 className="text-xs font-medium text-ink">整条视频标签</h3>
        <div className="mt-2 flex flex-col gap-2.5">
          {videoGroups.map((g) => {
            const cur = videoSel[g.id] ?? [];
            return (
              <div key={g.id} className="rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-ink-soft">{g.name}</span>
                  <span className="text-meta text-ink-mute">{g.selectionMode === 'single' ? '单选' : '多选'}{!g.aiSelectable ? ' · 人工' : ''}</span>
                  {!g.aiSelectable && <Chip>手动标记</Chip>}
                  <button
                    type="button"
                    className="ml-auto inline-flex items-center gap-1 rounded-pill border border-line px-2 py-0.5 text-meta text-ink-soft hover:border-primary/60 hover:text-ink"
                    onClick={() => { setAddingGroup(addingGroup === g.id ? null : g.id); setNewName(''); setNewStage(null); setError(''); }}
                  >
                    <Plus size={11} /> 新增标签
                  </button>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  {g.tags.length === 0 && <span className="text-meta text-ink-mute">还没有标签，点「新增标签」添加</span>}
                  {g.tags.map((t) => {
                    const on = cur.includes(t.id);
                    return (
                      <span
                        key={t.id}
                        className={cn(
                          'inline-flex items-center overflow-hidden rounded-xs border text-meta',
                          on ? 'border-primary bg-primary text-white' : 'border-line bg-panel text-ink-soft',
                        )}
                      >
                        <button
                          type="button"
                          aria-pressed={on}
                          className="px-2 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                          onClick={() => toggleVideo(g, t.id)}
                        >
                          {t.name}
                        </button>
                        <button
                          type="button"
                          aria-label={'删除标签 ' + t.name}
                          className={cn('px-1 py-0.5', on ? 'hover:bg-cta-deep' : 'text-ink-mute hover:bg-danger-soft hover:text-danger')}
                          onClick={() => setPendingDelete({ tag: t, group: g })}
                        >
                          ×
                        </button>
                      </span>
                    );
                  })}
                </div>
                {originals && Object.prototype.hasOwnProperty.call(originals.videoTags, g.id) && (
                  <div className="mt-2 flex items-start gap-2 rounded-md border border-line-soft bg-panel px-2 py-1.5 text-meta leading-relaxed text-ink-mute">
                    <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">
                      AI 原标签：
                      {originals.videoTags[g.id].length > 0
                        ? originals.videoTags[g.id].map((t) => t.name).join('、')
                        : '（空）'}
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<RotateCcw size={11} />}
                      loading={restoringKey === 'video:' + g.id}
                      onClick={() => void doRestore('video:' + g.id, { videoTags: [g.id] })}
                      className="shrink-0"
                    >
                      恢复
                    </Button>
                  </div>
                )}
                {addingGroup === g.id && renderAddRow(g)}
              </div>
            );
          })}
        </div>
      </section>

      {/* 结构段落名 */}
      <section>
        <h3 className="text-xs font-medium text-ink">结构段落名与阶段</h3>
        <div className="mt-2 flex flex-col gap-1.5">
          {res.structureSegments.map((seg) => {
            const chosenId = segSel[seg.index] ?? '';
            const tag = structureTags.find((t) => t.id === chosenId);
            return (
              <div key={seg.index} className="flex flex-wrap items-center gap-2 rounded-lg border border-line-soft bg-panel p-2">
                <span className="font-mono text-meta tabular-nums text-ink-mute">段{seg.index + 1}</span>
                <span className="font-mono text-meta tabular-nums text-ink-soft">{formatRange(seg.startSec, seg.endSec)}</span>
                <Select
                  aria-label={'段落 ' + (seg.index + 1) + ' 标签'}
                  className="w-44"
                  value={chosenId}
                  options={[{ value: '', label: '未命名（补标签）' }, ...structureTags.map((t) => ({ value: t.id, label: t.name }))]}
                  onChange={(e) => setSegSel((prev) => ({ ...prev, [seg.index]: e.target.value || null }))}
                />
                {tag ? (
                  <span className={cn('inline-flex items-center rounded-xs border px-1.5 py-px text-meta', stageBlockClass(tag.stage))}>
                    {tag.stage ? STAGE_LABEL[tag.stage] : '未标阶段'}
                  </span>
                ) : (
                  <span className="text-meta text-warn-deep">未选到合适标签</span>
                )}
                {originals &&
                  Object.prototype.hasOwnProperty.call(originals.segments, String(seg.index)) && (
                    <span className="ml-auto inline-flex items-center gap-1.5 text-meta text-ink-mute">
                      AI 原标签：{originals.segments[String(seg.index)].label || '未命名'}
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<RotateCcw size={11} />}
                        loading={restoringKey === 'segment:' + seg.index}
                        onClick={() =>
                          void doRestore('segment:' + seg.index, { segments: [seg.index] })
                        }
                      >
                        恢复
                      </Button>
                    </span>
                  )}
              </div>
            );
          })}
        </div>
      </section>

      {/* 结构段落标签词表 */}
      {structureGroup && (
        <section className="rounded-lg border border-line bg-panel-soft/40 p-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-xs font-medium text-ink">结构段落标签词表</h3>
            <span className="text-meta text-ink-mute">阶段属性决定时间轴颜色</span>
            <button
              type="button"
              className="ml-auto inline-flex items-center gap-1 rounded-pill border border-line bg-panel px-2 py-0.5 text-meta text-ink-soft hover:border-primary/60 hover:text-ink"
              onClick={() => { setAddingGroup(addingGroup === structureGroup.id ? null : structureGroup.id); setNewName(''); setNewStage(null); setError(''); }}
            >
              <Plus size={11} /> 新增标签
            </button>
          </div>
          <div className="mt-2 flex flex-col gap-1">
            {structureTags.map((t) => (
              <div key={t.id} className="flex flex-wrap items-center gap-2">
                <span className={cn('inline-flex min-w-24 items-center rounded-xs border px-1.5 py-0.5 text-meta', stageBlockClass(t.stage))}>{t.name}</span>
                <Select
                  aria-label={t.name + ' 阶段'}
                  value={stageToValue(t.stage)}
                  options={STAGE_OPTIONS}
                  disabled={busy}
                  onChange={(e) => void changeStage(t, valueToStage(e.target.value))}
                />
                <button
                  type="button"
                  disabled={busy || structureTags.length <= 1}
                  aria-label={'删除标签 ' + t.name}
                  title={structureTags.length <= 1 ? '结构段落标签至少保留一个' : '从全局词表删除'}
                  className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-mute hover:bg-danger-soft hover:text-danger disabled:opacity-30"
                  onClick={() => setPendingDelete({ tag: t, group: structureGroup })}
                >
                  <Trash2 size={12} />
                </button>
              </div>
            ))}
          </div>
          {addingGroup === structureGroup.id && renderAddRow(structureGroup)}
        </section>
      )}

      {error && <Notice tone="error">{error}</Notice>}
      <Notice tone="info">新增、删除或修改阶段属性会改写全局词表并同步本报告；旧报告保留当时快照。</Notice>

      <div className="sticky bottom-0 flex items-center justify-end gap-2 border-t border-line-soft bg-panel pt-3">
        <Button size="sm" variant="ghost" onClick={onClose}>
          取消
        </Button>
        <Button size="sm" variant="primary" loading={busy || updateReportTags.isPending} onClick={() => void saveSelections()}>
          保存
        </Button>
      </div>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title={'从全局词表删除「' + (pendingDelete?.tag.name ?? '') + '」？'}
        description="删除会改全局词表并同步当前报告，以后拆解不可再选；旧报告保留当时结果。"
        details={pendingDelete ? [{ label: '标签组', value: pendingDelete.group.name }] : undefined}
        confirmLabel="删除"
        confirmTone="danger"
        busy={busy || deleteTag.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => void submitDelete()}
      />
    </div>
  );
}
