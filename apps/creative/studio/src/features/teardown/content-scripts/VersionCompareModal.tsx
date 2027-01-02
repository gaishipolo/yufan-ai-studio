import { useMemo, useState } from 'react';
import { Button, Chip, ErrorState, Modal, Notice, Select, Skeleton } from '@/shared/ui';
import type { ContentScriptVersionMetaOut } from '@/shared/api/schema';
import { useContentScriptVersion } from '@app/entities/teardown/api/teardown.queries';
import { diffScriptVersions } from './scriptDiff';
import { segmentLabel } from './meta';

export function VersionCompareModal({
  open,
  onClose,
  scriptId,
  versions,
}: {
  open: boolean;
  onClose: () => void;
  scriptId: string;
  versions: ContentScriptVersionMetaOut[];
}) {
  const [toId, setToId] = useState(versions[0]?.id ?? '');
  const [fromId, setFromId] = useState(versions[1]?.id ?? versions[0]?.id ?? '');
  const same = !fromId || !toId || fromId === toId;
  const fromQ = useContentScriptVersion(scriptId, fromId, open && Boolean(fromId));
  const toQ = useContentScriptVersion(scriptId, toId, open && Boolean(toId));
  const rows = useMemo(() => {
    if (same || !fromQ.data || !toQ.data) return [];
    return diffScriptVersions(fromQ.data, toQ.data);
  }, [same, fromQ.data, toQ.data]);
  const options = versions.map((version) => ({
    value: version.id,
    label: `v${version.versionNo}`,
  }));
  const loading = !same && (fromQ.isLoading || toQ.isLoading);
  const failed = fromQ.isError || toQ.isError;

  return (
    <Modal open={open} onClose={onClose} title="版本对比" width={860}>
      <div className="flex max-h-[74vh] flex-col gap-3 overflow-y-auto p-4.5">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            <span>从版本</span>
            <Select
              aria-label="从版本"
              value={fromId}
              options={options}
              onChange={(e) => setFromId(e.target.value)}
              className="w-32"
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            <span>到版本</span>
            <Select
              aria-label="到版本"
              value={toId}
              options={options}
              onChange={(e) => setToId(e.target.value)}
              className="w-32"
            />
          </div>
          <Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>
            关闭
          </Button>
        </div>
        {same ? (
          <Notice tone="info">请选择两个不同的版本</Notice>
        ) : loading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : failed ? (
          <ErrorState
            title="版本加载失败"
            error={fromQ.error || toQ.error}
            onRetry={() => {
              void fromQ.refetch();
              void toQ.refetch();
            }}
          />
        ) : rows.length === 0 ? (
          <Notice tone="info">两个版本内容一致</Notice>
        ) : (
          <div className="flex flex-col gap-2.5">
            {rows.map((row) => (
              <section
                key={`${row.index}-${row.kind}`}
                className="rounded-md border border-line-soft bg-panel-soft/40 p-3"
              >
                <header className="flex flex-wrap items-center gap-2">
                  <Chip tone={row.kind === 'changed' ? 'warn' : 'primary'}>
                    {row.kind === 'added' ? '新增' : row.kind === 'removed' ? '删除' : '有改动'}
                  </Chip>
                  <span className="text-xs font-medium text-ink">
                    第 {row.index + 1} 段 · {segmentLabel(row.key)}
                  </span>
                </header>
                <ul className="mt-2 flex flex-col gap-2">
                  {row.changes.map((change) => (
                    <li key={change.field} className="text-meta leading-relaxed">
                      <p className="font-medium text-ink-soft">{change.label}</p>
                      {change.before && (
                        <p className="mt-0.5 whitespace-pre-wrap text-ink-mute">
                          改前：{change.before}
                        </p>
                      )}
                      {change.after && (
                        <p className="mt-0.5 whitespace-pre-wrap text-ink">
                          改后：{change.after}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
