import { useMemo, useState } from 'react';
import type {
  MixcutOrderSegment,
  MixcutPoolAssetOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { useMixcutPoolPreview } from '@app/entities/mixcut/api/mixcut.queries';
import { cn } from '@/shared/lib/cn';
import { Button, Chip, Modal, Notice, Segmented } from '@/shared/ui';
import { describeMixcutError } from '../model/errors';

type ExceptionMode = 'include' | 'exclude';

export interface ManualExceptionPickerProps {
  open: boolean;
  /** 段序号（1 起），只用于文案 */
  index: number;
  productId: string;
  segment: MixcutOrderSegment;
  tags: MixcutTagOut[];
  onChange: (patch: {
    includeAssetIds: string[];
    excludeAssetIds: string[];
  }) => void;
  onClose: () => void;
}

/**
 * 段级「手动补充 / 手动取消」选择器（工单创建与草稿编辑共用）。
 *
 * - 补充：列出当前产品 + 当前类别里**不在**目录/标签范围内的原片，可以越过软边界；
 *   硬边界内没有引用的原片后端会拒绝，这里不显示。
 * - 取消：列出当前候选池（在范围内或被补充进来的），取消后不再进池。
 * - 同一原片只能站在一侧：勾选一侧会把另一侧的同一条去掉，冲突留给后端兜底
 *   （接口仍会 400 并说明，见 `describeMixcutError`）。
 *
 * 「在不在范围内」由后端的池子解析给出，前端不复刻文件夹子树与标签的规则 ——
 * 否则界面和接口迟早各说各话。后端把范围内、范围外**分成两组各自截断**返回
 * （`scopeAssets` / `outsideAssets`）：范围外的素材再多也挤不掉取消侧要取消的
 * 那几条，补充侧收窄目录/标签也真的会换一批条目。
 */
export function ManualExceptionPicker({
  open,
  index,
  productId,
  segment,
  tags,
  onChange,
  onClose,
}: ManualExceptionPickerProps) {
  const [mode, setMode] = useState<ExceptionMode>('include');
  const [keyword, setKeyword] = useState('');
  const preview = useMixcutPoolPreview(productId, segment, {
    enabled: open && !!productId,
  });

  const included = useMemo(() => segment.includeAssetIds ?? [], [segment.includeAssetIds]);
  const excluded = useMemo(() => segment.excludeAssetIds ?? [], [segment.excludeAssetIds]);
  const tagName = useMemo(
    () => new Map(tags.map((tag) => [tag.id, tag.name])),
    [tags],
  );

  const scopeAssets = useMemo(() => preview.data?.scopeAssets ?? [], [preview.data]);
  const outsideAssets = useMemo(() => preview.data?.outsideAssets ?? [], [preview.data]);
  const assets = useMemo(() => {
    // 补充侧只看范围外那一组；取消侧只看范围内那一组。已勾选的原片永远带上，
    // 否则范围（目录/标签/类别）改了以后就再也反选不掉。
    const picked =
      mode === 'include'
        ? [
            ...outsideAssets,
            ...scopeAssets.filter((asset) => included.includes(asset.libraryAssetId)),
          ]
        : [
            ...scopeAssets,
            ...outsideAssets.filter(
              (asset) =>
                included.includes(asset.libraryAssetId) ||
                excluded.includes(asset.libraryAssetId),
            ),
          ];
    // 两组按原片互斥；已勾选的条目可能两侧都命中，按原片 id 去重
    return [...new Map(picked.map((asset) => [asset.libraryAssetId, asset])).values()];
  }, [mode, scopeAssets, outsideAssets, included, excluded]);

  const rows = useMemo(() => {
    const needle = keyword.trim().toLowerCase();
    if (!needle) return assets;
    return assets.filter(
      (asset) =>
        asset.name.toLowerCase().includes(needle) ||
        (asset.folderName ?? '').toLowerCase().includes(needle),
    );
  }, [assets, keyword]);

  // 每侧上限来自后端预览响应（OPS 可调）；缺失时不封顶，不回退到写死的数字。
  const maxManual = preview.data?.maxManual ?? null;
  const includeAtCap = maxManual !== null && included.length >= maxManual;
  const excludeAtCap = maxManual !== null && excluded.length >= maxManual;
  const atCap = mode === 'include' ? includeAtCap : excludeAtCap;

  const setInclude = (assetId: string, next: boolean) => {
    // 达到上限只阻止新增；已选项的反选（next=false）永远放行。
    if (next && includeAtCap) return;
    onChange({
      includeAssetIds: next
        ? [...included.filter((id) => id !== assetId), assetId]
        : included.filter((id) => id !== assetId),
      // 同一原片只能站一侧：补充时把它从取消里摘掉
      excludeAssetIds: next ? excluded.filter((id) => id !== assetId) : excluded,
    });
  };

  const setExclude = (assetId: string, next: boolean) => {
    if (next && excludeAtCap) return;
    onChange({
      includeAssetIds: next ? included.filter((id) => id !== assetId) : included,
      excludeAssetIds: next
        ? [...excluded.filter((id) => id !== assetId), assetId]
        : excluded.filter((id) => id !== assetId),
    });
  };

  const errorText = preview.isError ? describeMixcutError(preview.error) : '';
  const total = preview.data?.eligibleCount ?? 0;
  // 两个窗口各自截断：提示必须说清当前列表是哪一组的前 N 条
  const scopeCount = preview.data?.scopeCount ?? 0;
  const outsideCount = preview.data?.outsideCount ?? 0;
  const windowCount = mode === 'include' ? outsideAssets.length : scopeAssets.length;
  const windowTotal = mode === 'include' ? outsideCount : scopeCount;
  const truncated =
    mode === 'include' ? !!preview.data?.outsideTruncated : !!preview.data?.scopeTruncated;

  return (
    <Modal open={open} onClose={onClose} title={`第 ${index} 段 · 补充 / 取消素材`} width={760}>
      <div className="flex max-h-[70vh] flex-col gap-3 p-4.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Segmented
            aria-label="补充或取消"
            options={[
              { value: 'include', label: `补充 ${included.length}` },
              { value: 'exclude', label: `取消 ${excluded.length}` },
            ]}
            value={mode}
            onChange={(value) => setMode(value as ExceptionMode)}
          />
          <span className="text-meta text-ink-mute">
            当前产品 + 类别共 {total} 条素材，候选 {preview.data?.candidateCount ?? 0} 条
          </span>
        </div>

        <p className="text-meta text-ink-mute">
          {mode === 'include'
            ? '补充可以越过目录与标签，但只能落在当前产品、当前类别里；同一素材不能同时补充和取消。'
            : '取消优先：被取消的原片不会进入候选池，即使它就在所选目录/标签里。'}
        </p>

        <input
          value={keyword}
          aria-label="筛选素材"
          placeholder="按名称或目录筛选"
          onChange={(event) => setKeyword(event.target.value)}
          className="h-8 rounded-md border border-line bg-panel px-2 text-xs outline-none"
        />

        {errorText && <Notice tone="error" title="读取候选池失败">{errorText}</Notice>}
        {atCap && (
          <Notice tone="warning">
            {mode === 'include'
              ? `补充最多 ${maxManual} 条，先取消一条再加。`
              : `取消最多 ${maxManual} 条，先反选一条再加。`}
          </Notice>
        )}
        {truncated && (
          <Notice tone="warning">
            {mode === 'include'
              ? `范围外素材共 ${windowTotal} 条，这里只列前 ${windowCount} 条（按素材库原片顺序）。`
              : `所选范围内共 ${windowTotal} 条，这里只列前 ${windowCount} 条（按素材库原片顺序）；收窄目录或标签会换一批条目。`}
          </Notice>
        )}

        <div className="min-h-32 flex-1 overflow-auto rounded-panel border border-line-soft">
          {preview.isLoading ? (
            <p className="py-12 text-center text-xs text-ink-mute">正在读取候选池…</p>
          ) : preview.isError ? (
            <p className="py-12 text-center text-xs text-ink-mute">
              读取候选池失败：可以先清空补充/取消，或调整目录与标签后再试。
            </p>
          ) : rows.length === 0 ? (
            <p className="py-12 text-center text-xs text-ink-mute">
              {mode === 'include'
                ? '当前产品与类别里没有范围外的素材可补充。'
                : scopeCount === 0
                  ? '所选目录与标签范围内没有素材：先选目录或标签，或在「补充」里加几条。'
                  : '当前列表里没有范围内素材，清掉筛选再看看。'}
            </p>
          ) : (
            <ul className="divide-y divide-line-soft">
              {rows.map((asset) => (
                <AssetRow
                  key={asset.libraryAssetId}
                  asset={asset}
                  mode={mode}
                  checked={
                    mode === 'include'
                      ? included.includes(asset.libraryAssetId)
                      : excluded.includes(asset.libraryAssetId)
                  }
                  disabled={preview.isPending || (atCap && !(mode === 'include'
                    ? included.includes(asset.libraryAssetId)
                    : excluded.includes(asset.libraryAssetId)))}
                  tagName={tagName}
                  onToggle={(next) =>
                    mode === 'include'
                      ? setInclude(asset.libraryAssetId, next)
                      : setExclude(asset.libraryAssetId, next)
                  }
                />
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-meta text-ink-mute">
            {maxManual !== null
              ? `补充 ${included.length}/${maxManual} · 取消 ${excluded.length}/${maxManual}`
              : `补充 ${included.length} 条 · 取消 ${excluded.length} 条（上限未知，后端仍会校验）`}
          </span>
          <span className="flex items-center gap-2">
            {/* 兜底出口：补充的原片后来失去引用/换类别时池子解析会失败，
                列表里就点不到那一条，这里给一个不依赖后端解析的清零。 */}
            {(included.length > 0 || excluded.length > 0) && (
              <Button
                size="sm"
                onClick={() => onChange({ includeAssetIds: [], excludeAssetIds: [] })}
              >
                清空补充/取消
              </Button>
            )}
            <Button onClick={onClose}>完成</Button>
          </span>
        </div>
      </div>
    </Modal>
  );
}

function AssetRow({
  asset,
  mode,
  checked,
  disabled,
  tagName,
  onToggle,
}: {
  asset: MixcutPoolAssetOut;
  mode: ExceptionMode;
  checked: boolean;
  disabled: boolean;
  tagName: Map<string, string>;
  onToggle: (next: boolean) => void;
}) {
  const tags = (asset.tagIds ?? []).map((id) => tagName.get(id) ?? id);
  return (
    <li>
      <label
        className={cn(
          'flex cursor-pointer items-center gap-2 px-3 py-2 text-xs hover:bg-panel-soft',
          disabled && 'pointer-events-none opacity-60',
        )}
      >
        <input
          type="checkbox"
          aria-label={`${mode === 'include' ? '补充' : '取消'} ${asset.name}`}
          checked={checked}
          disabled={disabled}
          onChange={(event) => onToggle(event.target.checked)}
        />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-ink" title={asset.name}>
            {asset.name}
          </span>
          <span className="flex flex-wrap items-center gap-1 pt-0.5">
            <span className="text-meta text-ink-mute">
              {asset.folderName ? `目录：${asset.folderName}` : '未归档'}
            </span>
            {tags.slice(0, 3).map((tag) => (
              <Chip key={tag}>{tag}</Chip>
            ))}
            {tags.length > 3 && (
              <span className="text-meta text-ink-mute">+{tags.length - 3}</span>
            )}
          </span>
        </span>
        {!asset.inScope && (
          <Chip tone="brand">范围外</Chip>
        )}
      </label>
    </li>
  );
}