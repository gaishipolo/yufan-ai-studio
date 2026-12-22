import { useEffect, useState } from 'react';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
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
 * 拆解报告整体结果的反馈：点赞 / 点踩互斥二选一，点踩可填写评价（选填）。
 *
 * - 每份拆解报告各一份反馈，所有能看结果的用户都可见；
 * - 同一用户同一报告只保留一条：再点一次当前选项 = 取消（删除）；点另一项 = 切换；
 * - 点踩时可写评价（最多 1000 字），点踩后修改评价点「保存评价」；点赞不保存评价；
 * - 点踩是否已处理由运维面板闭环（此处只读展示处理状态）。
 */
export function ReportFeedbackPanel({ reportId }: { reportId: string }) {
  const subject = useSubject();
  const feedbackQ = useReportFeedback(reportId);
  const setFeedback = useSetReportFeedback();
  const clearFeedback = useClearReportFeedback();
  const data = feedbackQ.data;
  const mine = data?.items.find((item) => item.userId === subject.id) ?? null;
  const mineKind = mine ? (mine.kind ?? 'dislike') : null;
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');

  /* 拿到「我的评价」后回填输入框；切报告时页面按 reportId 重新挂载本组件 */
  useEffect(() => {
    setDraft(mineKind === 'dislike' ? (mine?.comment ?? '') : '');
  }, [mine?.comment, mineKind, reportId]);

  const busy = setFeedback.isPending || clearFeedback.isPending;

  const vote = (kind: 'like' | 'dislike') => {
    setError('');
    if (mineKind === kind) {
      /* 再点一次当前选项 = 取消（点踩/点赞都删掉自己的那条） */
      clearFeedback.mutate(reportId, {
        onSuccess: () => {
          setDraft('');
          toast(kind === 'like' ? '已取消点赞' : '已取消点踩', 'success');
        },
        onError: (e) => setError(e instanceof Error ? e.message : '取消失败，请稍后重试'),
      });
      return;
    }
    const comment = kind === 'dislike' ? draft.trim() : '';
    if (comment.length > MAX_COMMENT) {
      setError(`评价最多 ${MAX_COMMENT} 字`);
      return;
    }
    setFeedback.mutate(
      { reportId, kind, comment },
      {
        onSuccess: () => {
          toast(kind === 'like' ? '已点赞这份拆解结果' : '已点踩这份拆解结果', 'success');
        },
        onError: (e) => setError(e instanceof Error ? e.message : '提交失败，请稍后重试'),
      },
    );
  };

  const saveComment = () => {
    setError('');
    const comment = draft.trim();
    if (comment.length > MAX_COMMENT) {
      setError(`评价最多 ${MAX_COMMENT} 字`);
      return;
    }
    setFeedback.mutate(
      { reportId, kind: 'dislike', comment },
      {
        onSuccess: () => toast('评价已保存', 'success'),
        onError: (e) => setError(e instanceof Error ? e.message : '保存失败，请稍后重试'),
      },
    );
  };

  const likes = data?.likeTotal ?? 0;
  const dislikes = data?.total ?? 0;
  const hasVotes = likes + dislikes > 0;

  return (
    <Panel>
      <PanelHeader
        title="结果反馈"
        meta={
          hasVotes
            ? `${likes} 人点赞 · ${dislikes} 人点踩`
            : '点赞或点踩这份拆解结果'
        }
      />
      {feedbackQ.isError && (
        <p className="text-meta text-danger-deep">反馈加载失败，请刷新后重试</p>
      )}
      <div className="flex flex-col gap-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={mineKind === 'like' ? 'primary' : 'ghost'}
            icon={<ThumbsUp size={13} />}
            aria-pressed={mineKind === 'like'}
            loading={busy}
            onClick={() => vote('like')}
          >
            {mineKind === 'like' ? '已点赞' : '点赞'}
          </Button>
          <Button
            size="sm"
            variant={mineKind === 'dislike' ? 'primary' : 'ghost'}
            icon={<ThumbsDown size={13} />}
            aria-pressed={mineKind === 'dislike'}
            loading={busy}
            onClick={() => vote('dislike')}
          >
            {mineKind === 'dislike' ? '已点踩' : '点踩'}
          </Button>
          <span className="text-meta text-ink-mute">
            {mineKind
              ? `你已${mineKind === 'like' ? '点赞' : '点踩'}这份拆解结果，再点一次可取消`
              : '这份拆解结果对你有帮助吗？点踩可顺带说说哪里不对'}
          </span>
        </div>

        {mineKind !== 'like' && (
          <div className="flex flex-col gap-1.5">
            <textarea
              aria-label="评价（选填）"
              maxLength={MAX_COMMENT}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="评价（选填）：说说这份拆解结果哪里不对…"
              className={cn(
                'min-h-[72px] w-full rounded-lg border border-line bg-panel p-2.5 text-xs leading-relaxed text-ink',
                'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
              )}
            />
            <div className="flex flex-wrap items-center gap-2">
              {mineKind === 'dislike' && (
                <Button size="sm" variant="primary" loading={busy} onClick={saveComment}>
                  保存评价
                </Button>
              )}
              <span className="ml-auto font-mono text-meta tabular-nums text-ink-mute">
                {draft.length}/{MAX_COMMENT}
              </span>
            </div>
          </div>
        )}
        {error && <p className="text-meta text-danger-deep">{error}</p>}
        {data && data.items.length > 0 && (
          <ul className="flex flex-col gap-2 border-t border-line-soft pt-2.5">
            {data.items.map((item) => {
              const kind = item.kind ?? 'dislike';
              return (
                <li key={item.id} className="text-meta">
                  <p className="flex flex-wrap items-center gap-x-2 text-ink-mute">
                    <span
                      className={cn(
                        'inline-flex items-center gap-0.5 rounded-xs border px-1 py-px text-meta',
                        kind === 'like'
                          ? 'border-primary-line bg-primary-soft text-primary-deep'
                          : 'border-line bg-panel-soft text-ink-soft',
                      )}
                    >
                      {kind === 'like' ? <ThumbsUp size={10} /> : <ThumbsDown size={10} />}
                      {kind === 'like' ? '点赞' : '点踩'}
                    </span>
                    <span className="font-medium text-ink-soft">
                      {item.userId === subject.id ? '我' : item.userName || '未知用户'}
                    </span>
                    <span className="font-mono tabular-nums">
                      {formatDateTime(item.updatedAt || item.createdAt)}
                    </span>
                    {kind === 'dislike' && item.handled && (
                      <span className="inline-flex items-center rounded-xs border border-line bg-panel px-1 py-px">
                        已处理
                      </span>
                    )}
                  </p>
                  {kind === 'dislike' && (
                    <p className="mt-0.5 whitespace-pre-wrap leading-relaxed text-ink-soft">
                      {item.comment || '（只点踩，没写评价）'}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </Panel>
  );
}
