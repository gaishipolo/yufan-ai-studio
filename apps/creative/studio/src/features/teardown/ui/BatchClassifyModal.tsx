import { useEffect, useState } from 'react';
import { Button, FormField, Modal, Notice, Select } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useBatchClassifyCreative } from '@app/entities/teardown/api/teardown.queries';
import type {
  Competitor,
  CreativeItemView,
  OwnershipKind,
  Product,
} from '@app/entities/teardown/model/types';

export interface BatchClassifyModalProps {
  open: boolean;
  onClose: () => void;
  items: CreativeItemView[];
  products: Product[];
  competitors: Competitor[];
  onDone?: () => void;
}

/** 批量归类弹窗：1–200 条带 revision 乐观锁，任一冲突整批不保存。 */
export function BatchClassifyModal({
  open,
  onClose,
  items,
  products,
  competitors,
  onDone,
}: BatchClassifyModalProps) {
  const mutate = useBatchClassifyCreative();
  const [productId, setProductId] = useState('');
  const [ownershipKind, setOwnershipKind] = useState<OwnershipKind>('');
  const [competitorId, setCompetitorId] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setError('');
    const base = items[0];
    setProductId(base?.productId ?? '');
    setOwnershipKind(base?.ownershipKind ?? '');
    setCompetitorId(base?.competitorId ?? '');
  }, [open, items]);

  const competitorOptions = [
    { value: '', label: '请选择竞品' },
    ...competitors
      .filter((c) => c.status !== 'archived' || c.id === competitorId)
      .map((c) => ({
        value: c.id,
        label: c.status === 'archived' ? c.name + '（已归档）' : c.name,
      })),
  ];

  const submit = () => {
    if (items.length === 0) return;
    if (ownershipKind === 'competitor' && !competitorId) {
      setError('请选择归属竞品');
      return;
    }
    setError('');
    mutate.mutate(
      {
        items: items.map((item) => ({ itemId: item.id, revision: item.revision ?? 1 })),
        productId: productId || null,
        ownershipKind,
        competitorId: ownershipKind === 'competitor' ? competitorId || null : null,
      },
      {
        onSuccess: (res) => {
          toast('已归类 ' + res.updated + ' 条素材', 'success');
          onDone?.();
          onClose();
        },
        onError: (err) => {
          const message = err instanceof Error && err.message ? err.message : '批量归类失败，请刷新后重试';
          setError(message);
        },
      },
    );
  };

  return (
    <Modal open={open} onClose={onClose} title={'批量归类（' + items.length + ' 条）'} width={500}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta leading-relaxed text-ink-soft">
          把所选素材的产品与归属统一改为下面设置；不改动原片和已有拆解报告，重新拆解会沿用新归类。
        </p>
        <FormField label="产品" htmlFor="batch-classify-product">
          <Select
            id="batch-classify-product"
            aria-label="批量归类-产品"
            value={productId}
            options={[
              { value: '', label: '未标产品' },
              ...products.map((p) => ({ value: p.id, label: p.name })),
            ]}
            onChange={(e) => setProductId(e.target.value)}
          />
        </FormField>
        <FormField label="内容归属" htmlFor="batch-classify-ownership">
          <Select
            id="batch-classify-ownership"
            aria-label="批量归类-内容归属"
            value={ownershipKind}
            options={[
              { value: '', label: '未归属' },
              { value: 'self', label: '我方' },
              { value: 'competitor', label: '竞品' },
            ]}
            onChange={(e) => setOwnershipKind(e.target.value as OwnershipKind)}
          />
        </FormField>
        {ownershipKind === 'competitor' && (
          <FormField label="竞品" htmlFor="batch-classify-competitor" required>
            <Select
              id="batch-classify-competitor"
              aria-label="批量归类-竞品"
              value={competitorId}
              options={competitorOptions}
              onChange={(e) => setCompetitorId(e.target.value)}
            />
          </FormField>
        )}
        {error && <Notice tone="warning">{error}</Notice>}
        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button size="sm" variant="primary" loading={mutate.isPending} onClick={submit}>
            应用到 {items.length} 条
          </Button>
        </div>
      </div>
    </Modal>
  );
}
