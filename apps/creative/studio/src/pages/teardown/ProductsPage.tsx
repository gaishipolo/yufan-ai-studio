import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { PackagePlus, Pencil, Trash2 } from 'lucide-react';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  FormField,
  Modal,
  Notice,
  PageHeader,
  Panel,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCollectProduct,
  useCreateProduct,
  useCreativeItems,
  useDeleteProduct,
  useProducts,
  useUpdateProduct,
} from '@app/entities/teardown/api/teardown.queries';
import type { Product } from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { CollectCreativesModal } from '@app/features/teardown/ui/CollectCreativesModal';

interface ProductWithCount extends Product {
  creativeCount: number;
}

export default function ProductsPage() {
  const navigate = useNavigate();
  const canManage = useCan('teardown:manage');
  const productsQ = useProducts();
  const create = useCreateProduct();
  const update = useUpdateProduct();
  const remove = useDeleteProduct();
  const collect = useCollectProduct();

  const [editing, setEditing] = useState<ProductWithCount | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [name, setName] = useState('');
  const [note, setNote] = useState('');
  const [formError, setFormError] = useState('');
  const [pendingDelete, setPendingDelete] = useState<ProductWithCount | null>(null);
  const [collectTarget, setCollectTarget] = useState<ProductWithCount | null>(null);

  const creativeQ = useCreativeItems();
  const products = productsQ.data ?? [];
  const unassignedCount = (creativeQ.data ?? []).filter((i) => !i.productId).length;

  const openCreate = () => {
    setEditing(null);
    setName('');
    setNote('');
    setFormError('');
    setFormOpen(true);
  };
  const openEdit = (p: ProductWithCount) => {
    setEditing(p);
    setName(p.name);
    setNote(p.note);
    setFormError('');
    setFormOpen(true);
  };

  const submitForm = () => {
    setFormError('');
    if (!name.trim()) {
      setFormError('请填写产品名称');
      return;
    }
    if (editing) {
      update.mutate(
        { id: editing.id, name: name.trim(), note: note.trim() },
        {
          onSuccess: () => {
            toast('产品已更新', 'success');
            setFormOpen(false);
          },
          onError: (e) => setFormError(e instanceof Error ? e.message : '保存失败'),
        },
      );
    } else {
      create.mutate(
        { name: name.trim(), note: note.trim() },
        {
          onSuccess: () => {
            toast('产品已添加', 'success');
            setFormOpen(false);
          },
          onError: (e) => setFormError(e instanceof Error ? e.message : '保存失败'),
        },
      );
    }
  };

  return (
    <TeardownShell>
      <PageHeader
        title="产品"
        meta={<span>独立查看产品标签及关联创意</span>}
        actions={
          canManage ? (
            <Button variant="primary" icon={<PackagePlus size={14} />} onClick={openCreate}>
              加产品
            </Button>
          ) : undefined
        }
      />

      <Panel className="overflow-hidden p-0">
        {productsQ.isLoading ? (
          <div className="flex flex-col gap-2.5 p-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : productsQ.isError ? (
          <ErrorState title="产品加载失败" error={productsQ.error} onRetry={() => void productsQ.refetch()} />
        ) : products.length === 0 ? (
          <EmptyState
            icon={<PackagePlus size={26} />}
            title="还没有产品"
            action={canManage ? <Button variant="primary" onClick={openCreate}>加产品</Button> : undefined}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] border-collapse text-left">
              <thead>
                <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                  <th className="px-4 py-2.5 font-medium">产品标签</th>
                  <th className="w-28 px-3 py-2.5 font-medium">关联创意</th>
                  <th className="w-[320px] px-3 py-2.5 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {products.map((p) => (
                  <tr key={p.id} className="border-b border-line-soft last:border-b-0 hover:bg-panel-soft/40">
                    <td className="px-4 py-3">
                      <p className="text-xs font-medium text-ink">{p.name}</p>
                      {p.note && <p className="mt-0.5 text-meta text-ink-mute">{p.note}</p>}
                    </td>
                    <td className="px-3 py-3 text-xs text-ink-soft">
                      <span className="font-mono tabular-nums">{p.creativeCount}</span> 条
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Button size="sm" onClick={() => navigate('/teardown/library?productId=' + encodeURIComponent(p.id))}>
                          查看创意
                        </Button>
                        {canManage && (
                          <>
                            <Button size="sm" onClick={() => setCollectTarget(p)}>
                              收录创意
                            </Button>
                            <Button size="sm" variant="ghost" icon={<Pencil size={12} />} onClick={() => openEdit(p)}>
                              改
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              icon={<Trash2 size={12} />}
                              onClick={() => {
                                if (p.creativeCount > 0) {
                                  toast('该产品下还有 ' + p.creativeCount + ' 条关联创意，请先在创意库调整归类', 'warning');
                                  return;
                                }
                                setPendingDelete(p);
                              }}
                            >
                              删除
                            </Button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                <tr className="bg-panel-soft/30">
                  <td className="px-4 py-3 text-xs text-ink-mute">未标产品</td>
                  <td className="px-3 py-3 text-xs text-ink-soft">
                    <span className="font-mono tabular-nums">{unassignedCount}</span>
                  </td>
                  <td className="px-3 py-3">
                    <Button size="sm" onClick={() => navigate('/teardown/library?productId=' + encodeURIComponent('__none__'))}>
                      查看创意
                    </Button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? '编辑产品' : '加产品'}
        width={460}
      >
        <div className="flex flex-col gap-3 p-4.5">
          <FormField label="产品标签" htmlFor="product-name" required>
            <TextInput
              id="product-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：户外照明·天火"
              maxLength={30}
            />
          </FormField>
          <FormField label="备注" htmlFor="product-note">
            <TextInput id="product-note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="选填" maxLength={80} />
          </FormField>
          {formError && <Notice tone="error">{formError}</Notice>}
          <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
            <Button size="sm" variant="ghost" onClick={() => setFormOpen(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" loading={create.isPending || update.isPending} onClick={submitForm}>
              保存
            </Button>
          </div>
        </div>
      </Modal>

      <CollectCreativesModal
        open={Boolean(collectTarget)}
        onClose={() => setCollectTarget(null)}
        title={'收录创意 · ' + (collectTarget?.name ?? '')}
        targetLabel={collectTarget?.name ?? ''}
        mode="product"
        busy={collect.isPending}
        onConfirm={(ids) => {
          if (!collectTarget) return;
          collect.mutate(
            { id: collectTarget.id, creativeIds: ids },
            {
              onSuccess: (res) => {
                toast('已收录 ' + res.updated + ' 条创意', 'success');
                setCollectTarget(null);
              },
              onError: (e) => toast(e instanceof Error ? e.message : '收录失败', 'error'),
            },
          );
        }}
      />

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="删除这个产品？"
        description="删除后不会影响创意视频，但该产品标签将不再可选。"
        details={pendingDelete ? [{ label: '产品标签', value: pendingDelete.name }] : undefined}
        confirmLabel="删除"
        confirmTone="danger"
        busy={remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          remove.mutate(pendingDelete.id, {
            onSuccess: () => {
              toast('产品已删除', 'success');
              setPendingDelete(null);
            },
            onError: (e) => {
              toast(e instanceof Error ? e.message : '删除失败', 'error');
              setPendingDelete(null);
            },
          });
        }}
      />
    </TeardownShell>
  );
}
