import { useMemo } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, Trash2 } from 'lucide-react';
import type {
  MixcutCategoryOut,
  MixcutFolderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { Button, Chip, Select } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { flattenFolders } from '../model/folderTree';

/** 一段的可编辑范围：框架只有类别/标签，工单多出文件夹（与 05 的手选例外）。 */
export interface SegmentRangeRow {
  key: string;
  categoryId: string;
  tagIds?: string[];
  folderIds?: string[];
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
  /** 每段候选数（来自估算接口，去重后的原片数）；不传则显示类别规模 */
  poolCounts?: Record<string, number>;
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
  poolCounts,
  disabled = false,
  onChange,
}: SegmentEditorProps) {
  const categoryAssetCount = useMemo(
    () => new Map(categories.map((category) => [category.id, category.assetCount])),
    [categories],
  );
  const folderRows = useMemo(() => (folders ? flattenFolders(folders) : []), [folders]);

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
      },
    ]);
  };

  const gridClass = folders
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
        <div className={cn('min-w-[720px]', folders && 'min-w-[900px]')}>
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
            <span>候选素材</span>
            <span />
          </div>

          {segments.map((segment, index) => {
            const pickedFolders = segment.folderIds ?? [];
            const pickedTags = segment.tagIds ?? [];
            const count = poolCounts?.[segment.key];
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
                  onChange={(event) => update(index, { categoryId: event.target.value })}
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
                  {tags.length === 0 ? (
                    <span className="text-meta text-ink-mute">还没有标签</span>
                  ) : (
                    tags.map((tag) => {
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

                <span
                  className="pt-1 text-meta text-ink-mute"
                  title="当前产品、类别、目录与标签组合下，去重后可用的素材数"
                >
                  {count === undefined
                    ? `${categoryAssetCount.get(segment.categoryId) ?? 0} 条类别`
                    : `${count} 条可选`}
                </span>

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
                    disabled={disabled}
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
          每段从对应类别挑一块；目录与标签只收窄范围，不会越过产品与类别。
        </p>
      </div>
    </div>
  );
}
