import { useEffect, useMemo, useState } from 'react';
import { GripVertical } from 'lucide-react';
import type { MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import {
  useCategoryMutations,
  useTagMutations,
} from '@app/entities/mixcut/api/mixcut.queries';
import { ApiError } from '@/shared/api/types';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { Button, ConfirmDialog, Modal, Notice, TextInput } from '@/shared/ui';
import { InlineNameInput } from './InlineNameInput';
import { ManagerListSkeleton } from './ManagerListSkeleton';

interface TaxonomyManagerModalProps {
  open: boolean;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  /** 调用方正在读取类别与标签。列表为空时只铺骨架，不催着「先创建类别」。 */
  loading?: boolean;
  /** 读取类别与标签的失败原因（接口原文）。有它就只说失败，不说没有内容。 */
  error?: string | null;
  onClose: () => void;
}

function toMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请重试';
}

function deleteMessage(error: unknown, kind: 'category' | 'tag'): string {
  if (error instanceof ApiError) {
    const details = error.details as
      | { assetCount?: number; frameworkCount?: number; tagCount?: number }
      | null
      | undefined;
    if (details) {
      const parts: string[] = [];
      if (details.assetCount) parts.push(`${details.assetCount} 条素材`);
      if (details.frameworkCount) parts.push(`${details.frameworkCount} 个框架`);
      if (kind === 'category' && details.tagCount) parts.push(`${details.tagCount} 个标签`);
      if (parts.length > 0) {
        return `仍有 ${parts.join('、')}，不能删除；请先清空后再删`;
      }
    }
  }
  return toMessage(error);
}

function TaxonomySection<
  T extends {
    id: string;
    name: string;
    assetCount: number;
    frameworkCount?: number;
    sortOrder: number;
  },
>({
  title,
  createAriaLabel,
  placeholder,
  emptyText,
  loadingLabel,
  loading = false,
  error = null,
  items,
  meta,
  showSort = true,
  selectedId,
  onSelect,
  reorder,
  onCreate,
  onRename,
  onSort,
  onDelete,
  busy,
}: {
  title: string;
  createAriaLabel: string;
  placeholder: string;
  emptyText?: string;
  /** 读取占位的无障碍标签（如「正在读取类别」）。 */
  loadingLabel: string;
  loading?: boolean;
  /** 失败原因只在弹窗顶部提示一次；这里据此压掉空态文案。 */
  error?: string | null;
  items: T[];
  meta?: (item: T) => string;
  showSort?: boolean;
  selectedId?: string | null;
  onSelect?: (id: string) => void;
  reorder?: {
    draggingId: string | null;
    onStart: (id: string) => void;
    onEnd: () => void;
    onDrop: (id: string) => void;
  };
  onCreate: (name: string) => void;
  onRename: (id: string, name: string) => void;
  onSort: (id: string, sortOrder: number) => void;
  onDelete: (id: string) => void;
  busy: boolean;
}) {
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);

  return (
    <section className="flex min-w-0 flex-1 flex-col gap-2">
      <h3 className="text-xs font-semibold text-ink">{title}</h3>
      <div className="flex gap-1.5">
        <TextInput
          value={draft}
          maxLength={40}
          aria-label={createAriaLabel}
          placeholder={placeholder}
          onChange={(event) => setDraft(event.target.value)}
          className="h-8 min-w-0 flex-1 px-2 text-xs"
        />
        <Button
          size="sm"
          disabled={!draft.trim() || busy}
          onClick={() => {
            onCreate(draft.trim());
            setDraft('');
          }}
        >
          添加
        </Button>
      </div>
      {items.length === 0 && loading && !error ? (
        <ManagerListSkeleton label={loadingLabel} />
      ) : items.length === 0 && error ? (
        /* 失败原因已经由顶部 Notice 说过一遍：这里留空，不再补一句「还没有…」。 */
        null
      ) : items.length === 0 && emptyText ? (
        <p className="flex min-h-[88px] items-center justify-center text-meta text-ink-mute">
          {emptyText}
        </p>
      ) : (
        <ul className="flex min-h-[88px] flex-col divide-y divide-line">
          {items.map((item) => {
            const selected = selectedId === item.id;
            const metaText =
              meta?.(item) ??
              `${item.assetCount} 素材 · ${item.frameworkCount ?? 0} 框架`;
            return (
              <li
                key={item.id}
                className={cn(
                  'flex flex-col gap-1 py-1.5',
                  selected && 'rounded-md bg-panel-soft px-1',
                )}
                onDragOver={reorder ? (event) => event.preventDefault() : undefined}
                onDrop={
                  reorder
                    ? (event) => {
                        event.preventDefault();
                        reorder.onDrop(item.id);
                      }
                    : undefined
                }
              >
                <div className="flex items-center gap-2">
                  {reorder && (
                    <span
                      draggable
                      aria-label={`拖动 ${item.name} 排序`}
                      title="拖动调整顺序"
                      className="cursor-grab text-ink-mute active:cursor-grabbing"
                      onDragStart={(event) => {
                        event.dataTransfer.effectAllowed = 'move';
                        reorder.onStart(item.id);
                      }}
                      onDragEnd={reorder.onEnd}
                    >
                      <GripVertical size={14} />
                    </span>
                  )}
                  {editing?.id === item.id ? (
                    <>
                      <InlineNameInput
                        label={`${item.name} 名称`}
                        value={editing.name}
                        maxLength={40}
                        onChange={(name) => setEditing({ ...editing, name })}
                      />
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={!editing.name.trim() || busy}
                        onClick={() => {
                          onRename(item.id, editing.name.trim());
                          setEditing(null);
                        }}
                      >
                        保存
                      </Button>
                      <Button size="sm" onClick={() => setEditing(null)}>
                        取消
                      </Button>
                    </>
                  ) : (
                    <>
                      {onSelect ? (
                        <button
                          type="button"
                          aria-pressed={selected}
                          onClick={() => onSelect(item.id)}
                          className="min-w-0 flex-1 rounded-sm text-left focus-ring"
                        >
                          <span className="block truncate text-xs text-ink">{item.name}</span>
                          <span className="block text-meta tabular-nums text-ink-mute">
                            {metaText}
                          </span>
                        </button>
                      ) : (
                        <div className="min-w-0 flex-1">
                          <span className="block truncate text-xs text-ink">{item.name}</span>
                          <span className="block text-meta tabular-nums text-ink-mute">
                            {metaText}
                          </span>
                        </div>
                      )}
                      {showSort && (
                        <span className="flex shrink-0 items-center gap-1 text-meta text-ink-mute">
                          排序
                          <TextInput
                            type="number"
                            aria-label={`${item.name} 排序`}
                            title={`${item.name} 排序：数字越小越靠前`}
                            value={item.sortOrder}
                            onChange={(event) =>
                              onSort(item.id, Number(event.target.value) || 0)
                            }
                            className="h-7 w-14 px-1 text-center text-meta"
                          />
                        </span>
                      )}
                      <Button
                        size="sm"
                        onClick={() => setEditing({ id: item.id, name: item.name })}
                      >
                        改名
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={busy}
                        onClick={() => onDelete(item.id)}
                      >
                        删除
                      </Button>
                    </>
                  )}
                </div>
                {editing?.id === item.id && (
                  <span className="text-meta tabular-nums text-ink-mute">{metaText}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function TaxonomyManagerModal({
  open,
  categories,
  tags,
  loading = false,
  error = null,
  onClose,
}: TaxonomyManagerModalProps) {
  const categoryMutations = useCategoryMutations();
  const tagMutations = useTagMutations();
  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'category' | 'tag';
    id: string;
    name: string;
  } | null>(null);
  const [selectedCategoryId, setSelectedCategoryId] = useState<string | null>(null);
  const [orderedCategories, setOrderedCategories] = useState(categories);
  const [draggingCategoryId, setDraggingCategoryId] = useState<string | null>(null);
  const [tagOrderIds, setTagOrderIds] = useState<string[] | null>(null);
  const [draggingTagId, setDraggingTagId] = useState<string | null>(null);

  useEffect(() => setOrderedCategories(categories), [categories]);
  useEffect(() => {
    if (selectedCategoryId && !categories.some((category) => category.id === selectedCategoryId)) {
      setSelectedCategoryId(null);
    }
  }, [categories, selectedCategoryId]);
  useEffect(() => {
    setTagOrderIds(null);
    setDraggingTagId(null);
  }, [selectedCategoryId, tags]);
  const busy =
    categoryMutations.create.isPending ||
    categoryMutations.update.isPending ||
    categoryMutations.remove.isPending ||
    tagMutations.create.isPending ||
    tagMutations.update.isPending ||
    tagMutations.remove.isPending;

  const fail = (error: unknown) => toast(toMessage(error));
  const selectedCategory =
    orderedCategories.find((category) => category.id === selectedCategoryId) ?? null;
  const selectedTags = useMemo(
    () => tags.filter((tag) => tag.categoryId === selectedCategoryId),
    [tags, selectedCategoryId],
  );
  const orderedTags = useMemo(() => {
    if (!tagOrderIds) return selectedTags;
    const byId = new Map(selectedTags.map((tag) => [tag.id, tag]));
    return tagOrderIds
      .map((id) => byId.get(id))
      .filter((tag): tag is MixcutTagOut => tag !== undefined);
  }, [selectedTags, tagOrderIds]);

  const dropCategory = (targetId: string) => {
    const from = orderedCategories.findIndex((category) => category.id === draggingCategoryId);
    const to = orderedCategories.findIndex((category) => category.id === targetId);
    setDraggingCategoryId(null);
    if (from < 0 || to < 0 || from === to) return;
    const next = [...orderedCategories];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setOrderedCategories(next);
    next.forEach((category, index) => {
      const sortOrder = index + 1;
      if (category.sortOrder !== sortOrder) {
        categoryMutations.update.mutate(
          { id: category.id, body: { sortOrder } },
          { onError: fail },
        );
      }
    });
  };

  const dropTag = (targetId: string) => {
    const from = orderedTags.findIndex((tag) => tag.id === draggingTagId);
    const to = orderedTags.findIndex((tag) => tag.id === targetId);
    setDraggingTagId(null);
    if (from < 0 || to < 0 || from === to) return;
    const next = [...orderedTags];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setTagOrderIds(next.map((tag) => tag.id));
    next.forEach((tag, index) => {
      const sortOrder = index + 1;
      if (tag.sortOrder !== sortOrder) {
        tagMutations.update.mutate(
          { id: tag.id, body: { sortOrder } },
          { onError: fail },
        );
      }
    });
  };

  const tagCountByCategory = new Map<string, number>();
  for (const tag of tags) {
    tagCountByCategory.set(tag.categoryId, (tagCountByCategory.get(tag.categoryId) ?? 0) + 1);
  }
  const pendingCategory =
    pendingDelete?.kind === 'category'
      ? categories.find((category) => category.id === pendingDelete.id)
      : undefined;
  const pendingTag =
    pendingDelete?.kind === 'tag'
      ? tags.find((tag) => tag.id === pendingDelete.id)
      : undefined;
  const pendingDetails = pendingDelete
    ? pendingCategory
      ? [
          { label: '名称', value: pendingCategory.name },
          { label: '素材', value: `${pendingCategory.assetCount} 条` },
          { label: '框架', value: `${pendingCategory.frameworkCount ?? 0} 个` },
          { label: '标签', value: `${tagCountByCategory.get(pendingCategory.id) ?? 0} 个` },
        ]
      : [
          { label: '名称', value: pendingTag?.name ?? pendingDelete.name },
          { label: '素材', value: `${pendingTag?.assetCount ?? 0} 条` },
          { label: '框架', value: `${pendingTag?.frameworkCount ?? 0} 个` },
        ]
    : [];

  return (
    <Modal open={open} onClose={onClose} title="管理类别与标签" width={760}>
      <div className="grid grid-cols-[minmax(0,320px)_minmax(0,1fr)] gap-4 p-4.5">
        {error && (
          <Notice tone="error" title="类别与标签读取失败" className="col-span-2">
            {error}
          </Notice>
        )}

        <TaxonomySection
          title="类别"
          createAriaLabel="新增类别名称"
          placeholder="新增类别"
          emptyText="还没有类别"
          loadingLabel="正在读取类别"
          loading={loading}
          error={error}
          items={orderedCategories}
          showSort={false}
          selectedId={selectedCategoryId}
          onSelect={setSelectedCategoryId}
          reorder={{
            draggingId: draggingCategoryId,
            onStart: setDraggingCategoryId,
            onEnd: () => setDraggingCategoryId(null),
            onDrop: dropCategory,
          }}
          meta={(category) =>
            `${category.assetCount} 素材 · ${category.frameworkCount ?? 0} 框架 · ${
              tagCountByCategory.get(category.id) ?? 0
            } 标签`
          }
          busy={busy}
          onCreate={(name) =>
            categoryMutations.create.mutate(
              { name, sortOrder: 0 },
              { onError: fail, onSuccess: () => toast('类别已新增') },
            )
          }
          onRename={(id, name) =>
            categoryMutations.update.mutate(
              { id, body: { name } },
              { onError: fail, onSuccess: () => toast('类别已改名') },
            )
          }
          onSort={(id, sortOrder) =>
            categoryMutations.update.mutate({ id, body: { sortOrder } }, { onError: fail })
          }
          onDelete={(id) => {
            const item = categories.find((category) => category.id === id);
            setPendingDelete({ kind: 'category', id, name: item?.name ?? '' });
          }}
        />

        <section className="flex min-w-0 flex-col gap-2">
          <h3 className="text-xs font-semibold text-ink">标签</h3>
          <p className="text-meta text-ink-mute">每个类别有自己的标签；同名标签可以出现在不同类别下。</p>
          {orderedCategories.length === 0 ? (
            loading && !error ? (
              /* 右侧在类别未到之前也铺骨架：那时说「先创建类别」是替数据做决定。 */
              <ManagerListSkeleton label="正在读取类别" />
            ) : error ? null : (
              <p className="text-meta text-ink-mute">先创建类别，再给类别添加标签。</p>
            )
          ) : !selectedCategory ? (
            <div className="flex h-96 items-center justify-center rounded-panel border border-dashed border-line-soft bg-panel-soft/40 px-4 text-center text-meta text-ink-mute">
              点击左侧类别，查看和配置该类别的标签
            </div>
          ) : (
            <div className="h-96 overflow-y-auto pr-1">
              <div className="rounded-panel border border-line p-2">
                <TaxonomySection
                  title={selectedCategory.name}
                  createAriaLabel={`在 ${selectedCategory.name} 下新增标签`}
                  placeholder="新增标签"
                  emptyText="这个类别还没有标签"
                  loadingLabel={`正在读取 ${selectedCategory.name} 的标签`}
                  loading={loading}
                  error={error}
                  items={orderedTags}
                  showSort={false}
                  reorder={{
                    draggingId: draggingTagId,
                    onStart: setDraggingTagId,
                    onEnd: () => setDraggingTagId(null),
                    onDrop: dropTag,
                  }}
                  busy={busy}
                  onCreate={(name) =>
                    tagMutations.create.mutate(
                      { name, categoryId: selectedCategory.id, sortOrder: 0 },
                      { onError: fail, onSuccess: () => toast('标签已新增') },
                    )
                  }
                  onRename={(id, name) =>
                    tagMutations.update.mutate(
                      { id, body: { name } },
                      { onError: fail, onSuccess: () => toast('标签已改名') },
                    )
                  }
                  onSort={(id, sortOrder) =>
                    tagMutations.update.mutate(
                      { id, body: { sortOrder } },
                      { onError: fail },
                    )
                  }
                  onDelete={(id) => {
                    const item = tags.find((tag) => tag.id === id);
                    setPendingDelete({ kind: 'tag', id, name: item?.name ?? '' });
                  }}
                />
              </div>
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={!!pendingDelete}
        title={`删除这个${pendingDelete?.kind === 'tag' ? '标签' : '类别'}？`}
        description={
          pendingDelete?.kind === 'tag'
            ? '仍被素材或框架使用时会被拒绝，不会级联删除内容。'
            : '仍被素材、标签或框架使用时会被拒绝；请先清空这些关联。'
        }
        details={pendingDetails}
        confirmTone="danger"
        confirmLabel="删除"
        busy={categoryMutations.remove.isPending || tagMutations.remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          const kind = pendingDelete.kind;
          const mutation =
            kind === 'tag' ? tagMutations.remove : categoryMutations.remove;
          mutation.mutate(pendingDelete.id, {
            onError: (error) => toast(deleteMessage(error, kind)),
            onSuccess: () => toast(kind === 'tag' ? '标签已删除' : '类别已删除'),
            onSettled: () => setPendingDelete(null),
          });
        }}
      />
    </Modal>
  );
}