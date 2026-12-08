import { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, Trash2 } from 'lucide-react';
import type {
  MixcutCategoryOut,
  MixcutFolderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { Button, Chip, Select } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatDurationRange } from '../model/duration';
import { flattenFolders } from '../model/folderTree';
import { ManualExceptionPicker } from './ManualExceptionPicker';
import { SegmentPoolPreview } from './SegmentPoolPreview';

/** 一段的可编辑范围：框架只有类别/标签，工单多出文件夹与手选例外。 */
export interface SegmentRangeRow {
  key: string;
  categoryId: string;
  tagIds?: string[];
  folderIds?: string[];
  /** 手动补充的素材库原片 id（可以越过目录/标签，但落在产品+类别内） */
  includeAssetIds?: string[];
  /** 手动取消的素材库原片 id（取消优先于补充） */
  excludeAssetIds?: string[];
}

interface SegmentEditorProps {
  segments: SegmentRangeRow[];
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  /**
   * 工单模式：传入当前产品的文件夹后出现「目录」列。
   * 框架不传 —— 框架不存文件夹，才能跨产品复用。
   */
  folders?: MixcutFolderOut[];
  /**
   * 工单模式：传了当前产品才出现「手选例外」列（补充/取消）。
   * 框架不传 —— 框架不存例外，产品在工单级选择。
   */
  productId?: string;
  /** 每段候选数（来自估算接口，去重后的原片数）；不传则显示类别规模 */
  poolCounts?: Record<string, number>;
  /**
   * 每段候选素材的时长区间（秒，来自估算接口）。
   *
   * 片段是**完整原片**（ADR-0001），时长不由用户定 —— 抽到哪条就多长，
   * 所以这里只能给上下界。没有它，用户只看得到「几条可选」，不知道成片会有多长。
   */
  poolDurations?: Record<string, { min: number | null; max: number | null }>;
  disabled?: boolean;
  onChange: (segments: SegmentRangeRow[]) => void;
}

/**
 * 段范围编辑器：类别（硬边界）→ 文件夹（软边界，默认含子树）→ 标签（软边界，组内 OR）。
 *
 * 候选数由调用方用估算接口算好传进来：这一段「实际能出几条」取决于产品、类别、
 * 目录与标签的全部组合，前端不自己猜。
 */
export function SegmentEditor({
  segments,
  categories,
  tags,
  folders,
  productId,
  poolCounts,
  poolDurations,
  disabled = false,
  onChange,
}: SegmentEditorProps) {
  const [pickerIndex, setPickerIndex] = useState<number | null>(null);
  const [previewIndex, setPreviewIndex] = useState<number | null>(null);
  const categoryAssetCount = useMemo(
    () => new Map(categories.map((category) => [category.id, category.assetCount])),
    [categories],
  );
  const folderRows = useMemo(() => (folders ? flattenFolders(folders) : []), [folders]);
  const manual = !!productId;
  const pickerSegment = pickerIndex === null ? null : segments[pickerIndex];
  const previewSegment = previewIndex === null ? null : segments[previewIndex];

  const update = (index: number, patch: Partial<SegmentRangeRow>) => {
    onChange(
      segments.map((segment, at) => (at === index ? { ...segment, ...patch } : segment)),
    );
  };

  const move = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= segments.length) return;
    const next = [...segments];
    const [item] = next.splice(index, 1);
    next.splice(target, 0, item);
    onChange(next);
  };

  const remove = (index: number) => {
    // 后端 `segments` 是 min_length=1：删到 0 段只会在预估/建单时才报错。
    if (segments.length <= 1) return;
    onChange(segments.filter((_, at) => at !== index));
  };

  const add = () => {
    onChange([
      ...segments,
      {
        key: `s_${Math.random().toString(36).slice(2, 8)}`,
        categoryId: categories[0]?.id ?? '',
        tagIds: [],
        folderIds: folders ? [] : undefined,
        includeAssetIds: manual ? [] : undefined,
        excludeAssetIds: manual ? [] : undefined,
      },
    ]);
  };

  // Tailwind 只能识别静态类名，不能拼字符串：列组合各写一份。
  // 「已选产品但目录还在加载」时 manual 有、folders 无，列数必须跟着实际渲染的格子走。
  const gridClass = manual
    ? folders
      ? 'grid-cols-[28px_minmax(0,140px)_minmax(0,150px)_minmax(0,1fr)_minmax(0,112px)_92px_96px]'
      : 'grid-cols-[28px_minmax(0,150px)_minmax(0,1fr)_minmax(0,112px)_92px_96px]'
    : folders
      ? 'grid-cols-[28px_minmax(0,140px)_minmax(0,150px)_minmax(0,1fr)_92px_96px]'
      : 'grid-cols-[28px_minmax(0,150px)_minmax(0,1fr)_92px_96px]';

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-ink">段落范围</h3>
        <span className="text-meta text-ink-mute">
          先按类别圈，再可选地收窄目录与标签；目录默认包含子目录
        </span>
      </div>

      <p className="text-meta text-ink-mute xl:hidden">左右滑动查看完整表格</p>

      <div className="overflow-x-auto">
        <div className={cn('min-w-[720px]', folders && 'min-w-[900px]', manual && 'min-w-[980px]')}>
          <div
            className={cn(
              'grid items-center gap-2 border-b border-line-soft px-2 pb-1 text-meta text-ink-mute',
              gridClass,
            )}
          >
            <span>顺序</span>
            <span>类别</span>
            {folders && <span>目录（可多选）</span>}
            <span>标签（组内任一）</span>
            {manual && <span>补充 / 取消</span>}
            <span>候选素材</span>
            <span />
          </div>

          {segments.map((segment, index) => {
            const pickedFolders = segment.folderIds ?? [];
            const pickedTags = segment.tagIds ?? [];
            const segmentTags = tags.filter(
              (tag) => tag.categoryId === segment.categoryId,
            );
            const includeCount = (segment.includeAssetIds ?? []).length;
            const excludeCount = (segment.excludeAssetIds ?? []).length;
            const count = poolCounts?.[segment.key];
            const bounds = poolDurations?.[segment.key];
            const durationText = formatDurationRange(bounds?.min, bounds?.max);
            return (
              <div
                key={segment.key}
                className={cn(
                  'grid items-start gap-2 border-b border-line-soft px-2 py-2 text-xs last:border-b-0',
                  gridClass,
                )}
              >
                <span className="pt-1 font-mono text-meta text-ink-mute">{index + 1}</span>

                <Select
                  block
                  aria-label={`第 ${index + 1} 段类别`}
                  value={segment.categoryId}
                  disabled={disabled}
                  options={categories.map((category) => ({
                    value: category.id,
                    label: category.name,
                  }))}
                  onChange={(event) => {
                    const categoryId = event.target.value;
                    // 类别是硬边界：换了类别，旧类别下的补充/取消都不再合法，
                    // 留着只会让预估报错、选择器又打不开（无法反选），所以直接清掉。
                    update(
                      index,
                      categoryId === segment.categoryId
                        ? { categoryId }
                        : {
                            categoryId,
                            tagIds: [],
                            includeAssetIds: [],
                            excludeAssetIds: [],
                          },
                    );
                  }}
                />

                {folders && (
                  <details className="relative">
                    <summary
                      className={cn(
                        'flex h-8 cursor-pointer list-none items-center justify-between gap-2 rounded-md border border-line bg-panel px-2 text-xs text-ink-soft',
                        disabled && 'pointer-events-none opacity-60',
                      )}
                      aria-label={`第 ${index + 1} 段目录`}
                    >
                      <span className="truncate">
                        {pickedFolders.length === 0
                          ? '全部目录'
                          : `已选 ${pickedFolders.length} 个目录`}
                      </span>
                      <ChevronDown size={12} className="shrink-0 text-ink-mute" />
                    </summary>
                    <div className="absolute z-20 mt-1 max-h-60 w-64 overflow-auto rounded-md border border-line bg-panel p-1 shadow-lg">
                      <label className="flex items-center gap-2 rounded px-1.5 py-1 text-meta text-ink-soft hover:bg-panel-soft">
                        <input
                          type="checkbox"
                          aria-label={`第 ${index + 1} 段全部目录`}
                          checked={pickedFolders.length === 0}
                          onChange={() => update(index, { folderIds: [] })}
                        />
                        全部目录
                      </label>
                      {folderRows.length === 0 ? (
                        <p className="px-1.5 py-2 text-meta text-ink-mute">这个产品还没有目录</p>
                      ) : (
                        folderRows.map(({ folder, depth }) => {
                          const checked = pickedFolders.includes(folder.id);
                          return (
                            <label
                              key={folder.id}
                              className="flex items-center gap-2 rounded px-1.5 py-1 text-meta text-ink-soft hover:bg-panel-soft"
                              style={{ paddingLeft: 6 + depth * 14 }}
                            >
                              <input
                                type="checkbox"
                                aria-label={`第 ${index + 1} 段目录 ${folder.name}`}
                                checked={checked}
                                onChange={() =>
                                  update(index, {
                                    folderIds: checked
                                      ? pickedFolders.filter((id) => id !== folder.id)
                                      : [...pickedFolders, folder.id],
                                  })
                                }
                              />
                              <span className="truncate">{folder.name}</span>
                              <span className="ml-auto text-ink-mute">{folder.assetCount}</span>
                            </label>
                          );
                        })
                      )}
                    </div>
                  </details>
                )}

                <div className="flex flex-wrap gap-1 pt-0.5">
                  {segmentTags.length === 0 ? (
                    <span className="text-meta text-ink-mute">这个类别还没有标签</span>
                  ) : (
                    segmentTags.map((tag) => {
                      const checked = pickedTags.includes(tag.id);
                      return (
                        <button
                          key={tag.id}
                          type="button"
                          disabled={disabled}
                          onClick={() =>
                            update(index, {
                              tagIds: checked
                                ? pickedTags.filter((id) => id !== tag.id)
                                : [...pickedTags, tag.id],
                            })
                          }
                        >
                          <Chip tone={checked ? 'primary' : 'default'}>{tag.name}</Chip>
                        </button>
                      );
                    })
                  )}
                </div>

                {manual && (
                  <Button
                    size="sm"
                    aria-label={`第 ${index + 1} 段补充或取消素材`}
                    title="补充当前产品、当前类别里范围外的素材，或取消候选池里的素材"
                    disabled={disabled}
                    onClick={() => setPickerIndex(index)}
                  >
                    <span className="whitespace-nowrap font-mono text-meta">
                      补 {includeCount} · 取 {excludeCount}
                    </span>
                  </Button>
                )}

                {manual ? (
                  <button
                    type="button"
                    aria-label={`第 ${index + 1} 段候选素材`}
                    title="查看这一段会用到的素材"
                    onClick={() => setPreviewIndex(index)}
                    className="pt-1 text-left text-meta text-ink-mute hover:text-ink"
                  >
                    <span className="block">
                      {count === undefined
                        ? `${categoryAssetCount.get(segment.categoryId) ?? 0} 条类别`
                        : `${count} 条可选`}
                    </span>
                    {durationText ? (
                      <span className="block">{durationText}</span>
                    ) : null}
                  </button>
                ) : (
                  <span
                    className="pt-1 text-meta text-ink-mute"
                    title="当前产品、类别、目录与标签组合下，去重后可用的素材数"
                  >
                    <span className="block">
                      {count === undefined
                        ? `${categoryAssetCount.get(segment.categoryId) ?? 0} 条类别`
                        : `${count} 条可选`}
                    </span>
                    {durationText ? (
                      <span className="block">{durationText}</span>
                    ) : null}
                  </span>
                )}

                <div className="flex justify-end gap-1">
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`第 ${index + 1} 段上移`}
                    disabled={disabled}
                    onClick={() => move(index, -1)}
                  >
                    <ArrowUp size={13} />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`第 ${index + 1} 段下移`}
                    disabled={disabled}
                    onClick={() => move(index, 1)}
                  >
                    <ArrowDown size={13} />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`删除第 ${index + 1} 段`}
                    title={segments.length <= 1 ? '至少保留一段' : undefined}
                    disabled={disabled || segments.length <= 1}
                    onClick={() => remove(index)}
                  >
                    <Trash2 size={13} />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button size="sm" onClick={add} disabled={disabled || segments.length >= 20 || categories.length === 0}>
          + 加一段
        </Button>
        <p className="text-meta text-ink-mute">
          目录与标签只收窄范围；手动补充可以越过目录/标签，但不会越过产品与类别。
        </p>
      </div>

      {manual && pickerSegment && (
        <ManualExceptionPicker
          open={pickerIndex !== null}
          index={(pickerIndex ?? 0) + 1}
          productId={productId}
          tags={tags}
          segment={{
            key: pickerSegment.key,
            categoryId: pickerSegment.categoryId,
            tagIds: pickerSegment.tagIds ?? [],
            folderIds: pickerSegment.folderIds ?? [],
            includeAssetIds: pickerSegment.includeAssetIds ?? [],
            excludeAssetIds: pickerSegment.excludeAssetIds ?? [],
          }}
          onChange={(patch) => {
            if (pickerIndex === null) return;
            update(pickerIndex, patch);
          }}
          onClose={() => setPickerIndex(null)}
        />
      )}

      {manual && previewSegment && (
        <SegmentPoolPreview
          open={previewIndex !== null}
          index={(previewIndex ?? 0) + 1}
          productId={productId ?? ''}
          segment={{
            key: previewSegment.key,
            categoryId: previewSegment.categoryId,
            tagIds: previewSegment.tagIds ?? [],
            folderIds: previewSegment.folderIds ?? [],
            includeAssetIds: previewSegment.includeAssetIds ?? [],
            excludeAssetIds: previewSegment.excludeAssetIds ?? [],
          }}
          tags={tags}
          onClose={() => setPreviewIndex(null)}
        />
      )}
    </div>
  );
}
