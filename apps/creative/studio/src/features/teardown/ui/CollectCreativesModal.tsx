import { useMemo, useState } from 'react';
import { Button, CoverImage, Modal, Notice, SearchInput } from '@/shared/ui';
import { useCreativeItems } from '@app/entities/teardown/api/teardown.queries';
import { STATUS_META, formatClock } from '@app/entities/teardown/model/format';

export function CollectCreativesModal({
  open,
  onClose,
  title,
  targetLabel,
  mode,
  busy,
  onConfirm,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  targetLabel: string;
  mode: 'product' | 'competitor';
  busy: boolean;
  onConfirm: (creativeIds: string[], overrideCount: number) => void;
}) {
  const itemsQ = useCreativeItems();
  const [keyword, setKeyword] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const items = useMemo(() => itemsQ.data ?? [], [itemsQ.data]);
  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return items.filter((i) => !kw || i.title.toLowerCase().includes(kw) || (i.authorName + i.competitorName).toLowerCase().includes(kw));
  }, [items, keyword]);

  const allSelected = filtered.length > 0 && filtered.every((i) => selected.has(i.id));
  const selectedItems = items.filter((i) => selected.has(i.id));
  const overrideCount = selectedItems.filter((i) =>
    mode === 'product' ? Boolean(i.productId) : i.ownershipKind !== '' || Boolean(i.competitorId),
  ).length;

  const close = () => {
    setSelected(new Set());
    setKeyword('');
    onClose();
  };

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    setSelected((prev) => {
      if (allSelected) {
        const next = new Set(prev);
        filtered.forEach((i) => next.delete(i.id));
        return next;
      }
      const next = new Set(prev);
      filtered.forEach((i) => next.add(i.id));
      return next;
    });
  };

  return (
    <Modal open={open} onClose={close} title={title} width={720}>
      <div className="flex flex-col gap-3 p-4.5">
        <div className="flex flex-wrap items-center gap-2">
          <SearchInput
            aria-label="搜索创意视频"
            placeholder="搜索标题、作者或归属"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            wrapperClassName="flex-1 min-w-48"
          />
          <label className="flex items-center gap-1.5 text-xs text-ink-soft">
            <input type="checkbox" className="h-3.5 w-3.5 accent-cta" checked={allSelected} onChange={toggleAll} />
            全选当前 {filtered.length} 条
          </label>
        </div>

        {overrideCount > 0 && (
          <Notice tone="warning">已选中有 {overrideCount} 条已有{模式词(mode)}，确认后将覆盖原值。</Notice>
        )}

        <div className="max-h-80 overflow-y-auto rounded-lg border border-line">
          {itemsQ.isLoading ? (
            <p className="px-3 py-6 text-center text-meta text-ink-mute">加载中…</p>
          ) : filtered.length === 0 ? (
            <p className="px-3 py-6 text-center text-meta text-ink-mute">没有匹配的创意视频</p>
          ) : (
            filtered.map((item) => {
              const meta = STATUS_META[item.status];
              const on = selected.has(item.id);
              return (
                <label
                  key={item.id}
                  className="flex cursor-pointer items-center gap-2.5 border-b border-line-soft px-3 py-2 last:border-b-0 hover:bg-panel-soft/60"
                >
                  <input
                    type="checkbox"
                    className="h-3.5 w-3.5 shrink-0 accent-cta"
                    checked={on}
                    onChange={() => toggle(item.id)}
                    aria-label={'选择 ' + item.title}
                  />
                  <CoverImage seed={item.coverSeed} className="h-10 w-8 shrink-0 rounded-md" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs text-ink">{item.title}</p>
                    <p className="mt-0.5 text-meta text-ink-mute">
                      {formatClock(item.durationSec)} · {item.sourceLabel} · 归属 {item.competitorName}
                    </p>
                  </div>
                  <span className={meta.text + ' shrink-0 text-meta'}>{meta.label}</span>
                </label>
              );
            })
          )}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-line-soft pt-3">
          <span className="text-meta text-ink-mute">
            已选 {selected.size} 条 · 目标：<span className="text-ink-soft">{targetLabel}</span>
          </span>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={close}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={busy}
              disabled={selected.size === 0}
              onClick={() => onConfirm([...selected], overrideCount)}
            >
              {overrideCount > 0 ? '覆盖并收录（' + selected.size + '）' : '收录（' + selected.size + '）'}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

function 模式词(mode: 'product' | 'competitor'): string {
  return mode === 'product' ? '产品' : '归属';
}
