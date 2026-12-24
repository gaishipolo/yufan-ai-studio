import { useState } from 'react';
import { Copy } from 'lucide-react';
import { Button, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useCreateShareLink,
  useRevokeShareLink,
  useShareLinks,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type { CreativeItemView, ShareLinkView } from '@app/entities/teardown/model/types';

const EXPIRY_OPTIONS = [
  { value: '0', label: '永不过期' },
  { value: '1', label: '1 小时' },
  { value: '24', label: '24 小时' },
  { value: '168', label: '7 天' },
  { value: '720', label: '30 天' },
];

type ShareScope = 'all' | 'items';

function linkStatus(link: ShareLinkView): string {
  if (link.revokedAt) return '已撤销';
  if (link.expired) return '已过期';
  return '有效';
}

function scopeLabel(link: ShareLinkView): string {
  return link.scopeType === 'items' ? '指定 ' + link.itemIds.length + ' 条素材' : '全部已拆解';
}

export interface ShareLinksModalProps {
  open: boolean;
  onClose: () => void;
  selectedItems: CreativeItemView[];
  canManage: boolean;
}

/** 分享与邀请：创建只读/可写链接（指定素材或全部已拆解），查看与撤销。 */
export function ShareLinksModal({ open, onClose, selectedItems, canManage }: ShareLinksModalProps) {
  const linksQ = useShareLinks(open);
  const create = useCreateShareLink();
  const revoke = useRevokeShareLink();
  const [scopeType, setScopeType] = useState<ShareScope>(selectedItems.length > 0 ? 'items' : 'all');
  const [writable, setWritable] = useState(false);
  const [expiresHours, setExpiresHours] = useState('24');
  const [label, setLabel] = useState('');
  const [created, setCreated] = useState<ShareLinkView | null>(null);
  const [error, setError] = useState('');

  const links = linksQ.data ?? [];
  const fullUrl = created?.accessUrl
    ? new URL(created.accessUrl, window.location.origin).toString()
    : '';

  const submit = () => {
    setError('');
    if (scopeType === 'items' && (selectedItems.length === 0 || selectedItems.length > 30)) {
      setError(selectedItems.length === 0 ? '当前没有选中的素材，可改为分享全部已拆解' : '一次最多分享 30 条素材');
      return;
    }
    create.mutate(
      {
        scopeType,
        itemIds: scopeType === 'items' ? selectedItems.map((i) => i.id) : [],
        writable,
        expiresInHours: Number(expiresHours) > 0 ? Number(expiresHours) : null,
        label: label.trim() || undefined,
      },
      {
        onSuccess: (data) => {
          setCreated(data);
          setLabel('');
          toast('分享链接已创建', 'success');
        },
        onError: (err) => {
          setError(err instanceof Error && err.message ? err.message : '创建分享链接失败');
        },
      },
    );
  };

  const copyUrl = () => {
    if (!fullUrl) return;
    if (!navigator.clipboard?.writeText) {
      toast('当前环境不支持自动复制，请手动复制', 'warning');
      return;
    }
    void navigator.clipboard.writeText(fullUrl).then(
      () => toast('已复制分享链接', 'success'),
      () => toast('复制失败，请手动复制', 'warning'),
    );
  };

  return (
    <Modal open={open} onClose={onClose} title="分享与邀请" width={640}>
      <div className="flex flex-col gap-3 p-4.5">
        {canManage ? (
          <div className="flex flex-col gap-3 rounded-lg border border-line-soft bg-panel-soft/40 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-ink-soft">分享范围</span>
              <Select
                aria-label="分享范围"
                value={scopeType}
                options={[
                  { value: 'all', label: '全部已拆解素材' },
                  { value: 'items', label: '指定素材（已选 ' + selectedItems.length + ' 条，最多 30 条）' },
                ]}
                onChange={(e) => setScopeType(e.target.value as ShareScope)}
                className="w-64"
              />
              <span className="text-xs text-ink-soft">有效期</span>
              <Select
                aria-label="分享有效期"
                value={expiresHours}
                options={EXPIRY_OPTIONS}
                onChange={(e) => setExpiresHours(e.target.value)}
                className="w-28"
              />
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-soft">
                <input
                  type="checkbox"
                  className="h-3.5 w-3.5 accent-cta"
                  checked={writable}
                  onChange={(e) => setWritable(e.target.checked)}
                />
                允许可写（修改范围内素材归类；默认只读）
              </label>
              <TextInput
                aria-label="分享备注"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="备注（选填，如：给运营看这几条）"
                className="min-w-[200px] flex-1"
                maxLength={120}
              />
              <Button size="sm" variant="primary" loading={create.isPending} onClick={submit}>
                创建分享链接
              </Button>
            </div>
            {error && <Notice tone="warning">{error}</Notice>}
          </div>
        ) : (
          <Notice tone="info">当前账号只能查看分享记录，需要拆解管理权限才能创建或撤销链接。</Notice>
        )}

        {created && (
          <div className="rounded-lg border border-primary-line bg-primary-soft/30 p-3">
            <p className="text-xs font-medium text-ink">已创建（链接只显示这一次，请现在复制）</p>
            <div className="mt-2 flex items-center gap-2">
              <TextInput
                aria-label="分享链接"
                readOnly
                value={fullUrl}
                className="min-w-0 flex-1"
              />
              <Button size="sm" icon={<Copy size={13} />} onClick={copyUrl}>
                复制
              </Button>
            </div>
            <p className="mt-1.5 text-meta text-ink-mute">
              {scopeLabel(created)} · {created.writable ? '可写' : '只读'} · 过期后或撤销后链接立即失效
            </p>
          </div>
        )}

        <div>
          <p className="mb-1.5 text-xs font-semibold text-ink-soft">已有分享链接</p>
          {linksQ.isLoading ? (
            <p className="text-meta text-ink-mute">加载中…</p>
          ) : links.length === 0 ? (
            <p className="text-meta text-ink-mute">还没有分享链接</p>
          ) : (
            <ul className="flex max-h-60 flex-col gap-1.5 overflow-y-auto">
              {links.map((link) => {
                const active = linkStatus(link) === '有效';
                return (
                  <li
                    key={link.id}
                    className="flex flex-wrap items-center gap-2 rounded-md border border-line-soft px-2.5 py-2 text-meta"
                  >
                    <span className="min-w-0 flex-1 truncate text-ink">
                      {link.label || '未命名分享'}
                    </span>
                    <span className="shrink-0 text-ink-soft">{scopeLabel(link)}</span>
                    <span className="shrink-0 text-ink-soft">{link.writable ? '可写' : '只读'}</span>
                    <span
                      className={
                        active ? 'shrink-0 text-ok' : 'shrink-0 text-ink-mute'
                      }
                    >
                      {linkStatus(link)}
                    </span>
                    <span className="shrink-0 font-mono tabular-nums text-ink-mute">
                      用过 {link.useCount} 次
                    </span>
                    {link.lastUsedAt && (
                      <span className="shrink-0 text-ink-mute">最近 {formatDateTime(link.lastUsedAt)}</span>
                    )}
                    {active && canManage && (
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={revoke.isPending}
                        onClick={() =>
                          revoke.mutate(link.id, {
                            onSuccess: () => toast('已撤销分享链接', 'success'),
                            onError: (err) =>
                              toast(
                                err instanceof Error && err.message ? err.message : '撤销失败，请稍后重试',
                                'error',
                              ),
                          })
                        }
                      >
                        撤销
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="flex justify-end border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </Modal>
  );
}
