import { useMemo, useState } from 'react';
import type { MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { Skeleton } from '@/shared/ui';
import {
  TAG_ACTIVE,
  TAG_IDLE,
  TAG_PILL,
  TAG_ROW_LABEL,
  TAG_SEARCH_INPUT,
} from '@/shared/ui/tagPill';

interface MixcutTagBarProps {
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  /** 'all' / 类别 id / 未分类哨兵 */
  categoryId: string;
  unclassifiedId: string;
  selectedTagId: string | null;
  unclassifiedCount: number;
  scopeCategoryTotal: number;
  loading?: boolean;
  onCategoryChange: (categoryId: string) => void;
  onTagChange: (tag: MixcutTagOut | null) => void;
}

function CountBadge({ count, active }: { count: number; active: boolean }) {
  return (
    <span
      className={cn(
        'min-w-[18px] rounded-xs px-1 text-center text-xs tabular-nums',
        active ? 'bg-white/25 text-white' : 'bg-panel text-ink-mute',
      )}
    >
      {count}
    </span>
  );
}

export function MixcutTagBar({
  categories,
  tags,
  categoryId,
  unclassifiedId,
  selectedTagId,
  unclassifiedCount,
  scopeCategoryTotal,
  loading = false,
  onCategoryChange,
  onTagChange,
}: MixcutTagBarProps) {
  const [categoryQuery, setCategoryQuery] = useState('');
  const [tagQuery, setTagQuery] = useState('');
  const [showZeroTags, setShowZeroTags] = useState(false);
  const categoryTags = useMemo(() => {
    if (categoryId === 'all') return tags;
    if (categoryId === unclassifiedId) return [];
    return tags.filter((tag) => tag.categoryId === categoryId);
  }, [categoryId, tags, unclassifiedId]);
  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );

  if (loading) {
    return (
      <div className="space-y-1.5" role="group" aria-label="类别与标签筛选" aria-busy>
        {[0, 1].map((row) => (
          <div key={row} className="flex min-h-[30px] flex-wrap items-center gap-1.5">
            <Skeleton className="h-4 w-10" />
            <Skeleton className="h-[26px] w-28" />
            {Array.from({ length: 5 }, (_, index) => (
              <Skeleton key={index} className="h-[26px] w-20" />
            ))}
          </div>
        ))}
      </div>
    );
  }

  const visibleCategories = categories.filter((category) =>
    category.name.includes(categoryQuery.trim()),
  );
  const visibleTags = categoryTags.filter((tag) => tag.name.includes(tagQuery.trim()));
  const hasNonZeroTags = visibleTags.some((tag) => (tag.assetCount ?? 0) > 0);
  const zeroCountTags = visibleTags.filter(
    (tag) => (tag.assetCount ?? 0) === 0 && tag.id !== selectedTagId,
  );
  /* 全 0 时铺一墙空标签既占地方又全是死路：只留一句说明。
     有非空标签时才折叠 0 条标签，让筛选区先露出能筛的东西。 */
  const allTagsZero = visibleTags.length > 0 && !hasNonZeroTags && !selectedTagId;
  const canCollapseZeroTags = zeroCountTags.length > 0 && hasNonZeroTags;
  const hiddenZeroTagCount = canCollapseZeroTags && !showZeroTags ? zeroCountTags.length : 0;
  const shownTags = allTagsZero
    ? []
    : hiddenZeroTagCount > 0
      ? visibleTags.filter((tag) => (tag.assetCount ?? 0) > 0 || tag.id === selectedTagId)
      : visibleTags;
  const hasFilter = categoryId !== 'all' || selectedTagId !== null;
  /* 未分类视图的标签行整行是说明文字，页面工具条已有清除入口，这里不再重复一个同名控件。 */
  const showClear = hasFilter && categoryId !== unclassifiedId;

  return (
    <div className="space-y-1.5" role="group" aria-label="类别与标签筛选">
      <div
        role="group"
        aria-label="类别筛选"
        className="flex min-h-[30px] flex-wrap items-center gap-1.5"
      >
        <span className={TAG_ROW_LABEL}>类别</span>
        <input
          type="search"
          value={categoryQuery}
          onChange={(event) => setCategoryQuery(event.target.value)}
          aria-label="搜索类别"
          placeholder="搜索…"
          className={TAG_SEARCH_INPUT}
        />
        <button
          type="button"
          aria-label="全部类别"
          aria-pressed={categoryId === 'all'}
          title="清空类别与标签筛选"
          onClick={() => onCategoryChange('')}
          className={cn(TAG_PILL, categoryId === 'all' ? TAG_ACTIVE : TAG_IDLE)}
        >
          全部
          <CountBadge count={scopeCategoryTotal} active={categoryId === 'all'} />
        </button>
        {visibleCategories.map((category) => {
          const active = categoryId === category.id;
          const weak = (category.assetCount ?? 0) === 0 && !active;
          return (
            <button
              key={category.id}
              type="button"
              aria-pressed={active}
              onClick={() => onCategoryChange(active ? '' : category.id)}
              title={`筛选「${category.name}」`}
              className={cn(TAG_PILL, active ? TAG_ACTIVE : TAG_IDLE, weak && 'opacity-60')}
            >
              <span className="max-w-[150px] truncate">{category.name}</span>
              <CountBadge count={category.assetCount ?? 0} active={active} />
            </button>
          );
        })}
        <button
          type="button"
          aria-pressed={categoryId === unclassifiedId}
          onClick={() =>
            onCategoryChange(categoryId === unclassifiedId ? '' : unclassifiedId)
          }
          title="筛选还没有类别归属的素材"
          className={cn(
            TAG_PILL,
            categoryId === unclassifiedId ? TAG_ACTIVE : TAG_IDLE,
            unclassifiedCount === 0 && categoryId !== unclassifiedId && 'opacity-60',
          )}
        >
          未分类
          <CountBadge count={unclassifiedCount} active={categoryId === unclassifiedId} />
        </button>
        {showClear && (
          <button
            type="button"
            onClick={() => {
              onTagChange(null);
              onCategoryChange('');
            }}
            className="shrink-0 text-body text-ink-mute underline-offset-2 transition-colors hover:text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
          >
            清除筛选
          </button>
        )}
      </div>

      <div
        role="group"
        aria-label="标签筛选"
        className="flex min-h-[30px] flex-wrap items-center gap-1.5"
      >
        <span className={TAG_ROW_LABEL}>标签</span>
        <input
          type="search"
          value={tagQuery}
          onChange={(event) => setTagQuery(event.target.value)}
          aria-label="搜索标签"
          placeholder="搜索…"
          disabled={categoryId === unclassifiedId}
          className={TAG_SEARCH_INPUT}
        />
        {categoryId === unclassifiedId ? (
          <span className="text-xs text-ink-mute">未分类素材没有标签</span>
        ) : (
          <>
            <button
              type="button"
              aria-label="全部标签"
              aria-pressed={!selectedTagId}
              onClick={() => onTagChange(null)}
              className={cn(TAG_PILL, !selectedTagId ? TAG_ACTIVE : TAG_IDLE)}
            >
              全部
            </button>
            {shownTags.map((tag) => {
              const active = selectedTagId === tag.id;
              const weak = (tag.assetCount ?? 0) === 0 && !active;
              return (
                <button
                  key={tag.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onTagChange(active ? null : tag)}
                  title={`筛选「${
                    categoryId === 'all'
                      ? `${categoryName.get(tag.categoryId) ?? '未分类'} / ${tag.name}`
                      : tag.name
                  }」`}
                  className={cn(TAG_PILL, active ? TAG_ACTIVE : TAG_IDLE, weak && 'opacity-60')}
                >
                  <span className="max-w-[150px] truncate">{tag.name}</span>
                  <CountBadge count={tag.assetCount ?? 0} active={active} />
                </button>
              );
            })}
            {allTagsZero && (
              <span className="text-xs text-ink-mute">当前范围还没有打过标签的素材</span>
            )}
            {hiddenZeroTagCount > 0 && (
              <button
                type="button"
                onClick={() => setShowZeroTags(true)}
                className="shrink-0 text-body text-ink-mute transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
              >
                显示 {hiddenZeroTagCount} 个 0 条标签
              </button>
            )}
            {canCollapseZeroTags && showZeroTags && (
              <button
                type="button"
                onClick={() => setShowZeroTags(false)}
                className="shrink-0 text-body text-ink-mute transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
              >
                收起 0 条标签
              </button>
            )}
            {visibleTags.length === 0 && (
              <span className="text-xs text-ink-mute">
                {categoryTags.length === 0 ? '还没有标签' : '没有匹配的标签'}
              </span>
            )}
          </>
        )}
      </div>
    </div>
  );
}