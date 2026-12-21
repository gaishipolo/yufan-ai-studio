import { useRenderError } from '@app/entities/mixcut/api/task';
import { formatDateTime } from '@/shared/lib/format';
import { Button, ErrorState, Modal, Skeleton } from '@/shared/ui';

interface RenderErrorDialogProps {
  open: boolean;
  renderId: string | null;
  /** 仅 owner 可重试（无 retry:any）；非 owner 只读查看。 */
  canRetry: boolean;
  retrying?: boolean;
  onRetry?: () => void;
  onClose: () => void;
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-line-soft bg-panel-soft px-2.5 py-1.5">
      <div className="text-micro text-ink-mute">{label}</div>
      <div className="mt-0.5 truncate text-xs text-ink" title={value}>
        {value}
      </div>
    </div>
  );
}

/**
 * 渲染失败的结构化错误日志（stderr 只含后端受控的 4KB 脱敏尾巴，无命令）。
 *
 * 数据按需请求：弹窗关闭或没有 renderId 时不发请求。
 */
export function RenderErrorDialog({
  open,
  renderId,
  canRetry,
  retrying = false,
  onRetry,
  onClose,
}: RenderErrorDialogProps) {
  const query = useRenderError(renderId, open);
  const detail = query.data;

  return (
    <Modal open={open} onClose={onClose} title="渲染错误日志" width={640}>
      /* 固定最小高度：loading→数据时对话框不因内容高度突变而跳动 */
      <div className="flex min-h-[320px] flex-col gap-3 p-4.5">
        {query.isPending ? (
          <div className="flex flex-col gap-2" role="status" aria-label="正在读取错误日志">
            <span className="text-xs text-ink-mute">正在读取错误日志…</span>
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : query.isError ? (
          <ErrorState
            title="错误日志加载失败"
            error={query.error}
            retrying={query.isFetching}
            onRetry={() => void query.refetch()}
          />
        ) : detail ? (
          <>
            <div className="rounded-md border border-line-soft bg-panel-soft px-3 py-2 text-meta text-ink-mute">
              工单 {detail.orderId} · 片段 {detail.cutId} · 第 {detail.attempt} 次生成
              {detail.createdAt ? ` · ${formatDateTime(detail.createdAt)}` : ''}
            </div>

            <div className="grid grid-cols-2 gap-2">
              <Field label="错误码" value={detail.code || '未知错误'} />
              <Field label="阶段" value={detail.stage || 'render'} />
              <Field
                label="退出码"
                value={
                  detail.exitCode == null
                    ? '无（不是 ffmpeg 退出失败）'
                    : String(detail.exitCode)
                }
              />
              <Field label="提示" value={detail.message || '渲染失败'} />
            </div>

            <div>
              <p className="text-xs font-semibold text-ink">ffmpeg 日志（最后 4KB，已脱敏）</p>
              {detail.stderrTail ? (
                <pre className="mt-1 max-h-[240px] overflow-auto whitespace-pre-wrap break-words rounded-md border border-line-soft bg-panel-soft p-2 text-micro leading-[1.6] text-ink-soft">
                  {detail.stderrTail}
                </pre>
              ) : (
                <p className="mt-1 text-meta text-ink-mute">
                  本次错误没有可用的 ffmpeg 日志
                </p>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-line-soft pt-3">
              {canRetry ? (
                <Button
                  variant="primary"
                  loading={retrying}
                  disabled={retrying}
                  onClick={onRetry}
                >
                  重试这条
                </Button>
              ) : (
                <span className="mr-auto text-meta text-ink-mute">
                  仅创建人可重试
                </span>
              )}
            </div>
          </>
        ) : (
          <p className="py-8 text-center text-meta text-ink-mute">
            这条渲染没有错误详情。
          </p>
        )}
      </div>
    </Modal>
  );
}
