import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, ListPlus, Wand2 } from 'lucide-react';
import {
  Button,
  ConfirmDialog,
  CoverImage,
  EmptyState,
  ErrorState,
  PageHeader,
  Panel,
  Skeleton,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import { useRemakeItems, useRemoveRemake } from '@app/entities/teardown/api/teardown.queries';
import { formatClock, formatDateTime } from '@app/entities/teardown/model/format';
import type { RemakeItemView } from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { ScriptModal } from '@app/features/teardown/ui/ScriptModal';

export default function RemakePage() {
  const navigate = useNavigate();
  const canAnalyze = useCan('teardown:analyze');
  const canManage = useCan('teardown:manage');
  const listQ = useRemakeItems();
  const remove = useRemoveRemake();
  const [scriptTarget, setScriptTarget] = useState<RemakeItemView | null>(null);
  const [pendingRemove, setPendingRemove] = useState<RemakeItemView | null>(null);
  const items = listQ.data ?? [];

  return (
    <TeardownShell>
      <PageHeader
        title="翻拍片单"
        meta={<span>待翻拍收藏夹 · 共 {items.length} 条</span>}
        actions={
          <Button size="sm" icon={<ArrowLeft size={13} />} onClick={() => navigate('/teardown/library')}>
            返回创意库
          </Button>
        }
      />

      {listQ.isLoading ? (
        <div className="flex flex-col gap-2.5">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      ) : listQ.isError ? (
        <ErrorState title="翻拍片单加载失败" error={listQ.error} onRetry={() => void listQ.refetch()} />
      ) : items.length === 0 ? (
        <Panel>
          <EmptyState
            icon={<ListPlus size={26} />}
            title="翻拍片单还是空的"
            description="在详情页或创意库勾选视频加入片单，再从片单生成同款脚本。"
            action={<Button variant="primary" onClick={() => navigate('/teardown/library')}>去创意库</Button>}
          />
        </Panel>
      ) : (
        <Panel className="overflow-hidden p-0">
          {items.map((it) => (
            <div key={it.creativeItemId} className="flex flex-col gap-3 border-b border-line-soft p-3.5 last:border-b-0 sm:flex-row sm:items-center">
              <CoverImage
                src={it.coverUrl}
                seed={it.coverSeed}
                alt={'视频封面：' + it.title}
                className="h-20 w-14 shrink-0 rounded-lg"
              />
              <div className="min-w-0 flex-1">
                <button
                  type="button"
                  onClick={() => navigate('/teardown/items/' + it.creativeItemId)}
                  className="line-clamp-1 text-left text-xs font-medium text-ink hover:underline"
                >
                  {it.title}
                </button>
                <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                  <span className="font-mono tabular-nums">{formatClock(it.durationSec)}</span>
                  <span>{it.sourceLabel}</span>
                  <span>{it.productName}</span>
                  <span>归属 {it.competitorName}</span>
                  <span>加入 {formatDateTime(it.addedAt)}</span>
                </p>
                {!it.hasReport && <p className="mt-1 text-meta text-warn-deep">需先完成拆解，才能生成同款脚本</p>}
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                <Button
                  size="sm"
                  variant="primary"
                  icon={<Wand2 size={13} />}
                  disabled={!it.hasReport || !it.reportId || !canAnalyze}
                  title={!canAnalyze ? '需要拆解权限' : !it.hasReport ? '需先完成拆解' : undefined}
                  onClick={() => {
                    if (it.reportId) setScriptTarget(it);
                  }}
                >
                  生成同款脚本
                </Button>
                {canManage && (
                  <Button size="sm" variant="ghost" onClick={() => setPendingRemove(it)}>
                    移出片单
                  </Button>
                )}
              </div>
            </div>
          ))}
        </Panel>
      )}

      {scriptTarget?.reportId && (
        <ScriptModal
          open={Boolean(scriptTarget)}
          onClose={() => setScriptTarget(null)}
          reportId={scriptTarget.reportId}
          defaultDurationSec={scriptTarget.durationSec}
        />
      )}

      <ConfirmDialog
        open={Boolean(pendingRemove)}
        title="移出翻拍片单？"
        description="只会从翻拍片单移除，不会删除创意视频和拆解报告。"
        details={pendingRemove ? [{ label: '视频', value: pendingRemove.title }] : undefined}
        confirmLabel="移出"
        confirmTone="danger"
        busy={remove.isPending}
        onCancel={() => setPendingRemove(null)}
        onConfirm={() => {
          if (!pendingRemove) return;
          remove.mutate(pendingRemove.creativeItemId, {
            onSuccess: () => {
              toast('已移出翻拍片单', 'success');
              setPendingRemove(null);
            },
            onError: (e) => {
              toast(e instanceof Error ? e.message : '移出失败', 'error');
              setPendingRemove(null);
            },
          });
        }}
      />
    </TeardownShell>
  );
}
