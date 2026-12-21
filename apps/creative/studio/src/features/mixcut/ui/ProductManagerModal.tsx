import { useMemo, useState } from 'react';
import type { MixcutProductOut } from '@/shared/api/schema';
import { useProductMutations } from '@app/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, ConfirmDialog, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { InlineNameInput } from './InlineNameInput';
import { ManagerListSkeleton } from './ManagerListSkeleton';

interface ProductManagerModalProps {
  open: boolean;
  products: MixcutProductOut[];
  /** 调用方正在读取产品列表。列表为空时只铺骨架，不说「还没有产品」。 */
  loading?: boolean;
  /** 读取产品列表的失败原因（接口原文）。有它就只说失败，不说没有内容。 */
  error?: string | null;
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
 *
 * 「没有行可显示」有四种原因，必须分开说：读取中、读取失败、确实为空、
 * 以及已有数据（刷新中也要留着旧列表）。前三种混成一个空态，就是让慢请求
 * 或报错替数据撒谎——用户会以为产品被清空了。
 */
export function ProductManagerModal({
  open,
  products,
  loading = false,
  error = null,
  onClose,
}: ProductManagerModalProps) {
  const mutations = useProductMutations();
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<MixcutProductOut | null>(null);
  const [sortMode, setSortMode] = useState<'created' | 'name'>('created');
  const sortedProducts = useMemo(() => {
    const list = [...products];
    if (sortMode === 'name') {
      return list.sort((left, right) => left.name.localeCompare(right.name, 'zh-CN'));
    }
    return list.sort((left, right) => {
      const leftAt = left.createdAt ? Date.parse(left.createdAt) : Number.NaN;
      const rightAt = right.createdAt ? Date.parse(right.createdAt) : Number.NaN;
      if (Number.isFinite(leftAt) && Number.isFinite(rightAt) && leftAt !== rightAt) {
        return leftAt - rightAt;
      }
      return (
        (left.sortOrder ?? 0) - (right.sortOrder ?? 0) || left.id.localeCompare(right.id)
      );
    });
  }, [products, sortMode]);
  const busy =
    mutations.create.isPending || mutations.update.isPending || mutations.remove.isPending;

  const fail = (error: unknown) => toast(toMessage(error));

  return (
    <Modal open={open} onClose={onClose} title="管理产品" width={640}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          产品用来给混剪素材分组，一张工单只混一个产品。被目录或素材使用的产品只能归档，不能删除。
        </p>

        <div className="flex items-center justify-between gap-3">
          <span className="text-meta text-ink-mute">排序方式</span>
          <div className="w-40">
            <Select
              aria-label="产品排序"
              value={sortMode}
              onChange={(event) => setSortMode(event.target.value as 'created' | 'name')}
              options={[
                { value: 'created', label: '创建顺序' },
                { value: 'name', label: '名称' },
              ]}
            />
          </div>
        </div>

        <div className="flex gap-1.5">
          <TextInput
            value={draft}
            maxLength={80}
            aria-label="新产品名称"
            placeholder="新产品名称"
            onChange={(event) => setDraft(event.target.value)}
            className="h-8 min-w-0 flex-1 px-2 text-xs"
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

        {error && (
          <Notice tone="error" title="产品列表读取失败">
            {error}
          </Notice>
        )}

        {products.length === 0 && loading && !error && (
          <ManagerListSkeleton label="正在读取产品" />
        )}

        {products.length === 0 && !loading && !error && (
          <p className="flex min-h-[88px] items-center justify-center text-center text-xs text-ink-mute">
            还没有产品
          </p>
        )}

        {products.length > 0 && (
          <ul className="flex min-h-[88px] flex-col divide-y divide-line">
            {sortedProducts.map((product) => (
              <li key={product.id} className="flex flex-wrap items-center gap-2 py-1.5">
                {editing?.id === product.id ? (
                  <>
                    <InlineNameInput
                      label={`${product.name} 名称`}
                      value={editing.name}
                      onChange={(name) => setEditing({ ...editing, name })}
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
                      {product.assetCount ?? 0} 条素材 · {product.folderCount ?? 0} 个目录
                    </span>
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
        description="只有没有任何目录、素材和工单的产品才能删除；被使用过的产品请改为归档，历史工单仍能显示原产品名。"
        details={[
          { label: '产品', value: pendingDelete?.name ?? '' },
          { label: '素材数', value: `${pendingDelete?.assetCount ?? 0} 条` },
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