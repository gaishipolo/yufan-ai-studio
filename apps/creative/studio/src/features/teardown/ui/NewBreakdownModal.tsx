import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Link2, Play, RefreshCw, Search, Upload } from 'lucide-react';
import { Button, Chip, CoverImage, FormField, Modal, Notice, Select, Tabs, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useImportLinks,
  useProducts,
  useSetYoumiStatus,
  useUploadCreative,
  useYoumiImport,
  useYoumiPreview,
  useYoumiSearch,
  useYoumiStatus,
} from '@app/entities/teardown/api/teardown.queries';
import { formatClock } from '@app/entities/teardown/model/format';
import type {
  CreativeLinksResult,
  YoumiSearchMode,
  YoumiSearchResponse,
  YoumiStatus,
} from '@app/entities/teardown/model/types';

const MODE_TABS: { value: YoumiSearchMode; label: string }[] = [
  { value: 'competitor', label: '按同行/竞品' },
  { value: 'keyword', label: '按关键词' },
];

const COMPETITOR_TYPES = [
  { value: '账号', label: '账号' },
  { value: '品牌', label: '品牌' },
  { value: '店铺', label: '店铺' },
  { value: '商品', label: '商品' },
];

const STATUS_OPTIONS = [
  { value: 'connected', label: '已连接' },
  { value: 'expired', label: '登录失效' },
  { value: 'disabled', label: '未启用' },
];

function errMsg(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

export function NewBreakdownModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const statusQ = useYoumiStatus(open);
  const setStatus = useSetYoumiStatus();
  const search = useYoumiSearch();
  const importMut = useYoumiImport();
  const importLinks = useImportLinks();
  const previewMut = useYoumiPreview();

  const [mode, setMode] = useState<YoumiSearchMode>('competitor');
  const [competitorQuery, setCompetitorQuery] = useState('');
  const [competitorType, setCompetitorType] = useState('账号');
  const [keyword, setKeyword] = useState('');
  const [results, setResults] = useState<YoumiSearchResponse | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [searchError, setSearchError] = useState('');
  const [importError, setImportError] = useState('');
  const [importedIds, setImportedIds] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<{ url: string; title: string } | null>(null);
  const [previewingId, setPreviewingId] = useState('');
  const [linkText, setLinkText] = useState('');
  const [linkError, setLinkError] = useState('');
  const [linkResult, setLinkResult] = useState<CreativeLinksResult | null>(null);

  const status: YoumiStatus | undefined = statusQ.data?.status;
  const checking = (status === undefined && !statusQ.isError) || status === 'starting';
  const statusFailed = status === undefined && Boolean(statusQ.isError);
  const connected = status === 'connected';
  const items = results?.items ?? [];
  const importedSet = new Set([...items.filter((i) => i.imported).map((i) => i.externalId), ...importedIds]);

  const currentQuery = mode === 'competitor' ? competitorQuery.trim() : keyword.trim();

  const doSearch = async (page: number) => {
    if (!currentQuery) {
      setSearchError(mode === 'keyword' ? '请输入关键词' : '请输入同行/竞品名称');
      return;
    }
    setSearchError('');
    setImportError('');
    try {
      const res = await search.mutateAsync({ mode, query: currentQuery, type: competitorType, page });
      setResults((prev) => {
        if (page === 1 || !prev) return res;
        const seen = new Set(prev.items.map((i) => i.externalId));
        return { ...res, items: [...prev.items, ...res.items.filter((i) => !seen.has(i.externalId))] };
      });
      if (page === 1) setSelected(new Set());
    } catch (e) {
      setSearchError(errMsg(e, '搜索失败，请稍后重试'));
    }
  };

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const doImport = async () => {
    if (!selected.size) return;
    setImportError('');
    const chosen = items.filter((i) => selected.has(i.externalId) && !importedSet.has(i.externalId));
    if (!chosen.length) return;
    try {
      const res = await importMut.mutateAsync({
        items: chosen.map((i) => ({ externalId: i.externalId, title: i.title })),
        mode,
        query: currentQuery,
        type: mode === 'competitor' ? competitorType : undefined,
      });
      const okItems = res.results.filter((r) => r.status === 'importing' || r.status === 'already');
      setImportedIds((prev) => {
        const next = new Set(prev);
        okItems.forEach((r) => next.add(r.externalId));
        return next;
      });
      setSelected(new Set());
      toast('已导入 ' + okItems.length + ' 条，进入创意库「待拆解」', 'success');
    } catch (e) {
      setImportError(errMsg(e, '导入失败，请稍后重试'));
    }
  };

  const doPreview = async (item: { externalId: string; title: string }) => {
    if (previewingId) return;
    setPreviewingId(item.externalId);
    try {
      const res = await previewMut.mutateAsync({
        externalId: item.externalId,
        mode,
        query: currentQuery,
        type: mode === 'competitor' ? competitorType : undefined,
      });
      setPreview({ url: res.url, title: item.title });
    } catch (e) {
      toast(errMsg(e, '视频预览加载失败，请稍后重试'), 'error');
    } finally {
      setPreviewingId('');
    }
  };

  const doImportLinks = async () => {
    const text = linkText.trim();
    if (!text || importLinks.isPending) return;
    setLinkError('');
    setLinkResult(null);
    try {
      const res = await importLinks.mutateAsync(text);
      setLinkResult(res);
      setLinkText('');
      if (res.created.length > 0) {
        toast('已登记 ' + res.created.length + ' 条链接，正在后台自动下载', 'success');
      }
    } catch (e) {
      setLinkError(errMsg(e, '登记失败，请稍后重试'));
    }
  };

  const goLibrary = () => {
    onClose();
    navigate('/teardown/library');
  };

  return (
    <>
      <Modal open={open} onClose={onClose} title="新建拆解" width={980}>
      <div className="flex flex-col gap-4 p-4.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-meta text-ink-mute">有米云</span>
          <Chip
            tone={
              connected ? 'ok' : status === 'expired' || statusFailed ? 'danger' : 'default'
            }
          >
            {checking
              ? '检测中…'
              : statusFailed
                ? '检测失败'
                : connected
                  ? '已连接'
                  : status === 'expired'
                    ? '登录失效'
                    : '未启用'}
          </Chip>
          {status !== undefined && status !== 'starting' && (
            <Select
              aria-label="演示有米云状态"
              value={status}
              options={STATUS_OPTIONS}
              onChange={(e) => {
                setStatus.mutate(e.target.value as YoumiStatus, {
                  onSuccess: () => toast('已切换演示状态：' + e.target.value, 'info'),
                });
              }}
            />
          )}
          {!connected && !checking && (
            <Button
              size="sm"
              icon={<RefreshCw size={13} />}
              loading={setStatus.isPending}
              onClick={() => {
                setStatus.mutate('connected', { onSuccess: () => toast('正在重新检测有米云采集浏览器…', 'info') });
              }}
            >
              重新检测
            </Button>
          )}
          {checking && <span className="text-meta text-ink-mute">正在检测采集浏览器…</span>}
          {statusFailed && <span className="text-meta text-danger">检测超时或失败，请点「重新检测」</span>}
          {status === 'expired' && <span className="text-meta text-danger">请先在采集浏览器登录有米云，再点重新检测</span>}
          {status === 'disabled' && <span className="text-meta text-ink-mute">有米云采集未启用，仍可上传本地视频</span>}
        </div>

        <section className="rounded-xl border border-line bg-panel-soft/50 p-3.5">
          <Tabs items={MODE_TABS} value={mode} onChange={(v) => { setMode(v); setSearchError(''); }} />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {mode === 'competitor' && (
              <>
                <TextInput
                  aria-label="同行或竞品名称"
                  placeholder="输入同行/竞品名称"
                  value={competitorQuery}
                  onChange={(e) => setCompetitorQuery(e.target.value)}
                  className="w-64"
                  disabled={!connected}
                />
                <Select aria-label="同行类型" value={competitorType} options={COMPETITOR_TYPES} onChange={(e) => setCompetitorType(e.target.value)} disabled={!connected} />
              </>
            )}
            {mode === 'keyword' && (
              <TextInput
                aria-label="搜索关键词"
                placeholder="输入关键词，如 夜钓头灯"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                className="w-72"
                disabled={!connected}
              />
            )}
            <Button
              variant="primary"
              size="sm"
              icon={<Search size={13} />}
              loading={search.isPending}
              disabled={!connected}
              onClick={() => void doSearch(1)}
            >
              搜索
            </Button>
          </div>
          {searchError && (
            <Notice tone="error" className="mt-3">
              {searchError}
            </Notice>
          )}

          {results && (
            <div className="mt-4">
              <div className="mb-2.5 flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-ink">搜索结果</span>
                <span className="font-mono text-meta tabular-nums text-ink-mute">{items.length} 条</span>
                <span className="ml-auto text-meta text-ink-mute">已选 {selected.size} 条</span>
                <Button
                  variant="primary"
                  size="sm"
                  loading={importMut.isPending}
                  disabled={selected.size === 0 || !connected}
                  onClick={() => void doImport()}
                >
                  导入所选{selected.size > 0 ? '(' + selected.size + ')' : ''}
                </Button>
              </div>
              {importError && (
                <Notice tone="error" className="mb-2.5">
                  {importError}
                </Notice>
              )}
              {items.length === 0 ? (
                <p className="rounded-lg border border-line-soft bg-panel px-3 py-6 text-center text-meta text-ink-mute">没有搜索到结果</p>
              ) : (
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  {items.map((r) => {
                    const already = importedSet.has(r.externalId);
                    return (
                      <label
                        key={r.externalId}
                        className={
                          'flex cursor-pointer gap-3 rounded-xl border bg-panel p-2.5 transition-colors ' +
                          (selected.has(r.externalId) ? 'border-primary bg-primary-soft/50' : 'border-line hover:border-primary/50') +
                          (already ? ' cursor-default opacity-70' : '')
                        }
                      >
                        <input
                          type="checkbox"
                          className="mt-1 h-4 w-4 shrink-0 accent-cta"
                          checked={already || selected.has(r.externalId)}
                          disabled={already}
                          aria-label={'选择 ' + r.title}
                          onChange={() => toggle(r.externalId)}
                        />
                        <CoverImage
                          src={r.coverUrl}
                          seed={r.coverSeed}
                          alt={r.title}
                          className="aspect-[3/4] w-14 shrink-0 rounded-lg"
                        />
                        <div className="min-w-0 flex-1">
                          <p className="line-clamp-2 text-xs font-medium leading-snug text-ink">{r.title}</p>
                          <p className="mt-1 text-meta text-ink-mute">
                            {formatClock(r.durationSec)} · {r.authorName} · {r.platform}
                          </p>
                          <p className="mt-0.5 text-meta text-gold-deep">{r.metrics}</p>
                          <div className="mt-1.5 flex items-center gap-2">
                            <Button
                              size="sm"
                              variant="ghost"
                              icon={<Play size={12} />}
                              loading={previewingId === r.externalId}
                              disabled={Boolean(previewingId)}
                              onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                void doPreview(r);
                              }}
                            >
                              预览
                            </Button>
                            {already ? (
                              <Chip tone="ok">已导入</Chip>
                            ) : (
                              <a
                                href={r.sourceUrl}
                                target="_blank"
                                rel="noreferrer"
                                className="text-meta text-primary-deep underline underline-offset-2"
                                onClick={(e) => e.stopPropagation()}
                              >
                                源链接 ↗
                              </a>
                            )}
                          </div>
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}
              {results.hasMore && (
                <div className="mt-3 flex justify-center">
                  <Button size="sm" loading={search.isPending} onClick={() => void doSearch(results.page + 1)}>
                    加载更多
                  </Button>
                </div>
              )}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-line bg-panel-soft/50 p-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-ink">粘贴链接 / 分享文本</span>
            <span className="text-meta text-ink-mute">
              登记后自动下载抖音视频并入库，完成后即可拆解；失败时仍可手动上传补片
            </span>
          </div>
          <textarea
            aria-label="粘贴抖音分享文本或链接"
            value={linkText}
            rows={3}
            maxLength={20000}
            placeholder="整段粘贴抖音复制出来的分享文本或链接，可一次多条（最多 20 条）"
            onChange={(e) => setLinkText(e.target.value)}
            className="mt-2 w-full resize-y rounded-lg border border-line bg-panel px-3 py-2 text-xs leading-relaxed text-ink outline-none placeholder:text-ink-mute focus:border-primary-line focus:ring-2 focus:ring-primary/70"
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="primary"
              icon={<Link2 size={13} />}
              loading={importLinks.isPending}
              disabled={!linkText.trim() || importLinks.isPending}
              onClick={() => void doImportLinks()}
            >
              登记并下载
            </Button>
            {linkError && <span className="text-meta text-danger">{linkError}</span>}
          </div>
          {linkResult && (
            <div className="mt-2.5 flex flex-col gap-2">
              {linkResult.created.length > 0 && (
                <Notice tone="success">
                  已登记 {linkResult.created.length} 条，正在后台自动下载视频，完成后进入创意库「待拆解」；失败时可手动上传补片。
                </Notice>
              )}
              {linkResult.already.length > 0 && (
                <Notice tone="info">
                  已存在 {linkResult.already.length} 条，未重复登记；其中待补片的条目会重新尝试下载。
                </Notice>
              )}
              {linkResult.rejected.length > 0 && (
                <Notice tone="warning">
                  未登记 {linkResult.rejected.length} 条：
                  <ul className="mt-1 flex flex-col gap-1">
                    {linkResult.rejected.map((r, i) => (
                      <li key={i} className="break-all">
                        {r.input}：{r.reason}
                      </li>
                    ))}
                  </ul>
                </Notice>
              )}
            </div>
          )}
        </section>

        <LocalUploadSection />

        <Notice tone="info">导入后进入创意库「待拆解」，需要时在创意库或详情页手动开始拆解。</Notice>

        <div className="flex flex-wrap items-center gap-2 border-t border-line-soft pt-3">
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              onClose();
              navigate('/teardown/templates');
            }}
          >
            管理拆解模板
          </Button>
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={onClose}>
              关闭
            </Button>
            <Button size="sm" onClick={goLibrary}>
              去创意库
            </Button>
          </div>
        </div>
      </div>
      </Modal>

      <Modal
        open={preview !== null}
        onClose={() => setPreview(null)}
        title={preview?.title ?? '视频预览'}
        width={720}
      >
        {preview && (
          <div className="p-3">
            <video
              key={preview.url}
              src={preview.url}
              controls
              autoPlay
              playsInline
              className="max-h-[70vh] w-full rounded-lg bg-black"
            >
              <track kind="captions" />
            </video>
          </div>
        )}
      </Modal>
    </>
  );
}

interface UploadRow {
  key: number;
  file: File;
  title: string;
  status: 'ready' | 'uploading' | 'done' | 'failed';
  message: string;
}

const UPLOAD_STATUS_LABEL: Record<UploadRow['status'], string> = {
  ready: '待上传',
  uploading: '上传中…',
  done: '已上传',
  failed: '失败',
};

/** 本地上传区：选文件后先列出，可逐文件改标题；点「开始上传」逐文件上传并显示各自状态。 */
function LocalUploadSection() {
  const upload = useUploadCreative();
  const productsQ = useProducts();
  const products = productsQ.data ?? [];
  const fileRef = useRef<HTMLInputElement>(null);
  const seqRef = useRef(0);
  const [productId, setProductId] = useState('');
  const [period, setPeriod] = useState('');
  const [rows, setRows] = useState<UploadRow[]>([]);
  const [uploading, setUploading] = useState(false);

  const addFiles = (fileList: FileList | null) => {
    const files = Array.from(fileList ?? []);
    if (!files.length) return;
    setRows((prev) => [
      ...prev,
      ...files.map((file) => {
        seqRef.current += 1;
        return {
          key: seqRef.current,
          file,
          title: file.name.slice(0, 120),
          status: 'ready' as const,
          message: '',
        };
      }),
    ]);
    if (fileRef.current) fileRef.current.value = '';
  };

  const patchRow = (key: number, patch: Partial<UploadRow>) => {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  };

  const pendingCount = rows.filter((r) => r.status === 'ready' || r.status === 'failed').length;

  const startUpload = async () => {
    if (uploading) return;
    const targets = rows.filter((r) => r.status === 'ready' || r.status === 'failed');
    if (!targets.length) return;
    const pid = productId.trim() || undefined;
    const pdr = period.trim().slice(0, 80) || undefined;
    setUploading(true);
    let okCount = 0;
    let failedCount = 0;
    try {
      for (const row of targets) {
        patchRow(row.key, { status: 'uploading', message: '' });
        try {
          await upload.mutateAsync({
            title: row.title.trim().slice(0, 120) || row.file.name.slice(0, 120),
            file: row.file,
            ...(pid ? { productId: pid } : {}),
            ...(pdr ? { period: pdr } : {}),
          });
          okCount += 1;
          patchRow(row.key, { status: 'done', message: '' });
        } catch (e) {
          failedCount += 1;
          patchRow(row.key, { status: 'failed', message: errMsg(e, '上传失败，请稍后重试') });
        }
      }
    } finally {
      setUploading(false);
    }
    if (okCount > 0) {
      toast(
        failedCount > 0
          ? '已上传 ' + okCount + ' 条，' + failedCount + ' 条失败'
          : '已上传 ' + okCount + ' 条，进入创意库「待拆解」',
        failedCount > 0 ? 'warning' : 'success',
      );
    }
  };

  return (
    <section className="rounded-xl border border-line bg-panel-soft/50 p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-ink">上传本地视频</span>
        <input
          ref={fileRef}
          id="teardown-upload-input"
          type="file"
          accept="video/*"
          multiple
          className="sr-only"
          onChange={(e) => addFiles(e.target.files)}
        />
        <Button
          size="sm"
          icon={<Upload size={13} />}
          disabled={uploading}
          onClick={() => fileRef.current?.click()}
        >
          选择本地视频
        </Button>
        <span className="text-meta text-ink-mute">可一次选择多个视频</span>
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <FormField label="商品" htmlFor="teardown-upload-product">
          <Select
            id="teardown-upload-product"
            block
            value={productId}
            options={[
              { value: '', label: '不指定商品' },
              ...products.map((p) => ({ value: p.id, label: p.name })),
            ]}
            disabled={uploading}
            onChange={(e) => setProductId(e.target.value)}
          />
        </FormField>
        <FormField label="统计区间" htmlFor="teardown-upload-period">
          <TextInput
            id="teardown-upload-period"
            value={period}
            maxLength={80}
            placeholder="如 11.1–11.30"
            disabled={uploading}
            onChange={(e) => setPeriod(e.target.value)}
          />
        </FormField>
      </div>

      {rows.length > 0 && (
        <div className="mt-3 flex flex-col gap-2">
          {rows.map((row) => (
            <div
              key={row.key}
              className="flex flex-wrap items-center gap-2 rounded-lg border border-line-soft bg-panel px-2.5 py-2"
            >
              <span className="w-44 shrink-0 truncate text-meta text-ink-mute" title={row.file.name}>
                {row.file.name}
              </span>
              <TextInput
                aria-label={'上传标题：' + row.file.name}
                className="w-56"
                value={row.title}
                maxLength={120}
                disabled={uploading || row.status === 'done'}
                onChange={(e) => patchRow(row.key, { title: e.target.value })}
              />
              <span
                role="status"
                className={
                  'min-w-0 text-meta ' +
                  (row.status === 'failed'
                    ? 'text-danger'
                    : row.status === 'done'
                      ? 'text-ok-deep'
                      : row.status === 'uploading'
                        ? 'text-primary-deep'
                        : 'text-ink-mute')
                }
              >
                {row.status === 'failed' ? '失败：' + row.message : UPLOAD_STATUS_LABEL[row.status]}
              </span>
              {row.status !== 'uploading' && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={uploading}
                  onClick={() => setRows((prev) => prev.filter((r) => r.key !== row.key))}
                >
                  移除
                </Button>
              )}
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="primary"
              icon={<Upload size={13} />}
              loading={uploading}
              disabled={uploading || pendingCount === 0}
              onClick={() => void startUpload()}
            >
              {pendingCount > 0 ? '开始上传（' + pendingCount + '）' : '开始上传'}
            </Button>
            <span className="text-meta text-ink-mute">上传完成后进入创意库「待拆解」</span>
          </div>
        </div>
      )}
    </section>
  );
}
