import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Play } from 'lucide-react';
import type { MixcutOrderOut } from '@/shared/api/schema';
import { useCan, useSubject } from '@/shared/access/use-access';
import {
  useCancelMixcutOrder,
  useMixcutOrder,
  useMixcutTaxonomy,
  useRetryMixcutCut,
  useSubmitMixcutOrder,
} from '@app/entities/mixcut/api/mixcut.queries';
import { formatDateTime } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  Chip,
  ConfirmDialog,
  ErrorState,
  PageHeader,
  Panel,
} from '@/shared/ui';
import { EditDraftModal } from './EditDraftModal';
import { CombinationOverview } from './CombinationOverview';
import { ApprovedCutsDialog } from './ApprovedCutsDialog';
import { RenderVideo } from './RenderVideo';
import { RenderErrorDialog } from './RenderErrorDialog';
import { formatSeconds } from '../model/duration';
import { cutStatusLabel, orderStatusLabel } from '../model/status';

interface OrderDetailPanelProps {
  orderId: string;
  onBack: () => void;
}

export function OrderDetailPanel({ orderId, onBack }: OrderDetailPanelProps) {
  const order = useMixcutOrder(orderId);
  const taxonomy = useMixcutTaxonomy();
  const submit = useSubmitMixcutOrder();
  const cancel = useCancelMixcutOrder();
  const retry = useRetryMixcutCut();
  const canReview = useCan('mixcut:review');
  const canCreate = useCan('mixcut:order:create');
  const subject = useSubject();
  const [errorDialog, setErrorDialog] = useState<{
    renderId: string;
    cutId: string;
    attempt: number;
  } | null>(null);
  const navigate = useNavigate();
  const [editing, setEditing] = useState<MixcutOrderOut | null>(null);
  const [confirming, setConfirming] = useState<'submit' | 'cancel' | null>(null);
  const [viewing, setViewing] = useState<{ cutId?: string } | null>(null);
  /* 待审成片按需加载：一单可能十几条、每条几十 MB，展开详情时不能全量拉成
     Blob；一次只挂一个播放器，切换/收起即卸载并释放。 */
  const [playingCutId, setPlayingCutId] = useState<string | null>(null);

  if (order.isLoading) {
    return <p className="py-16 text-center text-xs text-ink-mute">加载工单中…</p>;
  }
  if (order.isError || !order.data) {
    return (
      <ErrorState
        error={order.error}
        title="工单加载失败"
        onRetry={() => void order.refetch()}
        retrying={order.isFetching}
      />
    );
  }

  const data = order.data;
  const cuts = data.cuts ?? [];
  // 审片/成片详情要能核对「这条用了哪些原片、属于什么类别」：名称与类别都来自
  // 下单时冻结的 picks，引用被删除或移动后这里仍然读得到。
  const categoryName = new Map(
    (taxonomy.data?.categories ?? []).map((category) => [category.id, category.name]),
  );
  const approved = cuts.filter((cut) => cut.status === 'approved').length;
  const failed = cuts.filter((cut) => cut.status === 'failed').length;
  const busy = submit.isPending || cancel.isPending;
  const canReuse =
    canCreate &&
    subject?.id === data.ownerId &&
    ['completed', 'discarded', 'failed'].includes(data.status);

  const runConfirm = () => {
    if (!confirming) return;
    const mutation = confirming === 'submit' ? submit : cancel;
    mutation.mutate(data.id, {
      onSuccess: () => {
        toast(confirming === 'submit' ? '已提交生成' : '工单已取消');
        setConfirming(null);
      },
      onError: (error) => {
        toast(error instanceof Error ? error.message : '操作失败');
        setConfirming(null);
      },
    });
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={data.title}
        meta={`${orderStatusLabel(data.status)} · ${cuts.length} 条 · 已通过 ${approved}${failed ? ` · 失败 ${failed}` : ''}`}
        actions={
          <div className="flex flex-wrap gap-1.5">
            <Button onClick={onBack}>返回列表</Button>
            {data.status === 'draft' && (
              <>
                <Button onClick={() => setEditing(data)}>编辑</Button>
                <Button variant="primary" disabled={busy} onClick={() => setConfirming('submit')}>
                  开始生成
                </Button>
              </>
            )}
            {(data.status === 'draft' || data.status === 'rendering') && (
              <Button variant="ghost" disabled={busy} onClick={() => setConfirming('cancel')}>
                取消工单
              </Button>
            )}
            {canReview &&
              (data.status === 'pending_review' || data.status === 'completed') && (
                <Button
                  variant="primary"
                  onClick={() => navigate(`/mixcut/review?order=${data.id}`)}
                >
                  去审片
                </Button>
              )}
            {canReuse && (
              <Button onClick={() => navigate(`/mixcut/create?reuse=${data.id}`)}>
                同款再下单
              </Button>
            )}
            {approved > 0 && (
              <Button onClick={() => setViewing({})}>查看已入库成片</Button>
            )}
          </div>
        }
      />

      <CombinationOverview cuts={cuts} categoryName={categoryName} />

      <div className="grid gap-3 xl:grid-cols-2">
        {cuts.map((cut) => (
          <Panel key={cut.id} className="flex min-w-0 flex-col gap-2">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-ink">第 {cut.index + 1} 条</span>
              <div className="flex items-center gap-1.5">
                <span className="text-meta text-ink-mute">
                  {cut.render ? `第 ${cut.render.attempt} 次生成` : ''}
                </span>
                <Chip tone={cut.status === 'failed' ? 'danger' : 'default'}>
                  {cutStatusLabel(cut.status)}
                </Chip>
              </div>
            </div>
            <p className="min-w-0 truncate text-meta text-ink-mute">
              {(cut.picks ?? [])
                .map(
                  (pick) =>
                    `${pick.name}（${
                      categoryName.get(pick.categoryId) ?? '未分类'
                    }）`,
                )
                .join(' / ') || '尚未选材'}
            </p>
            {cut.render && cut.render.status !== 'succeeded' && (
              <div className="h-1 overflow-hidden rounded-full bg-line-soft">
                <div
                  className="h-full bg-primary transition-all"
                  style={{ width: `${Math.max(3, cut.render.progress)}%` }}
                />
              </div>
            )}
            {cut.render?.status === 'failed' && (
              <div className="flex items-center justify-between gap-2">
                <p className="min-w-0 truncate text-meta text-danger" title={cut.render.error}>
                  {cut.render.error}
                </p>
                <div className="flex shrink-0 gap-1.5">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      setErrorDialog({
                        renderId: cut.render!.id,
                        cutId: cut.id,
                        attempt: cut.render!.attempt,
                      })
                    }
                  >
                    查看错误日志
                  </Button>
                  {data.ownerId === subject?.id && (
                    <Button
                      size="sm"
                      loading={retry.isPending && retry.variables === cut.id}
                      onClick={() =>
                        retry.mutate(cut.id, {
                          onSuccess: () => toast('已重新排队'),
                          onError: (error) =>
                            toast(error instanceof Error ? error.message : '重试失败'),
                        })
                      }
                    >
                      重试
                    </Button>
                  )}
                </div>
              </div>
            )}
            {cut.status === 'approved' && cut.render?.libraryAssetId && (
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate text-meta text-ink-mute">
                  成片：{data.title}-第{cut.index + 1}条
                </span>
                <Button size="sm" onClick={() => setViewing({ cutId: cut.id })}>
                  查看成片
                </Button>
              </div>
            )}
            {cut.status === 'discarded' && cut.reviewReason && (
              <p className="text-meta text-danger">驳回原因：{cut.reviewReason}</p>
            )}
            {cut.status === 'pending_review' &&
              cut.render?.videoUrl &&
              (playingCutId === cut.id ? (
                <div>
                  <RenderVideo render={cut.render} autoPlay />
                  <div className="flex justify-end">
                    <Button size="sm" variant="ghost" onClick={() => setPlayingCutId(null)}>
                      收起视频
                    </Button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => setPlayingCutId(cut.id)}
                  aria-label={`播放第 ${cut.index + 1} 条成片`}
                  className="mt-1.5 flex aspect-video w-full flex-col items-center justify-center gap-1.5 rounded-md bg-panel-soft text-meta text-ink-soft transition-colors hover:bg-panel hover:text-ink"
                >
                  <Play size={22} className="text-ink-mute" />
                  <span>
                    点击播放
                    {cut.render.durationSec != null
                      ? ` · ${formatSeconds(cut.render.durationSec)}`
                      : ''}
                  </span>
                </button>
              ))}
          </Panel>
        ))}
      </div>

      {data.submittedAt && (
        <p className="text-meta text-ink-mute">
          提交于 {formatDateTime(data.submittedAt)}
          {data.finishedAt ? ` · 完成于 ${formatDateTime(data.finishedAt)}` : ''}
        </p>
      )}

      <ApprovedCutsDialog
        open={viewing !== null}
        orderId={data.id}
        orderTitle={data.title}
        cuts={cuts}
        initialCutId={viewing?.cutId}
        onClose={() => setViewing(null)}
      />

      <EditDraftModal
        open={!!editing}
        order={editing}
        categories={taxonomy.data?.categories ?? []}
        tags={taxonomy.data?.tags ?? []}
        onClose={() => setEditing(null)}
      />

      <ConfirmDialog
        open={!!confirming}
        title={confirming === 'cancel' ? '取消这张工单？' : '开始生成这张工单？'}
        description={
          confirming === 'cancel'
            ? '临时成片会被删除，已经完成的动作不会回滚。'
            : '提交后会排队渲染，期间可以取消。'
        }
        details={[{ label: '工单', value: data.title }]}
        notice={confirming === 'submit' ? '渲染会占用后台队列和临时存储。' : undefined}
        confirmTone={confirming === 'cancel' ? 'danger' : 'primary'}
        busy={busy}
        onCancel={() => setConfirming(null)}
        onConfirm={runConfirm}
      />

      <RenderErrorDialog
        open={!!errorDialog}
        renderId={errorDialog?.renderId ?? null}
        canRetry={data.ownerId === subject?.id}
        retrying={!!errorDialog && retry.isPending && retry.variables === errorDialog.cutId}
        onRetry={() => {
          if (!errorDialog) return;
          retry.mutate(errorDialog.cutId, {
            onSuccess: () => {
              toast('已重新排队');
              setErrorDialog(null);
            },
            onError: (error) =>
              toast(error instanceof Error ? error.message : '重试失败'),
          });
        }}
        onClose={() => setErrorDialog(null)}
      />
    </div>
  );
}