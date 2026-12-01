import type { MixcutTagOut } from '@/shared/api/schema';
import { Chip, SearchInput } from '@/shared/ui';

interface MixcutAssetFiltersProps {
  q: string;
  onQChange: (value: string) => void;
  tags: MixcutTagOut[];
  tagIds: string[];
  onToggleTag: (tagId: string) => void;
}

export function MixcutAssetFilters({
  q,
  onQChange,
  tags,
  tagIds,
  onToggleTag,
}: MixcutAssetFiltersProps) {
  return (
    <div className="flex flex-col gap-2">
      <SearchInput
        aria-label="搜索素材"
        value={q}
        placeholder="搜索素材名…"
        onChange={(event) => onQChange(event.target.value)}
        wrapperClassName="w-full"
      />
      {tags.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-meta text-ink-mute">标签</span>
          {tags.map((tag) => (
            <button key={tag.id} type="button" onClick={() => onToggleTag(tag.id)}>
              <Chip tone={tagIds.includes(tag.id) ? 'primary' : 'default'}>
                {tag.name}
              </Chip>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}