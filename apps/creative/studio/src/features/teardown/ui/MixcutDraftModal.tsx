import { useEffect, useMemo, useRef, useState } from 'react';
import type { MixcutFrameworkConfig } from '@/shared/api/schema';
import { Button, FormField, Modal, Notice, Select, Skeleton, TextInput } from '@/shared/ui';
import { useCan } from '@/shared/access';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { formatRange, stageBlockClass } from '@app/entities/teardown/model/format';
import { useMixcutDraft } from '@app/entities/teardown/api/teardown.queries';
import {
  useMixcutTaxonomy,
  useSaveMixcutFramework,
} from '@app/entities/mixcut/api/mixcut.queries';
import { TagChipPicker } from '@app/features/mixcut/ui/TagChipPicker';
import type { MixcutDraftSegment } from '@app/entities/teardown/model/types';

const STAGE_LABELS: Record<MixcutDraftSegment['sourceStage'], string> = {
  opening: '开头',
  middle: '中段',
  ending: '结尾',
  unmarked: '未标阶段',
};

interface DraftRow {
  key: string;
  categoryId: string;
  tagIds: string[];
  clipDurationSec: string;
  visualRequirement: string;
  source: MixcutDraftSegment;
}

export function MixcutDraftModal({
  open,
  onClose,
  reportId,
}: {
  open: boolean;
  onClose: () => void;
  reportId: string;
}) {
  const draftQ = useMixcutDraft(reportId, open);
  const taxonomyQ = useMixcutTaxonomy({}, { enabled: open });
  const save = useSaveMixcutFramework();
  const canWrite = useCan('mixcut:framework:write');
  const [name, setName] = useState('');
  const [reuseCap, setReuseCap] = useState('0');
  const [rows, setRows] = useState<DraftRow[]>([]);
  const seededRef = useRef('');
  const draft = draftQ.data;

  useEffect(() => {
    if (!open) {
      seededRef.current = '';
      return;
    }
    if (!draft) return;
    const seedKey = reportId + '|' + draft.sourceReportId;
    if (seededRef.current === seedKey) return;
    seededRef.current = seedKey;
    setName(draft.name);
    setReuseCap(String(draft.limits.assetMaxUsesPerOrder ?? 0));
    setRows(
      draft.segments.map((segment) => ({
        key: segment.key,
        categoryId: segment.categoryId ?? '',
        tagIds: [...(segment.tagIds ?? [])],
        clipDurationSec: segment.clipDurationSec == null ? '' : String(segment.clipDurationSec),
        visualRequirement: segment.visualRequirement ?? '',
        source: segment,
      })),
    );
  }, [open, reportId, draft]);

  const categories = useMemo(() => taxonomyQ.data?.categories ?? [], [taxonomyQ.data]);
  const tags = useMemo(() => taxonomyQ.data?.tags ?? [], [taxonomyQ.data]);

  const patchRow = (index: number, patch: Partial<DraftRow>) => {
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  };

  const persist = () => {
    if (!canWrite) return;
    if (!name.trim()) {
      toast('给这个混剪框架起个名字');
      return;
    }
    if (rows.length === 0) {
      toast('至少保留一段');
      return;
    }
    if (rows.some((row) => !row.categoryId)) {
      toast('请为每一段选择混剪类别');
      return;
    }
    const cap = Math.max(0, Math.min(50, Math.round(Number(reuseCap) || 0)));
    const segments = rows.map((row) => {
      const raw = row.clipDurationSec.trim();
      const seconds = Number(raw);
      const clip =
        raw === '' || !Number.isFinite(seconds) || seconds <= 0
          ? undefined
          : Math.round(Math.min(600, Math.max(0.1, seconds)) * 10) / 10;
      return {
        key: row.key,
        categoryId: row.categoryId,
        tagIds: row.tagIds,
        ...(clip == null ? {} : { clipDurationSec: clip }),
        ...(row.visualRequirement.trim()
          ? { visualRequirement: row.visualRequirement.trim().slice(0, 500) }
          : {}),
      };
    });
    const config: MixcutFrameworkConfig = {
      schemaVersion: 2,
      segments,
      limits: { assetMaxUsesPerOrder: cap, cutMaxDurationSec: null },
      settings: {},
      dedupe: { visualLevel: 'none', voiceover: 'off' },
      ...(draft
        ? { sourceReportId: draft.sourceReportId, sourceTitle: draft.sourceTitle }
        : {}),
    };
    save.create.mutate(
      { name: name.trim(), config },
      {
        onSuccess: () => {
          toast('已保存为混剪框架', 'success');
          onClose();
        },
        onError: (err) =>
          toast(err instanceof Error && err.message ? err.message : '保存失败，请稍后重试', 'error'),
      },
    );
  };

  const busy = save.create.isPending;

  return (
    <Modal open={open} onClose={onClose} title="生成混剪框架草稿" width={920}>
      <div className="flex max-h-[76vh] flex-col gap-3 overflow-y-auto p-4.5">
        <p className="text-meta leading-relaxed text-ink-mute">
          草稿按拆解报告的段落顺序生成，建议时长取段落时长；混剪类别需在保存前为每一段选择，标签可选。
        </p>
        {draftQ.isLoading ? (
          <div className="flex flex-col gap-2.5">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-28 w-full" />
            <Skeleton className="h-28 w-full" />
          </div>
        ) : draftQ.isError ? (
          <Notice tone="error">
            草稿加载失败：
            {draftQ.error instanceof Error && draftQ.error.message
              ? draftQ.error.message
              : '请稍后重试'}
            <div className="mt-2">
              <Button size="sm" onClick={() => void draftQ.refetch()}>
                重试
              </Button>
            </div>
          </Notice>
        ) : draft ? (
          <>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_200px]">
              <FormField label="框架名称" htmlFor="mixcut-draft-name">
                <TextInput
                  id="mixcut-draft-name"
                  value={name}
                  maxLength={80}
                  onChange={(e) => setName(e.target.value)}
                />
              </FormField>
              <FormField
                label="同一素材最多用几次（0=不限）"
                htmlFor="mixcut-draft-cap"
              >
                <TextInput
                  id="mixcut-draft-cap"
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  value={reuseCap}
                  onChange={(e) => setReuseCap(e.target.value)}
                />
              </FormField>
            </div>
            {rows.map((row, index) => {
              const categoryTags = row.categoryId
                ? tags.filter((tag) => tag.categoryId === row.categoryId)
                : [];
              return (
                <section
                  key={row.key}
                  className="rounded-lg border border-line-soft bg-panel-soft/30 p-3"
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex h-5 w-5 items-center justify-center rounded-md bg-primary text-meta font-semibold text-white">
                      {index + 1}
                    </span>
                    <span className="text-xs font-medium text-ink">
                      {row.source.sourceLabel || '未命名段落'}
                    </span>
                    <span
                      className={cn(
                        'inline-flex items-center rounded-xs border px-1.5 py-px text-meta',
                        stageBlockClass(
                          row.source.sourceStage === 'unmarked' ? null : row.source.sourceStage,
                        ),
                      )}
                    >
                      {STAGE_LABELS[row.source.sourceStage]}
                    </span>
                    <span className="font-mono text-meta tabular-nums text-ink-mute">
                      {formatRange(row.source.startSec, row.source.endSec)}
                    </span>
                  </div>
                  {row.source.sourceFunctionTags.length > 0 && (
                    <p className="mt-1 text-meta text-ink-mute">
                      参考功能标签：{row.source.sourceFunctionTags.join('、')}
                    </p>
                  )}
                  <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <FormField label="混剪类别（必选）" htmlFor={'mixcut-draft-cat-' + row.key}>
                      <Select
                        id={'mixcut-draft-cat-' + row.key}
                        aria-label={'第 ' + (index + 1) + ' 段混剪类别'}
                        block
                        value={row.categoryId}
                        options={[
                          { value: '', label: '选择混剪类别' },
                          ...categories.map((category) => ({
                            value: category.id,
                            label: category.name,
                          })),
                        ]}
                        onChange={(e) =>
                          patchRow(index, { categoryId: e.target.value, tagIds: [] })
                        }
                      />
                    </FormField>
                    <FormField label="片段时长（秒）" htmlFor={'mixcut-draft-dur-' + row.key}>
                      <TextInput
                        id={'mixcut-draft-dur-' + row.key}
                        type="number"
                        min={0.1}
                        max={600}
                        step={0.1}
                        placeholder="整条"
                        value={row.clipDurationSec}
                        onChange={(e) => patchRow(index, { clipDurationSec: e.target.value })}
                      />
                    </FormField>
                  </div>
                  <div className="mt-2">
                    <p className="mb-1 text-meta text-ink-mute">标签（可选，同一类别下可多选）</p>
                    {row.categoryId ? (
                      <TagChipPicker
                        tags={categoryTags}
                        value={row.tagIds}
                        emptyText="这个类别还没有标签"
                        onChange={(tagIds) => patchRow(index, { tagIds })}
                      />
                    ) : (
                      <p className="text-meta text-ink-mute">先选类别再选标签</p>
                    )}
                  </div>
                  <FormField
                    label="画面要求"
                    htmlFor={'mixcut-draft-visual-' + row.key}
                    className="mt-2"
                  >
                    <textarea
                      id={'mixcut-draft-visual-' + row.key}
                      rows={2}
                      maxLength={500}
                      value={row.visualRequirement}
                      placeholder="选填：景别、运镜、动作、道具等画面说明（只做文本说明，不自动核验）"
                      onChange={(e) => patchRow(index, { visualRequirement: e.target.value })}
                      className="w-full rounded-lg border border-line bg-panel px-3 py-2 text-xs leading-relaxed text-ink outline-none placeholder:text-ink-mute focus:border-primary-line focus:ring-2 focus:ring-primary/70"
                    />
                  </FormField>
                </section>
              );
            })}
            {!canWrite && (
              <Notice tone="info">当前账号没有保存混剪框架的权限，请联系管理员或到混剪框架页保存。</Notice>
            )}
          </>
        ) : null}
        <div className="sticky bottom-0 flex items-center justify-end gap-2 border-t border-line-soft bg-panel pt-3">
          <Button size="sm" variant="ghost" onClick={onClose} disabled={busy}>
            关闭
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={busy}
            disabled={!draft || busy || !canWrite || rows.length === 0}
            title={!canWrite ? '需要混剪框架写权限' : undefined}
            onClick={persist}
          >
            保存为框架
          </Button>
        </div>
      </div>
    </Modal>
  );
}
