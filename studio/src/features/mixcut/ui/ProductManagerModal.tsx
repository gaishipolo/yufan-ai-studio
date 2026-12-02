import { useState } from 'react';
import type { MixcutProductOut } from '@/shared/api/schema';
import { useProductMutations } from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, ConfirmDialog, Modal } from '@/shared/ui';

interface ProductManagerModalProps {
  open: boolean;
  products: MixcutProductOut[];
  onClose: () => void;
}

function toMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请重试';
}

/**
 * 产品管理：新建、改名、排序、归档、删除。
 *
 * 删除守卫在后端：有目录或素材引用时返回 409，前端只把原因原样提示，
 * 不在这里复制一份「能不能删」的判断（否则两个写点迟早不一致）。
 */
export function ProductManagerModal({ open, products, onClose }: ProductManagerModalProps) {
  const mutations = useProductMutations();
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<MixcutProductOut | null>(null);
  const busy =
    mutations.create.isPending || mutations.update.isPending || mutations.remove.isPending;

  const fail = (error: unknown) => toast(toMessage(error));

  return (
    <Modal open={open} onClose={onClose} title="管理产品" width={640}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          产品用来给混剪素材分组，一张工单只混一个产品。被目录或素材使用的产品只能归档，不能删除。
        </p>

        <div className="flex gap-1.5">
          <input
            value={draft}
            maxLength={80}
            aria-label="新产品名称"
            placeholder="新产品名称"
            onChange={(event) => setDraft(event.target.value)}
            className="h-8 min-w-0 flex-1 rounded-md border border-line bg-panel px-2 text-xs outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
          />
          <Button
            size="sm"
            disabled={!draft.trim() || busy}
            onClick={() => {
              const name = draft.trim();
              mutations.create.mutate(
                { name, sortOrder: products.length + 1 },
                {
                  onError: fail,
                  onSuccess: () => {
                    setDraft('');
                    toast('产品已新增');
                  },
                },
              );
            }}
          >
            新建产品
          </Button>
        </div>

        {products.length === 0 ? (
          <p className="py-6 text-center text-xs text-ink-mute">还没有产品</p>
        ) : (
          <ul className="flex flex-col divide-y divide-line">
            {products.map((product) => (
              <li key={product.id} className="flex flex-wrap items-center gap-2 py-1.5">
                {editing?.id === product.id ? (
                  <>
                    <input
                      value={editing.name}
                      maxLength={80}
                      aria-label={`${product.name} 名称`}
                      onChange={(event) =>
                        setEditing({ ...editing, name: event.target.value })
                      }
                      className="h-7 min-w-0 flex-1 rounded-md border border-line bg-panel px-2 text-xs outline-none"
                    />
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={!editing.name.trim() || busy}
                      onClick={() => {
                        const name = editing.name.trim();
                        mutations.update.mutate(
                          { id: product.id, body: { name } },
                          {
                            onError: fail,
                            onSuccess: () => {
                              setEditing(null);
                              toast('产品已改名');
                            },
                          },
                        );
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
                    <span className="min-w-0 flex-1 truncate text-xs text-ink">
                      {product.name}
                      {product.archived && <Chip>已归档</Chip>}
                    </span>
                    <span className="text-meta tabular-nums text-ink-mute">
                      {product.assetCount ?? 0} 引用 · {product.folderCount ?? 0} 目录
                    </span>
                    <input
                      type="number"
                      aria-label={`${product.name} 排序`}
                      value={product.sortOrder ?? 0}
                      onChange={(event) =>
                        mutations.update.mutate(
                          {
                            id: product.id,
                            body: { sortOrder: Number(event.target.value) || 0 },
                          },
                          { onError: fail },
                        )
                      }
                      className="h-7 w-14 rounded-md border border-line bg-panel px-1 text-center text-meta"
                    />
                    <Button
                      size="sm"
                      onClick={() => setEditing({ id: product.id, name: product.name })}
                    >
                      改名
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() =>
                        mutations.update.mutate(
                          { id: product.id, body: { archived: !product.archived } },
                          {
                            onError: fail,
                            onSuccess: () =>
                              toast(product.archived ? '产品已恢复' : '产品已归档'),
                          },
                        )
                      }
                    >
                      {product.archived ? '取消归档' : '归档'}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => setPendingDelete(product)}
                    >
                      删除
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={!!pendingDelete}
        title="删除这个产品？"
        description="只有没有任何目录、素材引用和工单的产品才能删除；被使用过的产品请改为归档，历史工单仍能显示原产品名。"
        details={[
          { label: '产品', value: pendingDelete?.name ?? '' },
          { label: '引用数', value: `${pendingDelete?.assetCount ?? 0} 条` },
          { label: '目录数', value: `${pendingDelete?.folderCount ?? 0} 个` },
        ]}
        confirmTone="danger"
        confirmLabel="删除"
        busy={mutations.remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          mutations.remove.mutate(pendingDelete.id, {
            onError: fail,
            onSuccess: () => toast('产品已删除'),
            onSettled: () => setPendingDelete(null),
          });
        }}
      />
    </Modal>
  );
}