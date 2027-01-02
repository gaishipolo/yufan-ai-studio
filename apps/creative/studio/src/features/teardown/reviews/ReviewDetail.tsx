import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import type {
  ReviewChecklistOut,
  ReviewCommentOut,
  ReviewGatesOut,
} from '@/shared/api/schema';
import {
  Button,
  Chip,
  ErrorState,
  FormField,
  Notice,
  Panel,
  PanelHeader,
  Select,
  Skeleton,
} from '@/shared/ui';
import { useCan, useSubject } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useAddReviewComment,
  useClaimReviewOrder,
  useDeleteReviewComment,
  useReviewOrder,
  useUpdateReviewGates,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { formatRange, segmentLabel } from '@app/features/teardown/content-scripts/meta';
import { DecisionModal } from './DecisionModal';
import {
  CHECKLIST_ITEMS,
  COMMENT_FIELD_OPTIONS,
  COMMENT_SEGMENT_OPTIONS,
  GATE_ITEMS,
  allChecklistGreen,
  allGatesGreen,
  commentLocation,
  isReviewActive,
  isSegmentComment,
  isSegmentField,
  reviewStatusMeta,
  type ChecklistKey,
  type CommentField,
  type GateKey,
} from './meta';

export function ReviewDetail({ reviewId }: { reviewId: string }) {
  const q = useReviewOrder(reviewId);
  if (q.isLoading) {
    return (
      <Panel>
        <div className="flex flex-col gap-3">
          <Skeleton className="h-10 w-60" />
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </Panel>
    );
  }
  if (q.isError) {
    return <ErrorState title="审稿单加载失败" error={q.error} onRetry={() => void q.refetch()} />;
  }
  if (!q.data) return null;
  return <ReviewDetailBody key={q.data.id} data={q.data} />;
}

function CommentBox({
  comment,
  canDelete,
  deleting,
  onDelete,
}: {
  comment: ReviewCommentOut;
  canDelete: boolean;
  deleting: boolean;
  onDelete: () => void;
}) {
  return (
    <li className="rounded-md border border-warn-line bg-warn-soft/40 px-2.5 py-2 text-meta">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-medium text-ink-soft">{commentLocation(comment)}</span>
        {comment.authorName && <span className="text-ink-mute">{comment.authorName}</span>}
        {canDelete && (
          <button
            type="button"
            disabled={deleting}
            onClick={onDelete}
            className="ml-auto text-meta text-ink-mute transition-colors hover:text-danger disabled:opacity-50"
          >
            删除
          </button>
        )}
      </div>
      <p className="mt-1 break-words text-xs leading-relaxed text-ink">问题：{comment.issue}</p>
      {comment.suggestion && (
        <p className="mt-0.5 break-words text-meta leading-relaxed text-ink-soft">
          建议：{comment.suggestion}
        </p>
      )}
    </li>
  );
}

function ReviewDetailBody({ data }: { data: NonNullable<ReturnType<typeof useReviewOrder>['data']> }) {
  const navigate = useNavigate();
  const subject = useSubject();
  const canReview = useCan('teardown:review');
  const claim = useClaimReviewOrder();
  const updateGates = useUpdateReviewGates();
  const addComment = useAddReviewComment();
  const deleteComment = useDeleteReviewComment();
  const [decisionMode, setDecisionMode] = useState<'approved' | 'returned' | null>(null);
  const [field, setField] = useState<CommentField>('voiceover');
  const [segmentKey, setSegmentKey] = useState('A');
  const [issue, setIssue] = useState('');
  const [suggestion, setSuggestion] = useState('');
  const [commentError, setCommentError] = useState('');

  const status = reviewStatusMeta(data.status);
  const active = isReviewActive(data.status);
  const isSuper = (subject.permissions ?? []).includes('*');
  const otherAssignee = Boolean(
    data.assigneeId && data.assigneeId !== subject.id && !isSuper,
  );
  const canOperate = canReview && active && !otherAssignee;
  const gates: ReviewGatesOut = data.gates ?? {};
  const checklist: ReviewChecklistOut = data.checklist ?? {};
  const comments = data.comments ?? [];
  const segments = data.version?.segments ?? [];
  const history = data.history ?? [];
  const gatesDone = GATE_ITEMS.filter((item) => Boolean(gates[item.key])).length;
  const checklistDone = CHECKLIST_ITEMS.filter((item) => Boolean(checklist[item.key])).length;
  const gatesOk = allGatesGreen(gates);
  const checklistOk = allChecklistGreen(checklist);
  const hasSegmentComment = comments.some((comment) => isSegmentComment(comment));
  const generalComments = comments.filter(
    (comment) => !['A', 'B', 'C', 'D'].includes(comment.segmentKey ?? ''),
  );

  const runClaim = async () => {
    try {
      await claim.mutateAsync(data.id);
      toast(`已认领审稿单 ${data.code}`, 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '认领失败', 'error');
    }
  };

  const toggleGate = async (key: GateKey, value: boolean) => {
    if (!canOperate) return;
    const patch: ReviewGatesOut = {};
    patch[key] = value;
    try {
      await updateGates.mutateAsync({ id: data.id, body: { gates: patch } });
    } catch (e) {
      toast(e instanceof Error ? e.message : '保存失败', 'error');
    }
  };

  const toggleChecklist = async (key: ChecklistKey, value: boolean) => {
    if (!canOperate) return;
    const patch: ReviewChecklistOut = {};
    patch[key] = value;
    try {
      await updateGates.mutateAsync({ id: data.id, body: { checklist: patch } });
    } catch (e) {
      toast(e instanceof Error ? e.message : '保存失败', 'error');
    }
  };

  const submitComment = async () => {
    const text = issue.trim();
    if (!text) {
      setCommentError('请填写批注问题');
      return;
    }
    setCommentError('');
    try {
      await addComment.mutateAsync({
        id: data.id,
        body: {
          segmentKey: isSegmentField(field) ? segmentKey : '',
          field,
          issue: text,
          suggestion: suggestion.trim(),
        },
      });
      setIssue('');
      setSuggestion('');
    } catch (e) {
      const message = e instanceof Error ? e.message : '添加批注失败';
      setCommentError(message);
      toast(message, 'error');
    }
  };

  const removeComment = async (commentId: string) => {
    try {
      await deleteComment.mutateAsync({ id: data.id, commentId });
    } catch (e) {
      toast(e instanceof Error ? e.message : '删除批注失败', 'error');
    }
  };

  const canDeleteComment = (comment: ReviewCommentOut): boolean =>
    canOperate && (isSuper || (Boolean(comment.authorId) && comment.authorId === subject.id));

  return (
    <div className="flex flex-col gap-3">
      <Panel>
        <div className="flex flex-wrap items-center gap-2">
          <div className="min-w-0 flex-1">
            <h2 className="text-lead font-semibold tracking-[-.01em] text-ink">
              {data.scriptTitle || '未命名脚本'} · v{data.versionNo ?? 0}
            </h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-meta text-ink-mute">
              <span className="font-mono">{data.code}</span>
              <Chip tone={status.tone}>{status.label}</Chip>
              <span>第 {data.roundNo ?? 1} 轮</span>
              {data.qCode && <Chip tone="ok">{data.qCode} 已过</Chip>}
              {data.frameworkCode && (
                <span className="font-mono text-ink-soft">{data.frameworkCode}</span>
              )}
              {data.submittedByName && <span>{data.submittedByName} 提交</span>}
              {data.submittedAt && <span>{formatDateTime(data.submittedAt)}</span>}
              {data.assigneeName && <span>审稿人：{data.assigneeName}</span>}
            </div>
          </div>
          {active && canReview && !data.assigneeId && (
            <Button
              size="sm"
              variant="primary"
              loading={claim.isPending}
              onClick={() => void runClaim()}
            >
              认领审稿
            </Button>
          )}
        </div>
        {active && !canReview && (
          <Notice tone="info" className="mt-3">
            只读：当前账号没有审稿权限（teardown:review）。
          </Notice>
        )}
        {active && canReview && otherAssignee && (
          <Notice tone="info" className="mt-3">
            该审稿单已由 {data.assigneeName || '其他审稿人'} 认领，当前只读。
          </Notice>
        )}
        {!active && data.status === 'approved' && (
          <Notice tone="success" className="mt-3">
            已通过，v{data.versionNo ?? 0} 已冻结为审稿通过版。
            {data.summaryNote ? ` 备注：${data.summaryNote}` : ''}
          </Notice>
        )}
        {!active && data.status === 'returned' && (
          <Notice tone="warning" className="mt-3">
            已退回修改，等待编导改稿提交新版本后进入下一轮复审。
            {data.summaryNote ? ` 备注：${data.summaryNote}` : ''}
          </Notice>
        )}
      </Panel>

      <Panel>
        <PanelHeader
          title="三关与检查单"
          meta={`${gatesDone}/3 关 · ${checklistDone}/6 项`}
        />
        <div className="grid gap-2 sm:grid-cols-3">
          {GATE_ITEMS.map((item, index) => (
            <label
              key={item.key}
              className="flex items-center gap-2 rounded-md border border-line-soft bg-panel-soft/30 px-2.5 py-2 text-xs text-ink"
            >
              <input
                type="checkbox"
                aria-label={item.label}
                checked={Boolean(gates[item.key])}
                disabled={!canOperate || updateGates.isPending}
                onChange={(e) => void toggleGate(item.key, e.target.checked)}
              />
              <span className="font-mono text-meta text-ink-mute">{index + 1}</span>
              {item.label}
            </label>
          ))}
        </div>
        <div className="mt-3 grid gap-1.5 sm:grid-cols-2">
          {CHECKLIST_ITEMS.map((item) => (
            <label key={item.key} className="flex items-center gap-2 text-xs text-ink-soft">
              <input
                type="checkbox"
                aria-label={item.label}
                checked={Boolean(checklist[item.key])}
                disabled={!canOperate || updateGates.isPending}
                onChange={(e) => void toggleChecklist(item.key, e.target.checked)}
              />
              {item.label}
            </label>
          ))}
        </div>
      </Panel>

      <Panel>
        <PanelHeader title="脚本内容（只读）" meta={`v${data.versionNo ?? 0}`} />
        {generalComments.length > 0 && (
          <div className="mb-3">
            <p className="mb-1.5 text-meta text-ink-soft">案例 / 框架批注</p>
            <ul className="flex flex-col gap-1.5">
              {generalComments.map((comment) => (
                <CommentBox
                  key={comment.id}
                  comment={comment}
                  canDelete={canDeleteComment(comment)}
                  deleting={deleteComment.isPending}
                  onDelete={() => void removeComment(comment.id)}
                />
              ))}
            </ul>
          </div>
        )}
        {segments.length === 0 ? (
          <p className="text-meta text-ink-mute">该版本没有段落。</p>
        ) : (
          <div className="flex flex-col gap-2.5">
            {segments.map((seg) => {
              const segComments = comments.filter(
                (comment) => (comment.segmentKey ?? '') === seg.key,
              );
              const benchmarks = seg.benchmark ?? [];
              return (
                <article
                  key={seg.key}
                  className="rounded-md border border-line-soft px-3 py-2.5"
                >
                  <header className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-meta text-ink-mute">{seg.key}</span>
                    <span className="text-xs font-medium text-ink">
                      {segmentLabel(seg.key)}
                    </span>
                    {benchmarks.length > 0 && (
                      <span className="text-meta text-ink-mute">
                        对标 {benchmarks.length}
                      </span>
                    )}
                  </header>
                  {benchmarks.length > 0 && (
                    <div className="mt-2 rounded-md bg-panel-soft/40 px-2.5 py-2 text-meta">
                      <p className="text-ink-mute">对标原片</p>
                      <ul className="mt-1 flex flex-col gap-1.5">
                        {benchmarks.map((bench, index) => (
                          <li key={`${bench.itemId ?? ''}|${bench.segmentIndex ?? 0}|${index}`}>
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-ink-soft">
                              <span className="font-medium text-ink">
                                {bench.label || '未命名段落'}
                              </span>
                              <span className="font-mono tabular-nums text-ink-mute">
                                {formatRange(bench.startSec, bench.endSec)}
                              </span>
                              {bench.itemTitle && <span>{bench.itemTitle}</span>}
                              {bench.itemId && (
                                <Link
                                  to={`/teardown/items/${encodeURIComponent(bench.itemId)}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="text-primary underline underline-offset-2"
                                >
                                  查看拆解报告
                                </Link>
                              )}
                            </div>
                            {bench.excerpt && (
                              <p className="mt-0.5 leading-relaxed text-ink-soft">
                                {bench.excerpt}
                              </p>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <div className="mt-2 grid gap-2 sm:grid-cols-3">
                    <div>
                      <p className="text-meta text-ink-mute">口播</p>
                      <p className="mt-0.5 whitespace-pre-wrap break-words text-xs leading-relaxed text-ink">
                        {seg.content || '—'}
                      </p>
                    </div>
                    <div>
                      <p className="text-meta text-ink-mute">画面</p>
                      <p className="mt-0.5 whitespace-pre-wrap break-words text-meta leading-relaxed text-ink-soft">
                        {seg.visual || '—'}
                      </p>
                    </div>
                    <div>
                      <p className="text-meta text-ink-mute">字幕</p>
                      <p className="mt-0.5 whitespace-pre-wrap break-words text-meta leading-relaxed text-ink-soft">
                        {seg.subtitle || '—'}
                      </p>
                    </div>
                  </div>
                  {segComments.length > 0 && (
                    <ul className="mt-2 flex flex-col gap-1.5">
                      {segComments.map((comment) => (
                        <CommentBox
                          key={comment.id}
                          comment={comment}
                          canDelete={canDeleteComment(comment)}
                          deleting={deleteComment.isPending}
                          onDelete={() => void removeComment(comment.id)}
                        />
                      ))}
                    </ul>
                  )}
                </article>
              );
            })}
          </div>
        )}

        {canOperate && (
          <div className="mt-4 border-t border-line-soft pt-3">
            <p className="text-meta text-ink-soft">添加批注</p>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <div>
                <Select
                  aria-label="批注字段"
                  value={field}
                  options={COMMENT_FIELD_OPTIONS}
                  onChange={(e) => setField(e.target.value as CommentField)}
                />
              </div>
              <div>
                <Select
                  aria-label="批注段位"
                  value={segmentKey}
                  options={COMMENT_SEGMENT_OPTIONS}
                  disabled={!isSegmentField(field)}
                  onChange={(e) => setSegmentKey(e.target.value)}
                />
              </div>
            </div>
            <p className="mt-1 text-meta text-ink-mute">
              段+字段批注挂在口播/画面/字幕；案例或框架关会挂到整条脚本。
            </p>
            <FormField label="问题" htmlFor="review-comment-issue" required>
              <textarea
                id="review-comment-issue"
                value={issue}
                onChange={(e) => {
                  setIssue(e.target.value);
                  if (commentError) setCommentError('');
                }}
                rows={2}
                maxLength={1000}
                placeholder="哪里不对"
                className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
              />
            </FormField>
            <FormField label="建议改法" htmlFor="review-comment-suggestion">
              <textarea
                id="review-comment-suggestion"
                value={suggestion}
                onChange={(e) => setSuggestion(e.target.value)}
                rows={2}
                maxLength={1000}
                placeholder="建议怎么改（选填）"
                className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
              />
            </FormField>
            {commentError && (
              <p role="alert" className="mt-1 text-meta text-danger">
                {commentError}
              </p>
            )}
            <div className="mt-2 flex justify-end">
              <Button
                size="sm"
                variant="primary"
                loading={addComment.isPending}
                onClick={() => void submitComment()}
              >
                添加批注
              </Button>
            </div>
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader title="审稿记录" meta={`${history.length} 轮`} />
        <ul className="flex flex-col gap-1.5">
          {history.map((item) => {
            const itemStatus = reviewStatusMeta(item.status);
            const current = item.id === data.id;
            return (
              <li key={item.id}>
                <button
                  type="button"
                  aria-current={current ? 'true' : undefined}
                  onClick={() => {
                    if (!current) navigate(`/teardown/reviews/${encodeURIComponent(item.id)}`);
                  }}
                  className={`w-full rounded-md border px-2.5 py-2 text-left text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${
                    current
                      ? 'border-primary-line bg-primary-soft/40'
                      : 'border-line-soft hover:bg-panel-soft/60'
                  }`}
                >
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-ink-mute">{item.code}</span>
                    <Chip tone={itemStatus.tone}>{itemStatus.label}</Chip>
                    <span className="text-ink-mute">第 {item.roundNo ?? 1} 轮</span>
                    {item.assigneeName && (
                      <span className="ml-auto text-ink-mute">{item.assigneeName}</span>
                    )}
                  </span>
                  {item.summaryNote && (
                    <span className="mt-1 block break-words leading-relaxed text-ink-soft">
                      {item.summaryNote}
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </Panel>

      {active && canOperate && (
        <Panel>
          <PanelHeader title="审稿结论" />
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="secondary"
              disabled={!hasSegmentComment || updateGates.isPending}
              title={
                hasSegmentComment ? undefined : '退回修改前至少添加一条段+字段批注'
              }
              onClick={() => setDecisionMode('returned')}
            >
              退回修改
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={!gatesOk || !checklistOk || updateGates.isPending}
              title={
                gatesOk && checklistOk ? undefined : '三关和 6 项检查单全部勾选后才能通过'
              }
              onClick={() => setDecisionMode('approved')}
            >
              通过并冻结 v{data.versionNo ?? 0}
            </Button>
            {!hasSegmentComment && (
              <span className="text-meta text-ink-mute">
                退回前至少添加一条段+字段批注
              </span>
            )}
            {!gatesOk || !checklistOk ? (
              <span className="text-meta text-ink-mute">
                三关和 6 项检查单全部勾选后才能通过
              </span>
            ) : null}
          </div>
        </Panel>
      )}

      {decisionMode && (
        <DecisionModal
          review={data}
          mode={decisionMode}
          onClose={() => setDecisionMode(null)}
        />
      )}
    </div>
  );
}
