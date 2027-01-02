import { useState } from 'react';
import type { CardSubmissionOut } from '@/shared/api/schema';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Pager,
  Panel,
  PanelHeader,
  Segmented,
  Skeleton,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { useCardSubmissions } from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { ResultModal } from './ResultModal';
import { submissionStatusMeta } from './meta';

type SubmissionFilter = 'all' | 'pending_submit' | 'submitted' | 'approved' | 'rejected';

const PAGE_SIZE = 20;

export function SubmissionQueue() {
  const canManage = useCan('teardown:compliance_manage');
  const [filter, setFilter] = useState<SubmissionFilter>('all');
  const [page, setPage] = useState(1);
  const [action, setAction] = useState<{ item: CardSubmissionOut; mode: 'approved' | 'rejected' } | null>(
    null,
  );
  const q = useCardSubmissions({
    status: filter,
    scriptId: '',
    versionId: '',
    page,
    pageSize: PAGE_SIZE,
  });
  const items = q.data?.items ?? [];
  const counts = q.data?.counts;
  const total = q.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const options: { value: SubmissionFilter; label: string }[] = [
    { value: 'all', label: `全部 ${counts?.total ?? 0}` },
    { value: 'submitted', label: `审核中 ${counts?.submitted ?? 0}` },
    { value: 'approved', label: `通过 ${counts?.approved ?? 0}` },
    { value: 'rejected', label: `驳回 ${counts?.rejected ?? 0}` },
  ];
  if ((counts?.pendingSubmit ?? 0) > 0) {
    options.splice(1, 0, { value: 'pending_submit', label: `待提交 ${counts?.pendingSubmit ?? 0}` });
  }

  return (
    <Panel>
      <PanelHeader title="送审队列" meta={`${counts?.submitted ?? 0} 审核中`} />
      <Segmented
        aria-label="送审单状态筛选"
        options={options}
        value={filter}
        onChange={(value) => {
          setFilter(value);
          setPage(1);
        }}
      />
      <div className="mt-3">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState title="送审队列加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            title={filter === 'all' ? '还没有送审单' : '这个状态下没有送审单'}
            description="在创意脚本写作台点「提交卡审」，预检通过后会生成送审单。"
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((item) => {
              const status = submissionStatusMeta(item.status);
              return (
                <li
                  key={item.id}
                  className="rounded-md border border-line-soft bg-panel-soft/30 px-3 py-2.5"
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-meta text-ink-mute">{item.code}</span>
                    <Chip tone={status.tone}>{status.label}</Chip>
                    <span className="ml-auto text-meta text-ink-mute">
                      {formatDateTime(item.updatedAt)}
                    </span>
                  </div>
                  <p className="mt-1 text-xs font-medium text-ink">
                    {item.scriptTitle || '未命名脚本'} · v{item.versionNo ?? 0}
                  </p>
                  <p className="mt-0.5 text-meta text-ink-mute">
                    {[item.platform, item.account].filter(Boolean).join(' / ') || '未填平台'}
                    {item.submittedByName ? ` · ${item.submittedByName} 提交` : ''}
                  </p>
                  {item.status === 'rejected' && item.rejectText && (
                    <div className="mt-1.5 rounded-md border border-danger-line bg-danger-soft/30 px-2 py-1.5 text-meta leading-relaxed text-ink-soft">
                      驳回原文：{item.rejectText}
                      {(item.rejectAttachments ?? []).length > 0 && (
                        <span className="mt-1 flex flex-wrap gap-2">
                          {(item.rejectAttachments ?? []).map((url) => (
                            <a
                              key={url}
                              href={url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-primary underline underline-offset-2"
                            >
                              查看截图
                            </a>
                          ))}
                        </span>
                      )}
                    </div>
                  )}
                  {item.status === 'approved' && item.resultByName && (
                    <p className="mt-1 text-meta text-ok-deep">
                      {item.resultByName} 审核通过
                      {item.resultAt ? ` · ${formatDateTime(item.resultAt)}` : ''}
                    </p>
                  )}
                  {item.status === 'submitted' && canManage && (
                    <div className="mt-2 flex justify-end gap-1.5">
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setAction({ item, mode: 'rejected' })}
                      >
                        驳回
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => setAction({ item, mode: 'approved' })}
                      >
                        通过
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {totalPages > 1 && (
          <div className="mt-3">
            <Pager page={page} totalPages={totalPages} busy={q.isFetching} onChange={setPage} />
          </div>
        )}
      </div>
      {action && (
        <ResultModal
          item={action.item}
          mode={action.mode}
          onClose={() => setAction(null)}
        />
      )}
    </Panel>
  );
}
