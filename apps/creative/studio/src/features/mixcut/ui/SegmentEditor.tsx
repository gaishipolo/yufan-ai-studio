import { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, Trash2 } from 'lucide-react';
import type {
  MixcutCategoryOut,
  MixcutFolderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { Button, Select } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatDurationRange } from '../model/duration';
import { flattenFolders } from '../model/folderTree';
import { ManualExceptionPicker } from './ManualExceptionPicker';
import { SegmentPoolPreview } from './SegmentPoolPreview';
import { TagChipPicker } from './TagChipPicker';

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
  /**
   * 片段时长（秒）：为空 = 整条原片；填了则从镜头边界随机取入点。
   * 原片更短时按实际长度截短（ADR-0004）。
   */
  clipDurationSec?: number | null;
  /** 整段倍速（0.5–2，默认 1）与音量（0–2，默认 1=原声） */
  speed?: number;
  volume?: number;
  /** 进入本段的转场：none/dissolve/flash（默认 none；首段忽略） */
  transition?: 'none' | 'dissolve' | 'flash';
  /** 画面要求：只作文本说明，不做自动语义核验 */
  visualRequirement?: string;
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
      ? 'grid-cols-[28px_minmax(0,140px)_minmax(0,150px)_minmax(0,1fr)_minmax(0,112px)_minmax(0,104px)_minmax(0,150px)_92px_96px]'
      : 'grid-cols-[28px_minmax(0,150px)_minmax(0,1fr)_minmax(0,112px)_minmax(0,104px)_minmax(0,150px)_92px_96px]'
    : folders
      ? 'grid-cols-[28px_minmax(0,140px)_minmax(0,150px)_minmax(0,1fr)_minmax(0,104px)_minmax(0,150px)_92px_96px]'
      : 'grid-cols-[28px_minmax(0,150px)_minmax(0,1fr)_minmax(0,104px)_minmax(0,150px)_92px_96px]';

  /** 片段时长：留空=整条；填值夹在 0.1–600 秒并保留 1 位小数。 */
  const clampClipSeconds = (raw: string): number => {
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return 0.1;
    return Math.min(600, Math.max(0.1, Math.round(parsed * 10) / 10));
  };
  const clampSpeed = (raw: string): number => {
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return 1;
    return Math.min(2, Math.max(0.5, Math.round(parsed * 10) / 10));
  };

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
            <span>片段时长</span>
            <span>倍速 / 音量 / 转场</span>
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
              <div key={segment.key} className="border-b border-line-soft last:border-b-0">
                <div className={cn('grid items-start gap-2 px-2 py-2 text-xs', gridClass)}>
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

                <div className="pt-0.5">
                  <TagChipPicker
                    tags={segmentTags}
                    value={pickedTags}
                    disabled={disabled}
                    emptyText="这个类别还没有标签"
                    onChange={(tagIds) => update(index, { tagIds })}
                  />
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

                <label
                  className="flex items-center gap-1 pt-0.5 text-meta text-ink-soft"
                  title="留空=整条原片；填了则从镜头边界随机取入点；素材更短时按实际长度"
                >
                  <input
                    type="number"
                    min={0.1}
                    max={600}
                    step={0.1}
                    aria-label={`第 ${index + 1} 段片段时长（秒）`}
                    value={segment.clipDurationSec ?? ''}
                    placeholder="整条"
                    disabled={disabled}
                    onChange={(event) => {
                      const raw = event.target.value;
                      update(index, {
                        clipDurationSec:
                          raw === '' ? undefined : clampClipSeconds(raw),
                      });
                    }}
                    className="h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs outline-none focus-ring"
                  />
                  <span className="text-ink-mute">秒</span>
                </label>

                <div className="flex flex-col gap-1 pt-0.5 text-meta text-ink-soft">
                  <label className="flex items-center gap-1">
                    <span className="w-8 shrink-0 text-ink-mute">倍速</span>
                    <input
                      type="number"
                      min={0.5}
                      max={2}
                      step={0.1}
                      aria-label={`第 ${index + 1} 段倍速`}
                      value={segment.speed ?? 1}
                      disabled={disabled}
                      onChange={(event) => {
                        const speed = clampSpeed(event.target.value);
                        update(index, { speed: speed === 1 ? undefined : speed });
                      }}
                      className="h-7 w-14 rounded-md border border-line bg-panel px-1.5 text-xs outline-none focus-ring"
                    />
                  </label>
                  <label className="flex items-center gap-1">
                    <span className="w-8 shrink-0 text-ink-mute">音量</span>
                    <input
                      type="number"
                      min={0}
                      max={200}
                      step={1}
                      aria-label={`第 ${index + 1} 段音量（%）`}
                      value={Math.round((segment.volume ?? 1) * 100)}
                      disabled={disabled}
                      onChange={(event) => {
                        const percent = Number(event.target.value);
                        const volume = Number.isFinite(percent)
                          ? Math.min(200, Math.max(0, Math.round(percent))) / 100
                          : 1;
                        update(index, { volume: volume === 1 ? undefined : volume });
                      }}
                      className="h-7 w-14 rounded-md border border-line bg-panel px-1.5 text-xs outline-none focus-ring"
                    />
                    <span className="text-ink-mute">%</span>
                  </label>
                  <label
                    className="flex items-center gap-1"
                    title={
                      index === 0
                        ? '首段没有上一段，转场会被忽略'
                        : '进入本段的转场：段内 fade，不改变总时长'
                    }
                  >
                    <span className="w-8 shrink-0 text-ink-mute">转场</span>
                    <select
                      aria-label={`第 ${index + 1} 段转场`}
                      value={segment.transition ?? 'none'}
                      disabled={disabled || index === 0}
                      onChange={(event) => {
                        const value = event.target.value as
                          | 'none'
                          | 'dissolve'
                          | 'flash';
                        update(index, {
                          transition: value === 'none' ? undefined : value,
                        });
                      }}
                      className="h-7 w-20 rounded-md border border-line bg-panel px-1 text-xs outline-none focus-ring disabled:opacity-60"
                    >
                      <option value="none">无</option>
                      <option value="dissolve">叠化</option>
                      <option value="flash">闪白</option>
                    </select>
                  </label>
                </div>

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
                <label className="flex items-center gap-2 px-2 pb-2 text-meta text-ink-soft">
                  <span className="shrink-0 text-ink-mute">画面要求</span>
                  <input
                    type="text"
                    maxLength={500}
                    aria-label={`第 ${index + 1} 段画面要求`}
                    value={segment.visualRequirement ?? ''}
                    placeholder="选填：景别、运镜、动作、道具等画面说明（不自动核验）"
                    disabled={disabled}
                    onChange={(event) => update(index, { visualRequirement: event.target.value })}
                    className="min-w-0 flex-1 rounded-md border border-line bg-panel px-2 py-1 text-meta text-ink outline-none placeholder:text-ink-mute focus-ring disabled:opacity-60"
                  />
                </label>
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

      <p className="text-meta text-ink-mute">
        片段时长：留空=整条原片；填了则从镜头边界随机取入点；素材更短时按实际长度。
      </p>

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
