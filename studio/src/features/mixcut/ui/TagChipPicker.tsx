import { Check } from 'lucide-react';
import type { MixcutTagOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { TAG_ACTIVE, TAG_IDLE, TAG_PILL } from '@/shared/ui/tagPill';

interface TagChipPickerProps {
  tags: MixcutTagOut[];
  value: string[];
  onChange: (tagIds: string[]) => void;
  emptyText?: string;
  disabled?: boolean;
}

/**
 * 标签多选胶囊：选中 = 暖石灰实心 + 勾选图标，未选 = 发丝线浅底。
 * 与素材库 / 混剪标签栏共用 tagPill 样式，并用图标提供颜色之外的选中提示。
 */
export function TagChipPicker({
  tags,
  value,
  onChange,
  emptyText,
  disabled = false,
}: TagChipPickerProps) {
  if (tags.length === 0) {
    return <p className="text-meta text-ink-mute">{emptyText ?? '还没有标签'}</p>;
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      {tags.map((tag) => {
        const selected = value.includes(tag.id);
        return (
          <button
            key={tag.id}
            type="button"
            aria-pressed={selected}
            disabled={disabled}
            className={cn(
              TAG_PILL,
              selected ? TAG_ACTIVE : TAG_IDLE,
              disabled && 'cursor-not-allowed opacity-60',
            )}
            onClick={() =>
              onChange(
                selected ? value.filter((id) => id !== tag.id) : [...value, tag.id],
              )
            }
          >
            {selected && <Check size={12} aria-hidden="true" className="shrink-0" />}
            {tag.name}
          </button>
        );
      })}
    </div>
  );
}
