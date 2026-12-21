import { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { Button, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useLanAddress } from '@app/entities/teardown/api/teardown.queries';

export function QrAddressModal({
  open,
  onClose,
  title,
  path,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  path: string;
}) {
  const { data, isError, refetch } = useLanAddress(path, open);
  const [qr, setQr] = useState('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open || !data?.url) return;
    let alive = true;
    QRCode.toDataURL(data.url, { margin: 1, width: 240 })
      .then((url) => {
        if (alive) setQr(url);
      })
      .catch(() => {
        if (alive) setQr('');
      });
    return () => {
      alive = false;
    };
  }, [open, data?.url]);

  const copy = async () => {
    if (!data?.url) return;
    try {
      await navigator.clipboard.writeText(data.url);
      setCopied(true);
      toast('链接已复制', 'success');
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      toast('复制失败，请手动选择链接复制', 'error');
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={title} width={440}>
      <div className="p-4.5">
      {isError ? (
        <Notice tone="error" title="地址获取失败">
          请稍后重试。
          <Button size="sm" className="ml-2" onClick={() => void refetch()}>
            重试
          </Button>
        </Notice>
      ) : (
        <div className="flex flex-col items-center gap-3">
          <div className="flex h-52 w-52 items-center justify-center rounded-xl border border-line bg-panel-soft p-2">
            {qr ? (
              <img src={qr} alt={title + '二维码'} className="h-full w-full object-contain" />
            ) : (
              <span className="text-meta text-ink-mute">生成二维码中…</span>
            )}
          </div>
          <div className="w-full rounded-lg border border-line bg-panel-soft px-3 py-2 font-mono text-meta text-ink-soft break-all">
            {data?.url ?? '获取地址中…'}
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={() => void copy()} disabled={!data?.url}>
              {copied ? '已复制' : '复制链接'}
            </Button>
            <Button size="sm" variant="ghost" onClick={onClose}>
              关闭
            </Button>
          </div>
        </div>
      )}
      </div>
    </Modal>
  );
}
