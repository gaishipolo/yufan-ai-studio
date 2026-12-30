import { useEffect, useMemo, useState } from 'react';
import { NotebookPen, Plus } from 'lucide-react';
import { Button, Chip, EmptyState, Modal, SearchInput, Skeleton } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useCreateCreativeScript,
  useCreativeScripts,
  useUpdateCreativeScript,
} from '@app/entities/teardown/api/teardown.queries';
import type { CreativeScriptReferenceIn } from '@/shared/api/schema';

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  pending_review: '待审',
  changes_requested: '需改',
  approved: '通过',
};

function refKey(r: CreativeScriptReferenceIn): string {
  return [r.reportId ?? '', r.kind ?? '', r.shotId ?? '', r.segmentIndex ?? 0].join('|');
}

/** 「引用到脚本」弹窗：选一条自己的脚本追加引用，或新建一条草稿带上引用（任务 04）。 */
export function QuoteToScriptModal({
  open,
  onClose,
  references,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  references: CreativeScriptReferenceIn[];
  onDone: (scriptId: string) => void;
}) {
  const [keyword, setKeyword] = useState('');
  const [picked, setPicked] = useState('');
  const [busy, setBusy] = useState(false);
  const listQ = useCreativeScripts(
    { scope: 'mine', q: keyword.trim(), sort: 'time', pageSize: 50 },
    open,
  );
  const create = useCreateCreativeScript();
  const update = useUpdateCreativeScript();
  const items = useMemo(() => listQ.data?.items ?? [], [listQ.data]);

  useEffect(() => {
    if (!open) {
      setKeyword('');
      setPicked('');
    }
  }, [open]);

  const pickedItem = items.find((it) => it.id === picked);

  const quoteIntoPicked = async () => {
    if (!pickedItem) return;
    const have = new Set((pickedItem.references ?? []).map(refKey));
    const fresh = references.filter((r) => !have.has(refKey(r)));
    setBusy(true);
    try {
      await update.mutateAsync({
        id: pickedItem.id,
        body: { references: [...(pickedItem.references ?? []), ...fresh] },
      });
      toast(
        fresh.length === references.length ? '已引用到脚本' : '已引用（重复的已跳过）',
        'success',
      );
      onDone(pickedItem.id);
    } catch (e) {
      toast(e instanceof Error ? e.message : '引用失败', 'error');
    } finally {
      setBusy(false);
    }
  };

  const quoteIntoNew = async () => {
    setBusy(true);
    try {
      const created = await create.mutateAsync({
        title: '',
        body: {
          shots: [{ index: 1, segment: '', durationSec: 5, speaker: '', voiceover: '', visualPrompt: '' }],
        },
        references,
      });
      toast('已新建脚本并引用', 'success');
      onDone(created.id);
    } catch (e) {
      toast(e instanceof Error ? e.message : '新建失败', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={`引用到脚本（${references.length} 处）`} width={640}>
      <div className="flex max-h-[72vh] flex-col gap-3 overflow-y-auto p-4.5">
        <div className="flex items-center gap-2">
          <SearchInput
            aria-label="搜索我的脚本"
            placeholder="搜我的脚本"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            wrapperClassName="min-w-44 flex-1"
          />
          <Button
            size="sm"
            variant="primary"
            icon={<Plus size={13} />}
            loading={busy}
            onClick={() => void quoteIntoNew()}
          >
            新建脚本并引用
          </Button>
        </div>

        {listQ.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : items.length === 0 ? (
          <EmptyState
            icon={<NotebookPen size={22} />}
            title="还没有自己的脚本"
            description="直接点「新建脚本并引用」开一条新草稿。"
          />
        ) : (
          <div className="flex flex-col gap-1">
            {items.map((it) => (
              <button
                key={it.id}
                type="button"
                onClick={() => setPicked(it.id)}
                className={
                  'flex items-center gap-2 rounded-lg border px-3 py-2 text-left text-xs transition-colors ' +
                  (picked === it.id
                    ? 'border-ink bg-panel-soft'
                    : 'border-line-soft hover:border-line')
                }
              >
                <span className="min-w-0 flex-1 truncate text-ink">{it.title || '未命名脚本'}</span>
                <Chip>{STATUS_LABEL[it.status ?? 'draft'] ?? '草稿'}</Chip>
              </button>
            ))}
          </div>
        )}

        <div className="flex items-center justify-between gap-2 border-t border-line-soft pt-3">
          <span className="min-w-0 flex-1 truncate text-meta text-ink-mute">
            {pickedItem
              ? `将引用到「${pickedItem.title || '未命名脚本'}」`
              : '选一条已写好的脚本，或者新建一条'}
          </span>
          <div className="flex shrink-0 items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={onClose}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={!pickedItem || busy}
              loading={busy}
              onClick={() => void quoteIntoPicked()}
            >
              引用到所选脚本
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
