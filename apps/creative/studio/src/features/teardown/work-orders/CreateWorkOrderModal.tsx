import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, FormField, Modal, Skeleton, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useCreateWorkOrder,
  useEligibleVersions,
} from '@app/entities/teardown/api/teardown.queries';

export function CreateWorkOrderModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const eligibleQ = useEligibleVersions(open);
  const create = useCreateWorkOrder();
  const [selectedId, setSelectedId] = useState('');
  const [dueAt, setDueAt] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const items = eligibleQ.data ?? [];

  useEffect(() => {
    if (!open) return;
    setSelectedId('');
    setDueAt('');
    setNote('');
    setError('');
  }, [open]);

  const submit = async () => {
    if (!selectedId) {
      setError('请选择要下单的版本');
      return;
    }
    setError('');
    try {
      const created = await create.mutateAsync({
        versionId: selectedId,
        dueAt,
        note: note.trim(),
      });
      toast(`已创建制作单 ${created.code}`, 'success');
      onClose();
      navigate(`/teardown/work-orders/${encodeURIComponent(created.id)}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : '创建制作单失败');
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="新建制作单" width={560}>
      <div className="flex max-h-[70vh] flex-col gap-3 overflow-y-auto p-4.5">
        <div>
          <p className="mb-1.5 text-meta text-ink-soft">选择可下单版本</p>
          {eligibleQ.isLoading ? (
            <div className="flex flex-col gap-2">
              <Skeleton className="h-14 w-full" />
              <Skeleton className="h-14 w-full" />
            </div>
          ) : eligibleQ.isError ? (
            <p role="alert" className="text-meta text-danger">
              可下单版本加载失败
            </p>
          ) : items.length === 0 ? (
            <p className="rounded-md border border-dashed border-line px-3 py-4 text-center text-meta text-ink-mute">
              暂无可下单版本：需要脚本当前最新版本同时通过卡审 Q 与审稿 P，且还没建有效制作单。
            </p>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {items.map((item) => {
                const selected = item.versionId === selectedId;
                return (
                  <li key={item.versionId}>
                    <button
                      type="button"
                      aria-label={`选择 ${item.scriptTitle ?? ''} v${item.versionNo ?? 0}`}
                      onClick={() => {
                        setSelectedId(item.versionId);
                        setError('');
                      }}
                      className={`w-full rounded-md border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${
                        selected
                          ? 'border-primary-line bg-primary-soft/40'
                          : 'border-line-soft bg-panel-soft/30 hover:bg-panel-soft/60'
                      }`}
                    >
                      <span className="block text-xs font-medium text-ink">
                        {item.scriptTitle || '未命名脚本'} · v{item.versionNo ?? 0}
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 text-meta text-ink-mute">
                        {item.frameworkCode && (
                          <span className="font-mono text-ink-soft">{item.frameworkCode}</span>
                        )}
                        {item.qCode && <span>{item.qCode} 已过</span>}
                        {item.pCode && <span>{item.pCode} 已过</span>}
                        <span>{(item.segmentKeys ?? []).join(' / ')}</span>
                        {item.ownerName && <span>{item.ownerName}</span>}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <FormField label="整单交期" htmlFor="work-order-due-at">
          <TextInput
            id="work-order-due-at"
            type="date"
            value={dueAt}
            onChange={(e) => setDueAt(e.target.value)}
          />
        </FormField>
        <FormField label="备注" htmlFor="work-order-note">
          <TextInput
            id="work-order-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={500}
            placeholder="制作要求或补充说明（选填）"
          />
        </FormField>
        {error && (
          <p role="alert" className="text-meta text-danger">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-1.5">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={create.isPending}
            disabled={items.length === 0}
            onClick={() => void submit()}
          >
            创建制作单
          </Button>
        </div>
      </div>
    </Modal>
  );
}
