import { useEffect, useState } from 'react';
import { ThumbsDown } from 'lucide-react';
import { Button, Panel, PanelHeader } from '@/shared/ui';
import { useSubject } from '@/shared/access';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { formatDateTime } from '@app/entities/teardown/model/format';
import {
  useClearReportFeedback,
  useReportFeedback,
  useSetReportFeedback,
} from '@app/entities/teardown/api/teardown.queries';

/** 与后端 ReportFeedbackIn.comment 的 max_length 一致。 */
const MAX_COMMENT = 1000;

/**
 * 拆解报告整体结果的反馈：点踩 + 评价（选填）。
 *
 * - 每份拆解报告各一份反馈，所有能看结果的用户都可见；
 * - 提交即点踩；再次提交是修改评价；「取消点踩」删掉自己的那条；
 * - 点踩数 = 条数（每个用户对每份报告最多一条）。
 */
export function ReportFeedbackPanel({ reportId }: { reportId: string }) {
  const subject = useSubject();
  const feedbackQ = useReportFeedback(reportId);
  const setFeedback = useSetReportFeedback();
  const clearFeedback = useClearReportFeedback();
  const data = feedbackQ.data;
  const mine = data?.items.find((item) => item.userId === subject.id) ?? null;
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');

  /* 拿到「我的评价」后回填输入框；切报告时页面按 reportId 重新挂载本组件 */
  useEffect(() => {
    setDraft(mine?.comment ?? '');
  }, [mine?.comment, reportId]);

  const submit = () => {
    setError('');
    const comment = draft.trim();
    if (comment.length > MAX_COMMENT) {
      setError(`评价最多 ${MAX_COMMENT} 字`);
      return;
    }
    setFeedback.mutate(
      { reportId, comment },
      {
        onSuccess: () => toast(mine ? '评价已保存' : '已点踩这份拆解结果', 'success'),
        onError: (e) => setError(e instanceof Error ? e.message : '提交失败，请稍后重试'),
      },
    );
  };

  const cancel = () => {
    setError('');
    clearFeedback.mutate(reportId, {
      onSuccess: () => {
        setDraft('');
        toast('已取消点踩', 'success');
      },
      onError: (e) => setError(e instanceof Error ? e.message : '取消失败，请稍后重试'),
    });
  };

  const busy = setFeedback.isPending || clearFeedback.isPending;
  const total = data?.total ?? 0;

  return (
    <Panel>
      <PanelHeader
        title="结果反馈"
        meta={total > 0 ? `${total} 人点踩` : '对这份拆解结果不满意？点踩并说说哪里不对'}
      />
      {feedbackQ.isError && (
        <p className="text-meta text-danger-deep">反馈加载失败，请刷新后重试</p>
      )}
      <div className="flex flex-col gap-2.5">
        {mine && (
          <p className="flex items-center gap-1 text-meta text-ink-soft">
            <ThumbsDown size={12} />
            你已点踩这份拆解结果
          </p>
        )}
        <textarea
          aria-label="评价（选填）"
          maxLength={MAX_COMMENT}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder={mine ? '评价（选填）：说说哪里不对…' : '评价（选填）：说说这份拆解结果哪里不对…'}
          className={cn(
            'min-h-[72px] w-full rounded-lg border border-line bg-panel p-2.5 text-xs leading-relaxed text-ink',
            'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
          )}
        />
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={mine ? 'ghost' : 'primary'}
            icon={<ThumbsDown size={13} />}
            loading={busy}
            onClick={submit}
          >
            {mine ? '保存评价' : '点踩'}
          </Button>
          {mine && (
            <Button size="sm" variant="ghost" disabled={busy} onClick={cancel}>
              取消点踩
            </Button>
          )}
          <span className="ml-auto font-mono text-meta tabular-nums text-ink-mute">
            {draft.length}/{MAX_COMMENT}
          </span>
        </div>
        {error && <p className="text-meta text-danger-deep">{error}</p>}
        {data && data.items.length > 0 && (
          <ul className="flex flex-col gap-2 border-t border-line-soft pt-2.5">
            {data.items.map((item) => (
              <li key={item.id} className="text-meta">
                <p className="flex flex-wrap items-center gap-x-2 text-ink-mute">
                  <span className="font-medium text-ink-soft">
                    {item.userId === subject.id ? '我' : item.userName || '未知用户'}
                  </span>
                  <span className="font-mono tabular-nums">
                    {formatDateTime(item.updatedAt || item.createdAt)}
                  </span>
                </p>
                <p className="mt-0.5 whitespace-pre-wrap leading-relaxed text-ink-soft">
                  {item.comment || '（只点踩，没写评价）'}
                </p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}
