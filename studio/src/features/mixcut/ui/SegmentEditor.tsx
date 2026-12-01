import { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, Trash2 } from 'lucide-react';
import type {
  MixcutCategoryOut,
  MixcutFrameworkConfig,
  MixcutSegment,
  MixcutTagOut,
} from '@/shared/api/schema';
import { Button, Chip, Segmented, Select } from '@/shared/ui';
import { ManualAssetPicker } from './ManualAssetPicker';

interface SegmentEditorProps {
  config: MixcutFrameworkConfig;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onChange: (config: MixcutFrameworkConfig) => void;
}

export function SegmentEditor({ config, categories, tags, onChange }: SegmentEditorProps) {
  const [picking, setPicking] = useState<number | null>(null);
  const segments = config.segments;
  const categoryAssetCount = useMemo(
    () => new Map(categories.map((category) => [category.id, category.assetCount])),
    [categories],
  );

  const update = (index: number, patch: Partial<MixcutSegment>) => {
    onChange({
      ...config,
      segments: segments.map((segment, at) =>
        at === index ? { ...segment, ...patch } : segment,
      ),
    });
  };

  const move = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= segments.length) return;
    const next = [...segments];
    const [item] = next.splice(index, 1);
    next.splice(target, 0, item);
    onChange({ ...config, segments: next });
  };

  const remove = (index: number) => {
    onChange({ ...config, segments: segments.filter((_, at) => at !== index) });
  };

  const add = () => {
    onChange({
      ...config,
      segments: [
        ...segments,
        {
          key: `s_${Math.random().toString(36).slice(2, 8)}`,
          categoryId: categories[0]?.id ?? '',
          mode: 'auto',
          tagIds: [],
          assetIds: [],
        },
      ],
    });
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-ink">框架</h3>
        <label className="flex items-center gap-1.5 text-meta text-ink-mute">
          同一块最多用
          <input
            type="number"
            min={1}
            max={50}
            aria-label="同一素材全单最多使用次数"
            value={config.limits?.assetMaxUsesPerOrder ?? 1}
            onChange={(event) =>
              onChange({
                ...config,
                limits: {
                  ...config.limits,
                  assetMaxUsesPerOrder: Math.max(1, Number(event.target.value) || 1),
                },
              })
            }
            className="h-7 w-16 rounded-md border border-line bg-panel px-2 text-xs text-ink outline-none"
          />
          次（整张工单）
        </label>
      </div>

      <p className="text-meta text-ink-mute xl:hidden">左右滑动查看完整表格</p>

      <div className="overflow-x-auto">
        <div className="min-w-[760px]">
          <div className="grid grid-cols-[28px_minmax(0,150px)_minmax(0,1.2fr)_72px_170px_96px] items-center gap-2 border-b border-line-soft px-2 pb-1 text-meta text-ink-mute">
            <span>顺序</span>
            <span>段落 / 子文件夹</span>
            <span>功能标签</span>
            <span>可挑素材</span>
            <span>固定某一块</span>
            <span />
          </div>

          {segments.map((segment, index) => {
            const manual = (segment.mode ?? 'auto') === 'manual';
            const fixedCount = (segment.assetIds ?? []).length;
            return (
              <div
                key={segment.key}
                className="grid grid-cols-[28px_minmax(0,150px)_minmax(0,1.2fr)_72px_170px_96px] items-start gap-2 border-b border-line-soft px-2 py-2 text-xs last:border-b-0"
              >
                <span className="pt-1 font-mono text-meta text-ink-mute">{index + 1}</span>

                <Select
                  block
                  aria-label={`第 ${index + 1} 段类别`}
                  value={segment.categoryId}
                  options={categories.map((category) => ({
                    value: category.id,
                    label: category.name,
                  }))}
                  onChange={(event) => update(index, { categoryId: event.target.value })}
                />

                <div className="flex flex-wrap gap-1 pt-0.5">
                  {manual ? (
                    <span className="text-meta text-ink-mute">固定素材时不看标签</span>
                  ) : tags.length === 0 ? (
                    <span className="text-meta text-ink-mute">还没有标签</span>
                  ) : (
                    tags.map((tag) => {
                      const checked = (segment.tagIds ?? []).includes(tag.id);
                      return (
                        <button
                          key={tag.id}
                          type="button"
                          onClick={() =>
                            update(index, {
                              tagIds: checked
                                ? (segment.tagIds ?? []).filter((id) => id !== tag.id)
                                : [...(segment.tagIds ?? []), tag.id],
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
                  title="按类别统计，标签筛选后会再收窄"
                >
                  {manual ? '已固定' : `${categoryAssetCount.get(segment.categoryId) ?? 0} 条`}
                </span>

                <div className="flex flex-col gap-1">
                  <Segmented
                    aria-label={`第 ${index + 1} 段选材方式`}
                    options={[
                      { value: 'auto', label: '自动挑' },
                      { value: 'manual', label: '固定' },
                    ]}
                    value={segment.mode ?? 'auto'}
                    onChange={(value) => update(index, { mode: value as MixcutSegment['mode'] })}
                  />
                  {manual && (
                    <Button size="sm" onClick={() => setPicking(index)}>
                      选素材（{fixedCount}）
                    </Button>
                  )}
                </div>

                <div className="flex justify-end gap-1">
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`第 ${index + 1} 段上移`}
                    onClick={() => move(index, -1)}
                  >
                    <ArrowUp size={13} />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`第 ${index + 1} 段下移`}
                    onClick={() => move(index, 1)}
                  >
                    <ArrowDown size={13} />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`删除第 ${index + 1} 段`}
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
        <Button size="sm" onClick={add} disabled={segments.length >= 20 || categories.length === 0}>
          + 加一段
        </Button>
        <p className="text-meta text-ink-mute">
          每段从对应类别挑一块；标签收窄可挑范围；同一素材全单最多用{' '}
          {config.limits?.assetMaxUsesPerOrder ?? 1} 次。
        </p>
      </div>

      {picking !== null && (
        <ManualAssetPicker
          open
          categoryId={segments[picking]?.categoryId ?? ''}
          value={segments[picking]?.assetIds ?? []}
          onClose={() => setPicking(null)}
          onConfirm={(assetIds) => update(picking, { assetIds })}
        />
      )}
    </div>
  );
}