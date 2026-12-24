import { useState } from 'react';
import { Button, FormField, Modal, Notice, Select } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useBatchCreateReports,
  useTemplates,
} from '@app/entities/teardown/api/teardown.queries';
import type { BatchReportResult } from '@app/entities/teardown/model/types';

export function BatchAnalyzeModal({
  open,
  onClose,
  itemIds,
  onStarted,
}: {
  open: boolean;
  onClose: () => void;
  itemIds: string[];
  onStarted?: () => void;
}) {
  const batch = useBatchCreateReports();
  const templatesQ = useTemplates();
  const [templateId, setTemplateId] = useState('');
  const [error, setError] = useState('');
  const [result, setResult] = useState<BatchReportResult | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const templates = templatesQ.data ?? [];
  const options = [
    { value: '', label: '按商品/公司默认' },
    ...(templates.length
      ? templates.map((t) => ({ value: t.id, label: t.name }))
      : [{ value: 'builtin', label: '参考图式创意拆解' }]),
  ];
  const selectedTemplateId = options.some((o) => o.value === templateId) ? templateId : '';

  const submit = async () => {
    setError('');
    if (itemIds.length > 20) {
      setError('单次最多批量拆解 20 条视频，请减少勾选');
      return;
    }
    setSubmitting(true);
    try {
      const res = await batch.mutateAsync({ itemIds, templateId: selectedTemplateId });
      setResult(res);
      if (res.created.length > 0) {
        toast('已开始拆解 ' + res.created.length + ' 条', 'success');
        onStarted?.();
      }
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '批量拆解失败，请稍后重试');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="批量开始拆解" width={520}>
      <div className="flex flex-col gap-3 p-4.5">
        {!result ? (
          <>
            <p className="text-xs leading-relaxed text-ink-soft">
              已选 {itemIds.length} 条视频。仅「待拆解」且导入完成的视频会开始拆解，进行中或不可用的视频会自动跳过。
            </p>
            <FormField label="拆解模板" htmlFor="batch-template">
              <Select
                id="batch-template"
                block
                value={selectedTemplateId}
                options={options}
                onChange={(e) => setTemplateId(e.target.value)}
              />
            </FormField>
            {selectedTemplateId === '' && (
              <p className="text-meta text-ink-mute">每条视频按所属商品匹配：商品默认 → 公司默认 → 内置模板。</p>
            )}
            {error && <Notice tone="error">{error}</Notice>}
            <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
              <Button size="sm" variant="ghost" onClick={onClose}>
                取消
              </Button>
              <Button
                size="sm"
                variant="primary"
                loading={submitting}
                disabled={itemIds.length === 0}
                onClick={() => void submit()}
              >
                开始拆解
              </Button>
            </div>
          </>
        ) : (
          <>
            <Notice tone={result.created.length > 0 ? 'success' : 'warning'}>
              已开始拆解 {result.created.length} 条
              {result.skipped.length > 0 ? '，跳过 ' + result.skipped.length + ' 条' : ''}
            </Notice>
            {result.skipped.length > 0 && (
              <ul className="flex flex-col gap-1.5">
                {result.skipped.map((s) => (
                  <li
                    key={s.itemId}
                    className="flex items-start justify-between gap-3 rounded-lg border border-line-soft bg-panel-soft/30 px-2.5 py-1.5 text-meta"
                  >
                    <span
                      className="min-w-0 flex-1 truncate text-ink-soft"
                      title={s.title || s.itemId}
                    >
                      {s.title || s.itemId}
                    </span>
                    <span className="shrink-0 text-warn-deep">{s.reason}</span>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex justify-end border-t border-line-soft pt-3">
              <Button size="sm" variant="primary" onClick={onClose}>
                完成
              </Button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}
