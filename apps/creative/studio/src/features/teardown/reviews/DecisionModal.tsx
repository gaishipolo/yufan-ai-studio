import { useEffect, useState } from 'react';
import type { ReviewOrderDetailOut } from '@/shared/api/schema';
import { Button, FormField, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useDecideReviewOrder } from '@app/entities/teardown/api/teardown.queries';

export function DecisionModal({
  review,
  mode,
  onClose,
}: {
  review: ReviewOrderDetailOut;
  mode: 'approved' | 'returned';
  onClose: () => void;
}) {
  const decide = useDecideReviewOrder();
  const [note, setNote] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    setNote(review.summaryNote ?? '');
    setError('');
  }, [review.id, review.summaryNote, mode]);

  const confirm = async () => {
    setError('');
    try {
      await decide.mutateAsync({
        id: review.id,
        body: { decision: mode, summaryNote: note.trim() },
      });
      toast(
        mode === 'approved'
          ? `审稿通过，v${review.versionNo ?? 0} 已冻结`
          : `已退回修改 ${review.code}`,
        'success',
      );
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : '提交审稿结论失败');
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={
        mode === 'approved'
          ? `通过并冻结 v${review.versionNo ?? 0}`
          : `退回修改 ${review.code}`
      }
      width={480}
    >
      <div className="flex flex-col gap-3 p-4.5">
        <Notice tone={mode === 'approved' ? 'success' : 'warning'}>
          {mode === 'approved'
            ? `通过后 v${review.versionNo ?? 0} 冻结为「审稿通过版」，结论不可更改；后续制作单只认该版本。`
            : '退回后编导需改稿保存新版本，并重新过卡审 Q 与下一轮审稿；本轮批注会保留。'}
        </Notice>
        <FormField label="审稿备注" htmlFor="review-decision-note">
          <textarea
            id="review-decision-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={3}
            maxLength={1000}
            placeholder={mode === 'approved' ? '通过备注（选填）' : '退回原因（选填，建议写清重点）'}
            className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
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
            loading={decide.isPending}
            onClick={() => void confirm()}
          >
            {mode === 'approved' ? '确认通过并冻结' : '确认退回'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
