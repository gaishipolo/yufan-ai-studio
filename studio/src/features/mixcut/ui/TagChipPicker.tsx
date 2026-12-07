import type { MixcutTagOut } from '@/shared/api/schema';
import { Chip } from '@/shared/ui';

interface TagChipPickerProps {
  tags: MixcutTagOut[];
  value: string[];
  onChange: (tagIds: string[]) => void;
  emptyText?: string;
}

export function TagChipPicker({ tags, value, onChange, emptyText }: TagChipPickerProps) {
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
            className="rounded-xs focus-ring"
            onClick={() =>
              onChange(
                selected ? value.filter((id) => id !== tag.id) : [...value, tag.id],
              )
            }
          >
            <Chip tone={selected ? 'primary' : 'default'}>{tag.name}</Chip>
          </button>
        );
      })}
    </div>
  );
}