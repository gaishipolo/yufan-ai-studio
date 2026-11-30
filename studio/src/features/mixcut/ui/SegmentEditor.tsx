import { useState } from 'react';
import { ArrowDown, ArrowUp, Trash2 } from 'lucide-react';
import type {
  MixcutCategoryOut,
  MixcutFrameworkConfig,
  MixcutSegment,
  MixcutTagOut,
} from '@/shared/api/schema';
import { Button, Chip } from '@/shared/ui';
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
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold text-ink">段</h3>
        <label className="flex items-center gap-1.5 text-meta text-ink-mute">
          一个素材一批最多用
          <input
            type="number"
            min={1}
            max={50}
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
          次
        </label>
      </div>

      {segments.map((segment, index) => (
        <div key={segment.key} className="rounded-panel border border-line bg-panel p-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-5 text-center font-mono text-meta text-ink-mute">{index + 1}</span>
            <select
              value={segment.categoryId}
              onChange={(event) => update(index, { categoryId: event.target.value })}
              className="h-8 rounded-md border border-line bg-panel px-2 text-xs"
            >
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </select>
            <div className="flex overflow-hidden rounded-md border border-line">
              {(['auto', 'manual'] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => update(index, { mode })}
                  className={
                    (segment.mode ?? 'auto') === mode
                      ? 'bg-panel-soft px-2.5 py-1 text-xs font-semibold text-ink'
                      : 'px-2.5 py-1 text-xs text-ink-mute'
                  }
                >
                  {mode === 'auto' ? '自动挑' : '手动指定'}
                </button>
              ))}
            </div>
            <div className="ml-auto flex gap-1">
              <Button size="sm" variant="ghost" onClick={() => move(index, -1)}>
                <ArrowUp size={13} />
              </Button>
              <Button size="sm" variant="ghost" onClick={() => move(index, 1)}>
                <ArrowDown size={13} />
              </Button>
              <Button size="sm" variant="ghost" onClick={() => remove(index)}>
                <Trash2 size={13} />
              </Button>
            </div>
          </div>

          {(segment.mode ?? 'auto') === 'auto' ? (
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <span className="text-meta text-ink-mute">允许标签</span>
              {tags.length === 0 && <span className="text-meta text-ink-mute">（还没有标签）</span>}
              {tags.map((tag) => {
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
              })}
            </div>
          ) : (
            <div className="mt-2 flex items-center gap-2">
              <span className="text-meta text-ink-mute">
                已固定 {(segment.assetIds ?? []).length} 条
              </span>
              <Button size="sm" onClick={() => setPicking(index)}>
                选素材
              </Button>
            </div>
          )}
        </div>
      ))}

      <Button size="sm" onClick={add} disabled={segments.length >= 20 || categories.length === 0}>
        + 加一段
      </Button>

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