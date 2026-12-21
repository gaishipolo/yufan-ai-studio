import { useState } from 'react';
import { Swords } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  FormField,
  Modal,
  Notice,
  PageHeader,
  Panel,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import {
  useCollectCompetitor,
  useCompetitors,
  useCreateCompetitor,
  useToggleCompetitor,
  useUpdateCompetitor,
} from '@app/entities/teardown/api/teardown.queries';
import type { Competitor } from '@app/entities/teardown/model/types';
import { useCan } from '@/shared/access';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { CollectCreativesModal } from '@app/features/teardown/ui/CollectCreativesModal';

interface CompetitorWithCount extends Competitor {
  creativeCount: number;
  reportCount: number;
}

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

export default function CompetitorsPage() {
  const canManage = useCan('teardown:manage');
  const competitorsQ = useCompetitors();
  const create = useCreateCompetitor();
  const update = useUpdateCompetitor();
  const toggle = useToggleCompetitor();
  const collect = useCollectCompetitor();

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<CompetitorWithCount | null>(null);
  const [name, setName] = useState('');
  const [shopAccount, setShopAccount] = useState('');
  const [douyinUrl, setDouyinUrl] = useState('');
  const [note, setNote] = useState('');
  const [formError, setFormError] = useState('');
  const [collectTarget, setCollectTarget] = useState<CompetitorWithCount | null>(null);

  const list = competitorsQ.data ?? [];

  const openCreate = () => {
    setEditing(null);
    setName('');
    setShopAccount('');
    setDouyinUrl('');
    setNote('');
    setFormError('');
    setFormOpen(true);
  };
  const openEdit = (c: CompetitorWithCount) => {
    setEditing(c);
    setName(c.name);
    setShopAccount(c.shopAccount);
    setDouyinUrl(c.douyinUrl);
    setNote(c.note);
    setFormError('');
    setFormOpen(true);
  };

  const submit = () => {
    setFormError('');
    if (!name.trim()) {
      setFormError('请填写竞品名称');
      return;
    }
    if (editing) {
      update.mutate(
        { id: editing.id, name: name.trim(), shopAccount: shopAccount.trim(), douyinUrl: douyinUrl.trim(), note: note.trim() },
        {
          onSuccess: () => {
            toast('竞品已更新', 'success');
            setFormOpen(false);
          },
          onError: (e) => setFormError(e instanceof Error ? e.message : '保存失败'),
        },
      );
    } else {
      create.mutate(
        { name: name.trim(), shopAccount: shopAccount.trim(), douyinUrl: douyinUrl.trim(), note: note.trim() },
        {
          onSuccess: () => {
            toast('竞品已添加', 'success');
            setFormOpen(false);
          },
          onError: (e) => setFormError(e instanceof Error ? e.message : '保存失败'),
        },
      );
    }
  };

  return (
    <TeardownShell>
      <PageHeader
        title="竞品"
        meta={<span>独立维护，全产品通用</span>}
        actions={
          canManage ? (
            <Button variant="primary" icon={<Swords size={14} />} onClick={openCreate}>
              加竞品
            </Button>
          ) : undefined
        }
      />

      <Panel className="overflow-hidden p-0">
        {competitorsQ.isLoading ? (
          <div className="flex flex-col gap-2.5 p-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : competitorsQ.isError ? (
          <ErrorState title="竞品加载失败" error={competitorsQ.error} onRetry={() => void competitorsQ.refetch()} />
        ) : list.length === 0 ? (
          <EmptyState
            icon={<Swords size={26} />}
            title="还没有竞品"
            action={canManage ? <Button variant="primary" onClick={openCreate}>加竞品</Button> : undefined}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] border-collapse text-left">
              <thead>
                <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                  <th className="px-4 py-2.5 font-medium">竞品 / 状态</th>
                  <th className="px-3 py-2.5 font-medium">店铺 / 账号</th>
                  <th className="px-3 py-2.5 font-medium">抖音主页</th>
                  <th className="px-3 py-2.5 font-medium">备注</th>
                  <th className="w-20 px-3 py-2.5 font-medium">拆解</th>
                  <th className="w-[250px] px-3 py-2.5 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {list.map((c) => {
                  const archived = c.status === 'archived';
                  return (
                    <tr
                      key={c.id}
                      className={cn('border-b border-line-soft align-top last:border-b-0 hover:bg-panel-soft/40', archived && 'opacity-65')}
                    >
                      <td className="px-4 py-3">
                        <p className="text-xs font-medium text-ink">{c.name}</p>
                        <div className="mt-1">
                          <Chip tone={archived ? 'default' : 'ok'}>{archived ? '已归档' : '使用中'}</Chip>
                        </div>
                      </td>
                      <td className="px-3 py-3 text-xs text-ink-soft">{c.shopAccount || <span className="text-ink-mute">—</span>}</td>
                      <td className="px-3 py-3 text-xs">
                        {c.douyinUrl ? (
                          <a
                            href={c.douyinUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="text-primary-deep underline underline-offset-2 break-all"
                          >
                            {c.douyinUrl.replace(/^https?:\/\//, '').slice(0, 28)}
                          </a>
                        ) : (
                          <span className="text-ink-mute">—</span>
                        )}
                      </td>
                      <td className="max-w-[240px] px-3 py-3 text-meta leading-relaxed text-ink-soft">{c.note || <span className="text-ink-mute">—</span>}</td>
                      <td className="px-3 py-3 text-xs text-ink-soft">
                        <span className="font-mono tabular-nums">{c.reportCount}</span> 条
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {canManage && (
                            <>
                              <Button
                                size="sm"
                                disabled={archived}
                                title={archived ? '已归档竞品不能收录创意' : undefined}
                                onClick={() => setCollectTarget(c)}
                              >
                                收录创意
                              </Button>
                              <Button size="sm" variant="ghost" onClick={() => openEdit(c)}>
                                改
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                loading={toggle.isPending}
                                onClick={() =>
                                  toggle.mutate(c.id, {
                                    onSuccess: (res) => toast(res.status === 'archived' ? '已归档「' + res.name + '」' : '已恢复「' + res.name + '」', 'success'),
                                    onError: (e) => toast(e instanceof Error ? e.message : '操作失败', 'error'),
                                  })
                                }
                              >
                                {archived ? '恢复' : '归档'}
                              </Button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Modal open={formOpen} onClose={() => setFormOpen(false)} title={editing ? '编辑竞品' : '加竞品'} width={520}>
        <div className="flex flex-col gap-3 p-4.5">
          <FormField label="竞品名称" htmlFor="comp-name" required>
            <TextInput id="comp-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：奥克斯" maxLength={30} />
          </FormField>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField label="店铺 / 账号" htmlFor="comp-shop">
              <TextInput id="comp-shop" value={shopAccount} onChange={(e) => setShopAccount(e.target.value)} placeholder="选填" maxLength={60} />
            </FormField>
            <FormField label="抖音主页" htmlFor="comp-url">
              <TextInput id="comp-url" value={douyinUrl} onChange={(e) => setDouyinUrl(e.target.value)} placeholder="https://www.douyin.com/…" maxLength={200} />
            </FormField>
          </div>
          <FormField label="备注" htmlFor="comp-note">
            <textarea
              id="comp-note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="选填"
              rows={3}
              maxLength={200}
              className={inputCls}
            />
          </FormField>
          {formError && <Notice tone="error">{formError}</Notice>}
          <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
            <Button size="sm" variant="ghost" onClick={() => setFormOpen(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" loading={create.isPending || update.isPending} onClick={submit}>
              保存
            </Button>
          </div>
        </div>
      </Modal>

      <CollectCreativesModal
        open={Boolean(collectTarget)}
        onClose={() => setCollectTarget(null)}
        title={'收录创意 · ' + (collectTarget?.name ?? '')}
        targetLabel={'归属竞品：' + (collectTarget?.name ?? '')}
        mode="competitor"
        busy={collect.isPending}
        onConfirm={(ids) => {
          if (!collectTarget) return;
          collect.mutate(
            { id: collectTarget.id, creativeIds: ids },
            {
              onSuccess: (res) => {
                toast('已收录 ' + res.updated + ' 条创意，归属设为「' + collectTarget.name + '」', 'success');
                setCollectTarget(null);
              },
              onError: (e) => toast(e instanceof Error ? e.message : '收录失败', 'error'),
            },
          );
        }}
      />
    </TeardownShell>
  );
}
