import { useEffect, useState } from 'react';
import type { CardSubmissionOut } from '@/shared/api/schema';
import { Button, FormField, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useSubmitCardSubmissionResult } from '@app/entities/teardown/api/teardown.queries';

export function ResultModal({
  item,
  mode,
  onClose,
}: {
  item: CardSubmissionOut;
  mode: 'approved' | 'rejected';
  onClose: () => void;
}) {
  const submit = useSubmitCardSubmissionResult();
  const [rejectText, setRejectText] = useState('');
  const [attachmentsText, setAttachmentsText] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    setRejectText('');
    setAttachmentsText('');
    setError('');
  }, [item.id, mode]);

  const confirm = async () => {
    const text = rejectText.trim();
    if (mode === 'rejected' && !text) {
      setError('驳回必须填写驳回原文');
      return;
    }
    setError('');
    try {
      await submit.mutateAsync({
        id: item.id,
        body: {
          result: mode,
          rejectText: mode === 'rejected' ? text : '',
          rejectAttachments:
            mode === 'rejected'
              ? attachmentsText
                  .split(/\r?\n/)
                  .map((line) => line.trim())
                  .filter(Boolean)
              : [],
        },
      });
      toast(`送审单 ${item.code} 已${mode === 'approved' ? '通过' : '驳回'}`, 'success');
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : '录入结果失败');
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={`${mode === 'approved' ? '审核通过' : '驳回'} ${item.code}`}
      width={480}
    >
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-xs text-ink-soft">
          {item.scriptTitle || '未命名脚本'} · v{item.versionNo ?? 0}
          {item.platform ? ` → ${item.platform}` : ''}
        </p>
        {mode === 'rejected' ? (
          <>
            <FormField label="驳回原文" htmlFor="submission-reject-text" required>
              <textarea
                id="submission-reject-text"
                value={rejectText}
                onChange={(e) => setRejectText(e.target.value)}
                rows={4}
                maxLength={2000}
                placeholder="粘贴平台或卡审的驳回原文"
                className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
              />
            </FormField>
            <FormField label="驳回截图链接" htmlFor="submission-reject-attachments">
              <textarea
                id="submission-reject-attachments"
                value={attachmentsText}
                onChange={(e) => setAttachmentsText(e.target.value)}
                rows={2}
                placeholder="每行一个链接，可留空"
                className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
              />
            </FormField>
          </>
        ) : (
          <Notice tone="info">确认该送审单审核通过？结果录入后不可更改。</Notice>
        )}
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
            loading={submit.isPending}
            onClick={() => void confirm()}
          >
            {mode === 'approved' ? '确认通过' : '确认驳回'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
