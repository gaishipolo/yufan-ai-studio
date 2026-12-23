import { useEffect, useMemo, useRef, useState } from 'react';
import type {
  MixcutCategoryOut,
  MixcutFrameworkConfig,
  MixcutFrameworkOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import {
  useMixcutFrameworks,
  useMixcutLimits,
  useSaveMixcutFramework,
} from '@app/entities/mixcut/api/mixcut.queries';
import { useCan } from '@/shared/access/use-access';
import { formatDateTime } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import { Button, ConfirmDialog, Modal, Notice } from '@/shared/ui';
import { defaultFrameworkConfig } from '../model/defaults';
import { describeMixcutError } from '../model/errors';
import { SegmentEditor, type SegmentRangeRow } from './SegmentEditor';
import { MixcutLimitFields } from './MixcutLimitFields';
import { MixcutDedupeFields } from './MixcutDedupeFields';

interface FrameworkDrawerProps {
  open: boolean;
  initialId?: string | null;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
}


export function FrameworkDrawer({
  open,
  initialId,
  categories,
  tags,
  onClose,
}: FrameworkDrawerProps) {
  const canManageAll = useCan('mixcut:framework:manage:any');
  const [scope, setScope] = useState<'all' | 'mine'>('all');
  const list = useMixcutFrameworks(scope === 'mine');
  const save = useSaveMixcutFramework();
  // 只在抽屉打开时取：运维改值要尽快可见（hook 里 staleTime 0），加载中/失败按 null 处理
  const limits = useMixcutLimits({ enabled: open });
  const globalCutMaxDurationSec = limits.isError
    ? null
    : (limits.data?.cutMaxDurationSec ?? null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [config, setConfig] = useState<MixcutFrameworkConfig>(() => defaultFrameworkConfig(categories));
  const [confirmDelete, setConfirmDelete] = useState(false);
  const frameworks = useMemo(() => list.data ?? [], [list.data]);

  const load = (framework: MixcutFrameworkOut | null) => {
    if (framework) {
      setSelectedId(framework.id);
      setName(framework.name);
      setConfig(framework.config);
    } else {
      setSelectedId(null);
      setName('');
      setConfig(defaultFrameworkConfig(categories));
    }
  };

  // 每次「打开」只播种一次（按 initialId 区分）；列表在后保存后重取时不能把
  // 用户刚保存/正在编辑的表单重置回空。带 initialId 但列表尚未到达时先等数据。
  const seededRef = useRef<string | null>(null);
  useEffect(() => {
    if (!open) {
      seededRef.current = null;
      return;
    }
    const initial = initialId ? frameworks.find((item) => item.id === initialId) : null;
    if (initialId && !initial) return;
    const seedKey = initialId ?? '__blank__';
    if (seededRef.current === seedKey) return;
    seededRef.current = seedKey;
    setSelectedId(initial?.id ?? null);
    setName(initial?.name ?? '');
    setConfig(initial?.config ?? defaultFrameworkConfig(categories));
  }, [open, initialId, frameworks, categories]);

  const busy = save.create.isPending || save.update.isPending || save.remove.isPending;

  const persist = () => {
    if (!name.trim()) {
      toast('给框架起个名字');
      return;
    }
    if (config.segments.length === 0) {
      toast('至少保留一段');
      return;
    }
    if (selectedId) {
      save.update.mutate(
        { id: selectedId, body: { name: name.trim(), config } },
        {
          onSuccess: (framework) => {
            toast('框架已保存');
            load(framework);
          },
          onError: (error) => toast(describeMixcutError(error)),
        },
      );
      return;
    }
    save.create.mutate(
      { name: name.trim(), config },
      {
        onSuccess: (framework) => {
          toast('框架已创建');
          load(framework);
        },
        onError: (error) => toast(describeMixcutError(error)),
      },
    );
  };

  return (
    <Modal open={open} onClose={onClose} title="框架管理" width={980}>
      <div className="grid min-h-[420px] grid-cols-[220px_minmax(0,1fr)] gap-4 p-4.5">
        <aside className="flex flex-col gap-1.5 border-r border-line pr-3">
          {canManageAll && (
            <div className="flex gap-1">
              <Button
                size="sm"
                variant={scope === 'all' ? 'primary' : 'ghost'}
                onClick={() => {
                  setScope('all');
                  load(null);
                }}
              >
                全部
              </Button>
              <Button
                size="sm"
                variant={scope === 'mine' ? 'primary' : 'ghost'}
                onClick={() => {
                  setScope('mine');
                  load(null);
                }}
              >
                我的
              </Button>
            </div>
          )}
          <Button size="sm" variant="primary" onClick={() => load(null)}>
            新建框架
          </Button>
          {list.isError && (
            <Notice tone="error" title="框架加载失败">
              {list.error instanceof Error ? list.error.message : '请稍后重试。'}
              <div className="mt-2">
                <Button size="sm" onClick={() => void list.refetch()}>
                  重试
                </Button>
              </div>
            </Notice>
          )}
          {list.isLoading && frameworks.length === 0 && (
            <p className="px-2.5 py-2 text-meta text-ink-mute">正在读取框架…</p>
          )}
          {!list.isLoading && !list.isError && frameworks.length === 0 && (
            <p className="px-2.5 py-2 text-meta text-ink-mute">还没有框架</p>
          )}
          {frameworks.map((framework) => {
            const cap = framework.config.limits?.assetMaxUsesPerOrder ?? 0;
            return (
            <button
              key={framework.id}
              type="button"
              onClick={() => load(framework)}
              className={
                selectedId === framework.id
                  ? 'rounded-md bg-panel-soft px-2.5 py-2 text-left text-xs font-semibold text-ink'
                  : 'rounded-md px-2.5 py-2 text-left text-xs text-ink-soft hover:bg-panel-soft'
              }
            >
              <span className="block truncate">{framework.name}</span>
              <span className="mt-0.5 block text-meta text-ink-mute">
                {framework.config.segments.length} 段 · 上限 {cap > 0 ? cap : '不限'}
              </span>
              <span className="mt-0.5 block text-meta text-ink-mute">
                {framework.lastUsedAt
                  ? `最近使用 ${formatDateTime(framework.lastUsedAt)}`
                  : '尚未使用'}
              </span>
            </button>
            );
          })}
        </aside>

        <section className="flex min-w-0 flex-col gap-3">
          <label className="flex flex-col gap-1 text-xs text-ink-soft">
            名称
            <input
              value={name}
              maxLength={80}
              placeholder="例如：头灯号-日常迭代"
              onChange={(event) => setName(event.target.value)}
              className="h-8 rounded-md border border-line bg-panel px-2 text-xs text-ink outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
            />
          </label>
          <SegmentEditor
            segments={config.segments}
            categories={categories}
            tags={tags}
            onChange={(rows: SegmentRangeRow[]) =>
              setConfig({
                ...config,
                segments: rows.map(
                  ({
                    key,
                    categoryId,
                    tagIds,
                    clipDurationSec,
                    speed,
                    volume,
                    transition,
                    visualRequirement,
                  }) => ({
                    key,
                    categoryId,
                    tagIds,
                    ...(clipDurationSec == null ? {} : { clipDurationSec }),
                    ...(speed == null || speed === 1 ? {} : { speed }),
                    ...(volume == null || volume === 1 ? {} : { volume }),
                    ...(transition && transition !== 'none' ? { transition } : {}),
                    ...(visualRequirement ? { visualRequirement } : {}),
                  }),
                ),
              })
            }
          />
          {/* 上限是配方的一部分（段/类别/标签/上限）；工单页在运行参数里也能改。 */}
          <MixcutLimitFields
            context="framework"
            limits={config.limits}
            globalCutMaxDurationSec={globalCutMaxDurationSec}
            onChange={(next) => setConfig({ ...config, limits: next })}
          />
          <MixcutDedupeFields
            dedupe={config.dedupe}
            assetMaxUsesPerOrder={config.limits?.assetMaxUsesPerOrder ?? 0}
            context="framework"
            onChange={(dedupe) => setConfig({ ...config, dedupe })}
          />
          <div className="mt-auto flex items-center justify-between pt-3">
            <div>
              {selectedId && (
                <Button
                  variant="danger"
                  size="sm"
                  disabled={busy}
                  onClick={() => setConfirmDelete(true)}
                >
                  删除
                </Button>
              )}
            </div>
            <div className="flex gap-2">
              <Button onClick={onClose} disabled={busy}>
                关闭
              </Button>
              <Button variant="primary" loading={busy} onClick={persist}>
                保存框架
              </Button>
            </div>
          </div>
        </section>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title="删除这个框架？"
        description="已创建的工单保存了快照，不受影响；之后的工单不能再选择它。"
        details={[{ label: '框架', value: name }]}
        confirmTone="danger"
        confirmLabel="删除"
        busy={save.remove.isPending}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() => {
          if (!selectedId) return;
          save.remove.mutate(selectedId, {
            onSuccess: () => {
              toast('框架已删除');
              setConfirmDelete(false);
              load(null);
            },
            onError: (error) => {
              toast(describeMixcutError(error));
              setConfirmDelete(false);
            },
          });
        }}
      />
    </Modal>
  );
}