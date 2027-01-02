import { useMemo, useState } from 'react';
import { Button, EmptyState, ErrorState, Modal, SearchInput, Skeleton } from '@/shared/ui';
import type { ContentScriptBenchmarkIn } from '@/shared/api/schema';
import {
  useCreativeLibrary,
  useReport,
} from '@app/entities/teardown/api/teardown.queries';
import { formatRange } from './meta';

function segmentExcerpt(
  report: NonNullable<ReturnType<typeof useReport>['data']> | undefined,
  segmentIndex: number,
  label: string,
): string {
  if (!report?.result) return label;
  const shots = report.result.shots ?? [];
  const lines = shots
    .filter((shot) => shot.segmentIndex === segmentIndex)
    .map((shot) => (shot.transcriptZh || shot.transcriptOriginal || '').trim())
    .filter(Boolean);
  const text = lines.join(' ').trim();
  return (text || label || '未命名段落').slice(0, 180);
}

export function ReferencePickerModal({
  open,
  onClose,
  onPick,
}: {
  open: boolean;
  onClose: () => void;
  onPick: (benchmark: ContentScriptBenchmarkIn) => void;
}) {
  const [keyword, setKeyword] = useState('');
  const [pickedId, setPickedId] = useState('');
  const libQ = useCreativeLibrary({ q: keyword.trim() || undefined, limit: 30 });
  const items = useMemo(
    () =>
      (libQ.data?.items ?? []).filter(
        (item) => item.status === 'completed' && Boolean(item.latestReportId),
      ),
    [libQ.data],
  );
  const picked = items.find((item) => item.id === pickedId) ?? null;
  const reportQ = useReport(picked?.latestReportId ?? undefined);
  const segments = useMemo(() => {
    const list = reportQ.data?.result?.structureSegments ?? [];
    return [...list].sort((a, b) => a.index - b.index);
  }, [reportQ.data]);

  return (
    <Modal open={open} onClose={onClose} title="选择对标段落" width={920}>
      <div className="flex max-h-[74vh] flex-col gap-3 p-4.5">
        <SearchInput
          aria-label="搜索拆解视频"
          placeholder="搜索拆解视频标题"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
        />
        <div className="grid min-h-0 grid-cols-1 gap-3 md:grid-cols-[280px_minmax(0,1fr)]">
          <div className="max-h-[52vh] overflow-y-auto rounded-lg border border-line-soft">
            {libQ.isLoading ? (
              <div className="flex flex-col gap-2 p-3">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            ) : libQ.isError ? (
              <ErrorState
                title="拆解视频加载失败"
                error={libQ.error}
                onRetry={() => void libQ.refetch()}
              />
            ) : items.length === 0 ? (
              <p className="px-3 py-6 text-center text-meta text-ink-mute">
                没有已完成的拆解视频
              </p>
            ) : (
              <ul>
                {items.map((item) => (
                  <li key={item.id} className="border-b border-line-soft last:border-b-0">
                    <button
                      type="button"
                      onClick={() => setPickedId(item.id)}
                      className={
                        'w-full px-3 py-2.5 text-left transition-colors hover:bg-panel-soft/60 ' +
                        (pickedId === item.id ? 'bg-primary-soft/50' : '')
                      }
                    >
                      <p className="line-clamp-2 text-xs font-medium text-ink">{item.title}</p>
                      <p className="mt-1 line-clamp-1 text-meta text-ink-mute">
                        {item.ownerName || item.authorName || '—'}
                        {item.durationSec ? ` · ${formatRange(0, item.durationSec)}` : ''}
                      </p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="max-h-[52vh] overflow-y-auto rounded-lg border border-line-soft p-3">
            {!picked ? (
              <EmptyState title="先选一个拆解视频" description="从左侧选视频，再挑一个结构段落作为对标。" />
            ) : reportQ.isLoading ? (
              <div className="flex flex-col gap-2">
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-16 w-full" />
              </div>
            ) : reportQ.isError ? (
              <ErrorState
                title="拆解报告加载失败"
                error={reportQ.error}
                onRetry={() => void reportQ.refetch()}
              />
            ) : segments.length === 0 ? (
              <p className="py-6 text-center text-meta text-ink-mute">这份报告没有结构段落</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {segments.map((seg) => {
                  const excerpt = segmentExcerpt(reportQ.data, seg.index, seg.label);
                  return (
                    <li
                      key={seg.index}
                      className="rounded-md border border-line-soft bg-panel-soft/40 px-3 py-2.5"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-medium text-ink">
                          {seg.label || '未命名段落'}
                        </span>
                        <span className="font-mono text-meta tabular-nums text-ink-mute">
                          {formatRange(seg.startSec, seg.endSec)}
                        </span>
                        <Button
                          size="sm"
                          variant="primary"
                          className="ml-auto"
                          onClick={() => {
                            if (!picked || !reportQ.data) return;
                            onPick({
                              reportId: reportQ.data.id,
                              itemId: picked.id,
                              segmentIndex: seg.index,
                              shotId: '',
                              label: (seg.label || '').slice(0, 80),
                              itemTitle: (picked.title || '').slice(0, 160),
                              startSec: seg.startSec,
                              endSec: seg.endSec,
                              excerpt,
                            });
                            onClose();
                          }}
                        >
                          引用为对标
                        </Button>
                      </div>
                      <p className="mt-1 text-meta leading-relaxed text-ink-soft">{excerpt}</p>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
