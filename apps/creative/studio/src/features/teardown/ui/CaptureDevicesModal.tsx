import { useEffect, useState } from 'react';
import { Plug, ShieldCheck, Trash2 } from 'lucide-react';
import { Button, ConfirmDialog, Modal, Skeleton } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useApproveCaptureRequest,
  useCaptureDevices,
  useCaptureRequest,
  useRejectCaptureRequest,
  useRevokeCaptureDevice,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type { CaptureDeviceView } from '@app/entities/teardown/model/types';

const REQUEST_STATUS_TEXT: Record<string, string> = {
  pending: '等待允许',
  approved: '已允许',
  revoked: '已拒绝',
  expired: '已过期',
};

function DeviceFingerprint({ value }: { value: string }) {
  return (
    <code
      className="block break-all font-mono text-meta leading-relaxed text-ink-mute"
      title={value}
    >
      {value}
    </code>
  );
}

export function CaptureDevicesModal({
  open,
  onClose,
  requestId,
}: {
  open: boolean;
  onClose: () => void;
  /** 扩展打开的配对申请 id（?captureRequest=...） */
  requestId?: string | null;
}) {
  const devicesQ = useCaptureDevices(open);
  const requestQ = useCaptureRequest(open ? requestId ?? null : null);
  const approve = useApproveCaptureRequest();
  const reject = useRejectCaptureRequest();
  const revoke = useRevokeCaptureDevice();
  const [revokeTarget, setRevokeTarget] = useState<CaptureDeviceView | null>(null);
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    if (open) {
      setActionError('');
      return;
    }
    setRevokeTarget(null);
  }, [open, requestId]);

  const request = requestQ.data;
  const devices = devicesQ.data ?? [];
  const busyRequest = approve.isPending || reject.isPending;

  const approveRequest = () => {
    if (!requestId) return;
    setActionError('');
    approve.mutate(requestId, {
      onSuccess: () => toast('已允许这台采集设备', 'success'),
      onError: (err) => {
        const message = err instanceof Error && err.message ? err.message : '允许设备失败';
        setActionError(message);
        toast(message, 'error');
      },
    });
  };

  const rejectRequest = () => {
    if (!requestId) return;
    setActionError('');
    reject.mutate(requestId, {
      onSuccess: () => toast('已拒绝这台采集设备的申请', 'success'),
      onError: (err) => {
        const message = err instanceof Error && err.message ? err.message : '拒绝设备失败';
        setActionError(message);
        toast(message, 'error');
      },
    });
  };

  const revokeDevice = () => {
    if (!revokeTarget) return;
    revoke.mutate(revokeTarget.id, {
      onSuccess: () => {
        toast('已撤销这台采集设备', 'success');
        setRevokeTarget(null);
      },
      onError: (err) => {
        const message = err instanceof Error && err.message ? err.message : '撤销设备失败';
        toast(message, 'error');
      },
    });
  };

  const pendingRequest = request && request.status === 'pending';

  return (
    <>
      <Modal open={open} onClose={onClose} title="采集设备" width={680}>
        <div className="flex max-h-[76vh] flex-col gap-4 overflow-y-auto p-4.5">
          <p className="text-xs leading-relaxed text-ink-soft">
            浏览器扩展「创意采集助手」把抖音、罗盘、千川、巨量创意页面里选中的视频送到创意库。
            浏览器登录态不会离开你的电脑；每台设备需要在这里允许一次，可随时撤销。
          </p>

          {requestId && (
            <section className="rounded-card border border-primary/30 bg-primary-soft/40 p-3.5">
              <div className="flex items-center gap-2 text-xs font-medium text-ink">
                <ShieldCheck size={14} className="text-primary" />
                配对申请
              </div>
              {requestQ.isLoading ? (
                <div className="mt-2 space-y-1.5">
                  <Skeleton className="h-3.5 w-40" />
                  <Skeleton className="h-3.5 w-72" />
                </div>
              ) : requestQ.isError ? (
                <p className="mt-2 text-xs text-warn-deep">找不到这条配对申请，可能已过期，请在扩展里重新发起连接。</p>
              ) : request ? (
                <div className="mt-2 space-y-1.5 text-xs text-ink-soft">
                  <p>
                    设备 <span className="font-medium text-ink">{request.name || '未命名设备'}</span>
                    {request.browser ? <span className="text-ink-mute"> · {request.browser}</span> : null}
                    <span className="ml-2 rounded-full bg-panel px-2 py-0.5 text-meta text-ink-mute">
                      {REQUEST_STATUS_TEXT[request.status] ?? request.status}
                    </span>
                  </p>
                  <div>
                    <span className="text-ink-mute">设备指纹：</span>
                    <DeviceFingerprint value={request.fingerprint} />
                  </div>
                  {request.expiresAt && pendingRequest && (
                    <p className="text-meta text-ink-mute">申请有效期至 {formatDateTime(request.expiresAt)}</p>
                  )}
                  {pendingRequest && (
                    <div className="flex flex-wrap items-center gap-2 pt-1.5">
                      <Button size="sm" variant="primary" loading={approve.isPending} disabled={busyRequest} onClick={approveRequest}>
                        允许这台设备
                      </Button>
                      <Button size="sm" variant="ghost" loading={reject.isPending} disabled={busyRequest} onClick={rejectRequest}>
                        拒绝
                      </Button>
                    </div>
                  )}
                  {actionError && <p className="text-meta text-warn-deep">{actionError}</p>}
                  {!pendingRequest && request.status === 'approved' && (
                    <p className="text-meta text-ink-mute">这台设备已允许，可以回到扩展继续采集。</p>
                  )}
                  {!pendingRequest && request.status !== 'approved' && (
                    <p className="text-meta text-ink-mute">这条申请已失效，请在扩展里重新发起连接。</p>
                  )}
                </div>
              ) : null}
            </section>
          )}

          <section>
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-medium text-ink">已配对设备</h3>
              <span className="text-meta text-ink-mute">{devices.length} 台</span>
            </div>
            {devicesQ.isLoading ? (
              <div className="mt-2 space-y-2">
                <Skeleton className="h-12 w-full" />
                <Skeleton className="h-12 w-full" />
              </div>
            ) : devicesQ.isError ? (
              <p className="mt-2 text-xs text-warn-deep">设备列表加载失败，请稍后再试。</p>
            ) : devices.length === 0 ? (
              <p className="mt-2 rounded-card border border-dashed border-line bg-panel-soft/40 p-3 text-xs text-ink-mute">
                还没有已配对的采集设备。安装扩展后点「连接设备」，再回到这里允许。
              </p>
            ) : (
              <ul className="mt-2 space-y-2">
                {devices.map((device) => (
                  <li key={device.id} className="rounded-card border border-line bg-panel p-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5 text-xs">
                          <Plug size={13} className="text-ink-mute" />
                          <span className="font-medium text-ink">{device.name || '未命名设备'}</span>
                          {device.browser && <span className="text-meta text-ink-mute">{device.browser}</span>}
                          <span
                            className={
                              device.status === 'approved'
                                ? 'rounded-full bg-primary-soft px-2 py-0.5 text-meta text-primary-deep'
                                : 'rounded-full bg-panel-soft px-2 py-0.5 text-meta text-ink-mute'
                            }
                          >
                            {device.status === 'approved' ? '已授权' : '已撤销'}
                          </span>
                        </div>
                        <div className="mt-1.5">
                          <span className="text-meta text-ink-mute">指纹：</span>
                          <DeviceFingerprint value={device.fingerprint} />
                        </div>
                        <p className="mt-1 text-meta text-ink-mute">
                          {device.approvedAt ? '授权 ' + formatDateTime(device.approvedAt) : ''}
                          {device.approvedAt && device.lastUsedAt ? ' · ' : ''}
                          {device.lastUsedAt ? '最近使用 ' + formatDateTime(device.lastUsedAt) : ''}
                        </p>
                      </div>
                      {device.status === 'approved' && (
                        <Button
                          size="sm"
                          variant="ghost"
                          icon={<Trash2 size={13} />}
                          onClick={() => setRevokeTarget(device)}
                        >
                          撤销
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <div className="flex justify-end">
            <Button size="sm" variant="ghost" onClick={onClose}>
              关闭
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(revokeTarget)}
        title="撤销这台采集设备？"
        description="撤销后这台设备无法再向创意库采集视频；已经入库的条目不受影响。"
        details={
          revokeTarget
            ? [
                { label: '设备', value: revokeTarget.name || '未命名设备' },
                { label: '浏览器', value: revokeTarget.browser || '未知' },
              ]
            : undefined
        }
        confirmLabel="撤销"
        confirmTone="danger"
        busy={revoke.isPending}
        onCancel={() => setRevokeTarget(null)}
        onConfirm={revokeDevice}
      />
    </>
  );
}
