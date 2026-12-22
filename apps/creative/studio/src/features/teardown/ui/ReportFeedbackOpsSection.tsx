import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, RotateCcw } from 'lucide-react';
import { Button, Notice, Panel, Tabs } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@app/entities/teardown/model/format';
import {
  useFeedbackAdminList,
  useHandleFeedback,
} from '@app/entities/teardown/api/teardown.queries';

type FeedbackStatus = 'open' | 'handled' | 'all';

/**
 * 运维面板「拆解结果反馈」区块（闭环）：
 * 汇总用户对拆解报告整体结果的点踩与评价，可按待处理/已处理筛选，
 * 点视频标题跳到对应报告；处理完可标记已处理（附处理备注），也可以重新打开。
 * 用户改了反馈（切换赞/踩或改评价）会重新回到待处理。
 */
export default function ReportFeedbackOpsSection() {
  const [status, setStatus] = useState<FeedbackStatus>('open');
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const query = useFeedbackAdminList(status);
  const handle = useHandleFeedback();
  const data = query.data;
  const items = data?.items ?? [];

  const submitHandle = (id: string) => {
    handle.mutate(
      { id, handled: true, note: note.trim() },
      {
        onSuccess: () => {
          setNoteFor(null);
          setNote('');
        },
      },
    );
  };

  const reopen = (id: string) => {
    handle.mutate({ id, handled: false });
  };

  return (
    <Panel className="mt-4 p-4">
      <section aria-label="拆解结果反馈">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-lead font-semibold tracking-[.2px] text-ink">拆解结果反馈</h2>
            <p className="mt-0.5 text-micro text-ink-mute">
              用户在拆解报告里点踩并写的评价；处理完可标记已处理（可写备注），用户修改评价会重新回到待处理。
            </p>
          </div>
          {data && (
            <p className="shrink-0 text-meta text-ink-mute">
              待处理 <span className="font-mono tabular-nums text-ink">{data.openTotal}</span> · 已处理{' '}
              <span className="font-mono tabular-nums text-ink">{data.handledTotal}</span>
            </p>
          )}
        </div>

        <div className="mt-3">
          <Tabs
            items={[
              { value: 'open', label: '待处理' },
              { value: 'handled', label: '已处理' },
              { value: 'all', label: '全部' },
            ]}
            value={status}
            onChange={(value) => {
              setStatus(value as FeedbackStatus);
              setNoteFor(null);
              setNote('');
            }}
          />
        </div>

        {query.isError && (
          <Notice tone="error" title="反馈列表读取失败" className="mt-3">
            请刷新后重试
          </Notice>
        )}
        {query.isLoading && <p className="mt-3 text-meta text-ink-mute">加载中…</p>}
        {!query.isLoading && !query.isError && items.length === 0 && (
          <p className="mt-3 text-meta text-ink-mute">
            {status === 'open' ? '没有待处理的点踩反馈。' : '暂无记录。'}
          </p>
        )}
        {items.length > 0 && (
          <ul className="mt-3 flex flex-col gap-2.5">
            {items.map((item) => (
              <li
                key={item.id}
                className="rounded-lg border border-line-soft bg-panel-soft/50 p-3 text-meta"
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-ink-mute">
                  <Link
                    to={`/teardown/items/${item.itemId}?report=${item.reportId}`}
                    className="font-medium text-primary-deep underline underline-offset-2"
                  >
                    {item.itemTitle || '（视频已删除）'}
                  </Link>
                  <span>· 点踩人 {item.userName || '未知用户'}</span>
                  <span className="font-mono tabular-nums">· {formatDateTime(item.createdAt)}</span>
                  <span
                    className={cn(
                      'ml-auto inline-flex items-center rounded-xs border px-1.5 py-px',
                      item.handled
                        ? 'border-line bg-panel text-ink-soft'
                        : 'border-gold-line bg-warn-soft text-warn-deep',
                    )}
                  >
                    {item.handled ? '已处理' : '待处理'}
                  </span>
                </div>
                <p className="mt-1.5 whitespace-pre-wrap leading-relaxed text-ink">
                  {item.comment || '（只点踩，没写评价）'}
                </p>
                {item.handled ? (
                  <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-ink-mute">
                    <span>
                      {item.handledByName || '管理员'} 于{' '}
                      {item.handledAt ? formatDateTime(item.handledAt) : '—'} 处理
                    </span>
                    {item.handledNote && <span>· 备注：{item.handledNote}</span>}
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<RotateCcw size={12} />}
                      disabled={handle.isPending}
                      onClick={() => reopen(item.id)}
                    >
                      重新打开
                    </Button>
                  </div>
                ) : noteFor === item.id ? (
                  <div className="mt-2 flex flex-col gap-2">
                    <textarea
                      aria-label="处理备注（选填）"
                      maxLength={500}
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      placeholder="处理备注（选填）：改了什么、后续怎么处理…"
                      className={cn(
                        'min-h-[56px] w-full rounded-lg border border-line bg-panel p-2.5 text-xs leading-relaxed text-ink',
                        'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
                      )}
                    />
                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        icon={<Check size={12} />}
                        loading={handle.isPending}
                        onClick={() => submitHandle(item.id)}
                      >
                        确认已处理
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setNoteFor(null);
                          setNote('');
                        }}
                      >
                        取消
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2">
                    <Button
                      size="sm"
                      onClick={() => {
                        setNoteFor(item.id);
                        setNote('');
                      }}
                    >
                      标记已处理
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </Panel>
  );
}
