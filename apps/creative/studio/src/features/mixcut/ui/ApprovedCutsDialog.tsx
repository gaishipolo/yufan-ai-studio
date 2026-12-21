import { useEffect, useState } from 'react';
import type { MixcutCutOut } from '@/shared/api/schema';
import { useMixcutOrder } from '@app/entities/mixcut/api/task';
import { Button, ErrorState, Modal } from '@/shared/ui';
import { RenderVideo } from './RenderVideo';

interface ApprovedCutsDialogProps {
  open: boolean;
  onClose: () => void;
  orderId: string;
  orderTitle?: string;
  /** 调用方已有工单详情时直接传入；省略则弹窗按 orderId 自己拉详情。 */
  cuts?: MixcutCutOut[];
  /** 打开时聚焦某条成片（例如从某条 cut 的「查看成片」进入）。 */
  initialCutId?: string;
}

/**
 * 在当前页弹窗看成片：只列已通过（已入库）的切条。
 * 播放走混剪域通道，权限跟任务可见性走，不要求资产库的读取权限。
 */
export function ApprovedCutsDialog({
  open,
  onClose,
  orderId,
  orderTitle,
  cuts,
  initialCutId,
}: ApprovedCutsDialogProps) {
  // 调用方已给 cuts 时不再发请求；弹窗关闭时也不请求。
  const orderQuery = useMixcutOrder(open && !cuts ? orderId : null);
  const allCuts = cuts ?? orderQuery.data?.cuts ?? [];
  const approved = allCuts.filter((cut) => cut.status === 'approved');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  useEffect(() => {
    if (open) setSelectedId(initialCutId ?? null);
  }, [open, initialCutId, orderId]);

  const activeCut = approved.find((cut) => cut.id === selectedId) ?? approved[0] ?? null;
  const loading = open && !cuts && orderQuery.isPending;
  const failed = open && !cuts && orderQuery.isError;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={orderTitle ? `查看成片 · ${orderTitle}` : '查看成片'}
      width={860}
    >
      {/* 固定最小高度：加载→视频切换时弹窗不跳动 */}
      <div className="flex min-h-[320px] flex-col gap-3 p-4.5">
        {loading ? (
          <p role="status" className="py-12 text-center text-xs text-ink-mute">
            正在加载成片…
          </p>
        ) : failed ? (
          <ErrorState
            title="成片信息加载失败"
            error={orderQuery.error}
            retrying={orderQuery.isFetching}
            onRetry={() => void orderQuery.refetch()}
          />
        ) : approved.length === 0 ? (
          <p className="py-12 text-center text-xs text-ink-mute">
            这张工单还没有已通过的成片
          </p>
        ) : (
          <>
            {approved.length > 1 ? (
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="选择成片">
                {approved.map((cut) => (
                  <Button
                    key={cut.id}
                    size="sm"
                    variant={cut.id === activeCut?.id ? 'primary' : 'secondary'}
                    aria-pressed={cut.id === activeCut?.id}
                    onClick={() => setSelectedId(cut.id)}
                  >
                    第 {cut.index + 1} 条
                  </Button>
                ))}
              </div>
            ) : activeCut ? (
              <p className="text-xs text-ink-mute">第 {activeCut.index + 1} 条成片</p>
            ) : null}
            {activeCut && <RenderVideo key={activeCut.id} cutId={activeCut.id} />}
          </>
        )}
      </div>
    </Modal>
  );
}
