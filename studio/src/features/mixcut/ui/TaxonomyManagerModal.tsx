import { useState } from 'react';
import type { MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import {
  useCategoryMutations,
  useTagMutations,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, ConfirmDialog, Modal, TextInput } from '@/shared/ui';
import { InlineNameInput } from './InlineNameInput';

interface TaxonomyManagerModalProps {
  open: boolean;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
}

function toMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请重试';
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
  items,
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
  items: T[];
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
      {items.length === 0 && emptyText ? (
        <p className="text-meta text-ink-mute">{emptyText}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line">
          {items.map((item) => (
            <li key={item.id} className="flex items-center gap-2 py-1.5">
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
                  <span className="min-w-0 flex-1 truncate text-xs text-ink">{item.name}</span>
                  <span className="text-meta tabular-nums text-ink-mute">
                    {item.assetCount} 素材 · {item.frameworkCount ?? 0} 框架
                  </span>
                  <TextInput
                    type="number"
                    aria-label={`${item.name} 排序`}
                    value={item.sortOrder}
                    onChange={(event) => onSort(item.id, Number(event.target.value) || 0)}
                    className="h-7 w-14 px-1 text-center text-meta"
                  />
                  <Button size="sm" onClick={() => setEditing({ id: item.id, name: item.name })}>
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
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function TaxonomyManagerModal({
  open,
  categories,
  tags,
  onClose,
}: TaxonomyManagerModalProps) {
  const categoryMutations = useCategoryMutations();
  const tagMutations = useTagMutations();
  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'category' | 'tag';
    id: string;
    name: string;
  } | null>(null);
  const busy =
    categoryMutations.create.isPending ||
    categoryMutations.update.isPending ||
    categoryMutations.remove.isPending ||
    tagMutations.create.isPending ||
    tagMutations.update.isPending ||
    tagMutations.remove.isPending;

  const fail = (error: unknown) => toast(toMessage(error));

  return (
    <Modal open={open} onClose={onClose} title="管理类别与标签" width={760}>
      <div className="grid grid-cols-[minmax(0,320px)_minmax(0,1fr)] gap-4 p-4.5">
        <TaxonomySection
          title="类别"
          createAriaLabel="新增类别名称"
          placeholder="新增类别"
          emptyText="还没有类别"
          items={categories}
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
          {categories.length === 0 ? (
            <p className="text-meta text-ink-mute">先创建类别，再给类别添加标签。</p>
          ) : (
            <div className="flex max-h-96 flex-col gap-3 overflow-y-auto pr-1">
              {categories.map((category) => (
                <div key={category.id} className="rounded-panel border border-line p-2">
                  <TaxonomySection
                    title={category.name}
                    createAriaLabel={`在 ${category.name} 下新增标签`}
                    placeholder="新增标签"
                    emptyText="这个类别还没有标签"
                    items={tags.filter((tag) => tag.categoryId === category.id)}
                    busy={busy}
                    onCreate={(name) =>
                      tagMutations.create.mutate(
                        { name, categoryId: category.id, sortOrder: 0 },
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
              ))}
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={!!pendingDelete}
        title={`删除这个${pendingDelete?.kind === 'tag' ? '标签' : '类别'}？`}
        description="仍被素材、标签或框架使用时会被拒绝，不会级联删除内容。"
        details={[{ label: '名称', value: pendingDelete?.name ?? '' }]}
        confirmTone="danger"
        confirmLabel="删除"
        busy={categoryMutations.remove.isPending || tagMutations.remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          const mutation =
            pendingDelete.kind === 'tag' ? tagMutations.remove : categoryMutations.remove;
          mutation.mutate(pendingDelete.id, {
            onError: fail,
            onSuccess: () =>
              toast(pendingDelete.kind === 'tag' ? '标签已删除' : '类别已删除'),
            onSettled: () => setPendingDelete(null),
          });
        }}
      />
    </Modal>
  );
}