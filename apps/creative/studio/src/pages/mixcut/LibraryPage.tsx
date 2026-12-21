import { useState } from 'react';
import { Download, Film, FolderOpen, Play, SearchX } from 'lucide-react';
import type { MixcutLibraryCutOut } from '@/shared/api/schema';
import { useMixcutLibraryCuts } from '@app/entities/mixcut/api/task';
import {
  mixcutApi,
  type MixcutLibrarySort,
} from '@app/entities/mixcut/api/mixcut.api';
import { RenderVideo } from '@app/features/mixcut/ui/RenderVideo';
import { saveBlob } from '@/shared/lib/download';
import { formatBytes, formatDateTime, formatDuration } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  CardSkeletonGrid,
  CoverImage,
  EmptyState,
  ErrorState,
  IconButton,
  Modal,
  PageHeader,
  Pager,
  SearchInput,
  Select,
} from '@/shared/ui';

const PAGE_SIZE = 12;

const SORT_OPTIONS: { value: MixcutLibrarySort; label: string }[] = [
  { value: 'generatedAt_desc', label: '最新生成' },
  { value: 'generatedAt_asc', label: '最早生成' },
  { value: 'duration_desc', label: '时长从长到短' },
  { value: 'duration_asc', label: '时长从短到长' },
  { value: 'size_desc', label: '大小从大到小' },
];

const DATE_INPUT_CLASS =
  'h-8 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft transition-colors duration-150 hover:border-gold-line hover:text-ink focus:border-gold focus:outline-none focus:ring-2 focus:ring-primary/70';

/** 本地自然日零点 → UTC ISO（dateFrom 含当天，按生成时间筛） */
function dayStartIso(date: string): string | undefined {
  const [year, month, day] = date.split('-').map(Number);
  if (!year || !month || !day) return undefined;
  return new Date(year, month - 1, day, 0, 0, 0).toISOString();
}

/** 本地次日零点 → UTC ISO（dateTo 不含次日，即含所选结束日） */
function nextDayStartIso(date: string): string | undefined {
  const [year, month, day] = date.split('-').map(Number);
  if (!year || !month || !day) return undefined;
  return new Date(year, month - 1, day + 1, 0, 0, 0).toISOString();
}

function downloadName(cut: MixcutLibraryCutOut): string {
  const safe = `${cut.orderTitle}-第${cut.cutIndex + 1}条`.replace(
    /[\\/:*?"<>|]/g,
    '_',
  );
  return `${safe}.mp4`;
}

function durationLabel(cut: MixcutLibraryCutOut): string | null {
  return cut.durationSec != null
    ? formatDuration(Math.round(cut.durationSec))
    : null;
}

function factsLabel(cut: MixcutLibraryCutOut): string {
  return [
    cut.sizeBytes ? formatBytes(cut.sizeBytes) : null,
    durationLabel(cut),
  ]
    .filter(Boolean)
    .join(' · ');
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-micro text-ink-mute">{label}</dt>
      <dd className="mt-0.5 truncate text-body text-ink" title={value}>
        {value}
      </dd>
    </div>
  );
}

/**
 * 混剪成片库：审片通过并入库的成片。
 *
 * 页面与卡片视觉沿用 AI 工作台资产库（封面 4:3、类型角标、衬线标题、产品标签、
 * 底部操作行），数据走混剪域自己的列表接口（可见性与成片播放同口径），不走通用
 * 资产库；播放/下载复用 `/mixcut/cuts/{id}/video` 通道。
 * 可按工单产品、生成日期、工单名筛选，按生成时间 / 时长 / 大小排序。
 */
export default function MixcutLibraryPage() {
  const [keyword, setKeyword] = useState('');
  const [productId, setProductId] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sort, setSort] = useState<MixcutLibrarySort>('generatedAt_desc');
  const [page, setPage] = useState(1);
  const [active, setActive] = useState<MixcutLibraryCutOut | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const list = useMixcutLibraryCuts({
    keyword: keyword.trim() || undefined,
    productId: productId || undefined,
    dateFrom: dayStartIso(dateFrom),
    dateTo: nextDayStartIso(dateTo),
    sort,
    page,
    pageSize: PAGE_SIZE,
  });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const productOptions = list.data?.products ?? [];
  const hasFilters =
    keyword.trim().length > 0 || !!productId || !!dateFrom || !!dateTo;

  const resetFilters = () => {
    setKeyword('');
    setProductId('');
    setDateFrom('');
    setDateTo('');
    setPage(1);
  };

  const handleDownload = async (cut: MixcutLibraryCutOut) => {
    setDownloading(cut.cutId);
    try {
      const blob = await mixcutApi.cutVideo(cut.cutId);
      saveBlob(blob, downloadName(cut));
    } catch (error) {
      toast(
        error instanceof Error && error.message ? error.message : '下载失败，请稍后重试',
        'error',
      );
    } finally {
      setDownloading(null);
    }
  };

  return (
    <>
      <PageHeader title="成片库" />

      <div className="mt-4 space-y-3">
        <div className="rounded-card border border-line-soft bg-panel px-2.5 py-2">
          <div className="flex flex-wrap items-center gap-2">
            <Select
              aria-label="按产品筛选"
              options={[
                { value: '', label: '全部产品' },
                ...productOptions.map((product) => ({
                  value: product.id,
                  label: product.name || '未命名产品',
                })),
              ]}
              value={productId}
              onChange={(event) => {
                setProductId(event.target.value);
                setPage(1);
              }}
            />

            <div className="flex flex-wrap items-center gap-1.5 text-body text-ink-mute">
              <span>生成日期</span>
              <input
                type="date"
                aria-label="开始日期"
                value={dateFrom}
                max={dateTo || undefined}
                onChange={(event) => {
                  setDateFrom(event.target.value);
                  setPage(1);
                }}
                className={DATE_INPUT_CLASS}
              />
              <span>至</span>
              <input
                type="date"
                aria-label="结束日期"
                value={dateTo}
                min={dateFrom || undefined}
                onChange={(event) => {
                  setDateTo(event.target.value);
                  setPage(1);
                }}
                className={DATE_INPUT_CLASS}
              />
            </div>

            <div className="ml-auto flex flex-wrap items-center gap-1.5">
              <div className="w-[200px]">
                <SearchInput
                  aria-label="搜索成片"
                  placeholder="搜索工单名…"
                  value={keyword}
                  onChange={(event) => {
                    setKeyword(event.target.value);
                    setPage(1);
                  }}
                />
              </div>
              <Select
                aria-label="排序"
                options={SORT_OPTIONS}
                value={sort}
                onChange={(event) => {
                  setSort(event.target.value as MixcutLibrarySort);
                  setPage(1);
                }}
              />
            </div>
          </div>
        </div>

        <div className="rounded-card border border-line-soft bg-panel px-3 py-2">
          <div className="flex items-center justify-between gap-2">
            <span className="min-w-0 truncate text-body text-ink-mute">
              共 {total} 条
            </span>
            {hasFilters && (
              <Button size="sm" variant="ghost" onClick={resetFilters}>
                清空筛选
              </Button>
            )}
          </div>
        </div>

        {list.isError ? (
          <ErrorState
            title="成片加载失败"
            error={list.error}
            retrying={list.isFetching}
            onRetry={() => void list.refetch()}
          />
        ) : list.isPending && !list.data ? (
          <CardSkeletonGrid count={8} />
        ) : items.length === 0 ? (
          <div className="rounded-card border border-line-soft bg-panel">
            <EmptyState
              icon={hasFilters ? <SearchX size={26} /> : <FolderOpen size={26} />}
              title={hasFilters ? '没有匹配的成片' : '成片库还是空的'}
              description={
                hasFilters
                  ? '换一个产品、日期或关键词，或者清空筛选条件再看一次。'
                  : '审片通过后的成片会出现在这里。'
              }
            />
          </div>
        ) : (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(196px,1fr))] gap-3.5">
            {items.map((cut) => {
              const title = `${cut.orderTitle} · 第 ${cut.cutIndex + 1} 条`;
              return (
                <article
                  key={cut.cutId}
                  className="group relative flex flex-col overflow-hidden rounded-card border border-line-soft bg-panel transition-[box-shadow,border-color,transform] duration-200 ease-smooth hover:border-line-strong"
                >
                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => setActive(cut)}
                      aria-label={`查看 ${title}`}
                      className="block w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                    >
                      <CoverImage
                        src={cut.coverUrl ?? undefined}
                        seed={cut.cutId}
                        className="aspect-[4/3]"
                        imgClassName="transition-transform duration-300 ease-smooth group-hover:scale-[1.03]"
                        fallback={
                          <Film size={30} className="text-white/75" strokeWidth={1.6} />
                        }
                      />
                    </button>
                    {/* 类型角标：与资产库卡片同一套语言（等宽 + 半透明底） */}
                    <span className="pointer-events-none absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro text-white backdrop-blur-[6px]">
                      <Film size={10} />
                      成片
                    </span>
                  </div>

                  <div className="flex min-h-0 flex-1 flex-col gap-0.5 p-2.5">
                    <button
                      type="button"
                      onClick={() => setActive(cut)}
                      className="line-clamp-2 text-left font-serif text-num leading-[1.25] text-ink hover:text-primary-deep"
                      title={cut.orderTitle}
                    >
                      {cut.orderTitle}
                    </button>
                    <p className="truncate text-body leading-4 text-ink-mute">
                      第 {cut.cutIndex + 1} 条
                      {cut.generatedAt ? ` · ${formatDateTime(cut.generatedAt)}` : ''}
                    </p>
                    <p className="min-h-4 truncate font-mono text-xs tabular-nums text-ink-mute">
                      {factsLabel(cut)}
                    </p>

                    {cut.productName && (
                      <div className="flex flex-wrap items-center gap-1 pt-0.5">
                        <span className="inline-flex max-w-full items-center rounded-pill border border-line-soft bg-panel-soft px-1.5 py-px text-xs leading-tight text-ink-soft">
                          <span className="max-w-[110px] truncate" title={cut.productName}>
                            {cut.productName}
                          </span>
                        </span>
                      </div>
                    )}

                    <div className="mt-auto flex items-center gap-1 pt-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        icon={<Play size={12} />}
                        onClick={() => setActive(cut)}
                      >
                        播放
                      </Button>
                      <div className="ml-auto flex items-center gap-0.5">
                        <IconButton
                          icon={<Download size={13} />}
                          label="下载成片"
                          disabled={downloading === cut.cutId}
                          onClick={() => void handleDownload(cut)}
                        />
                      </div>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        {totalPages > 1 && (
          <div className="flex justify-center">
            <Pager
              page={page}
              totalPages={totalPages}
              busy={list.isFetching}
              onChange={setPage}
            />
          </div>
        )}
      </div>

      <Modal
        open={active !== null}
        onClose={() => setActive(null)}
        title={
          active
            ? `${active.orderTitle} · 第 ${active.cutIndex + 1} 条`
            : '查看成片'
        }
        width={860}
      >
        {active && (
          <div className="flex flex-col gap-4 p-4.5">
            <RenderVideo key={active.cutId} cutId={active.cutId} />
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 rounded-card border border-line-soft bg-panel-soft px-3 py-2.5 sm:grid-cols-5">
              <Meta label="工单" value={active.orderTitle} />
              <Meta label="产品" value={active.productName || '—'} />
              <Meta label="第几条" value={`第 ${active.cutIndex + 1} 条`} />
              <Meta
                label="生成时间"
                value={active.generatedAt ? formatDateTime(active.generatedAt) : '—'}
              />
              <Meta label="大小 / 时长" value={factsLabel(active) || '—'} />
            </dl>
            <div className="flex justify-end">
              <Button
                size="sm"
                variant="primary"
                icon={<Download size={13} />}
                loading={downloading === active.cutId}
                onClick={() => void handleDownload(active)}
              >
                下载成片
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  );
}
