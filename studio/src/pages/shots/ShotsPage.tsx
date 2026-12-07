import { useMemo, useState } from 'react';
import { CardSkeletonGrid, CardSpec, ContentCard, ErrorState, PageHeader, SearchInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { formatDuration } from '@/shared/lib/format';
import { useShots } from '@/entities/shot/api/shot.api';

export default function ShotsPage() {
  const { data, isLoading, isError, error, refetch } = useShots();
  const [keyword, setKeyword] = useState('');

  const items = useMemo(() => {
    const list = data?.items ?? [];
    const kw = keyword.trim().toLowerCase();
    if (!kw) return list;
    return list.filter(
      (s) =>
        s.name.toLowerCase().includes(kw) || s.promptFragment.toLowerCase().includes(kw),
    );
  }, [data, keyword]);

  return (
    <>
      <PageHeader
        title="镜头库"
        actions={
          <SearchInput
            aria-label="搜索运镜"
            placeholder="搜索运镜 / 英文指令"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            wrapperClassName="w-full sm:w-[240px]"
          />
        }
      />

      <div className="mt-4">
        {isLoading ? (
          <CardSkeletonGrid count={6} />
        ) : isError ? (
          <ErrorState error={error} title="镜头加载失败" onRetry={() => void refetch()} />
        ) : (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-2.5 md:grid-cols-[repeat(auto-fit,minmax(200px,1fr))] md:gap-3.5">
            {items.map((shot) => (
              <ContentCard
                key={shot.id}
                title={shot.name}
                coverUrl={shot.coverUrl}
                seed={shot.id}
                coverClassName="aspect-video w-full"
                /* 时长是规格：放右下角，和任务卡的规格角标一个位置。 */
                spec={<CardSpec>{formatDuration(shot.durationSec)}</CardSpec>}
                onOpen={() => {
                  void navigator.clipboard?.writeText(shot.promptFragment).catch(() => undefined);
                  toast(`已复制运镜指令：${shot.promptFragment.slice(0, 24)}…`, 'success');
                }}
                openLabel={`复制运镜指令：${shot.name}`}
              >
                {/* 英文指令与热度都是数据：等宽 + tabular，两列数字能竖着扫。 */}
                <div className="flex items-center justify-between gap-2 text-micro text-ink-mute">
                  <span className="truncate font-mono">{shot.promptFragment}</span>
                  <span className="shrink-0 font-mono tabular-nums">热度 {shot.popularity}</span>
                </div>
              </ContentCard>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
