import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Library, Upload } from 'lucide-react';
import { Button, Chip, CoverImage, Modal, SearchInput, Select, Skeleton } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import type { LibraryAssetKind, LibraryAssetOut } from '@/shared/api/schema';
import { useLibrarySelection, useLibraryTags } from '../api/library.queries';
import { selectableTags, tagLabel } from '../model/tagTree';
import { KIND_LABEL, displayName, viewQuery } from '../model/types';

export interface LibraryPickerProps {
  open: boolean;
  title?: string;
  /** 单选用于「挑一张参考图」，多选用于「参考素材列表」 */
  multiple?: boolean;
  /** 只让某几类出现在候选里；不传 = 默认那几类 */
  kinds?: LibraryAssetKind[];
  /** 已选 id：打开时回显 */
  value?: string[];
  /**
   * 已选项的完整对象（可选）。
   *
   * 只有 id 时，**翻页/搜索后看不到的已选项会在确认时凭空消失**：`picked` 里没有它，
   * 调用方拿到的数组就缺一项，于是「解绑了」这件事被当成用户的意图。文本引用那条链
   * 更严重——数组顺序就是 `{{Text N}}` 的编号顺序，少一项会让后面的编号整体前移。
   * 传了它就按 `value` 的顺序原样带回。
   */
  valueItems?: LibraryAssetOut[];
  /**
   * 返回非空字符串 = 这一项**不可选**，字符串就是原因（就地显示）。
   *
   * 为什么不是「传一组禁用 id」：原因只有调用方知道。只给 id 的话组件只能
   * 写一句「不可用」，用户看不出为什么不给选 —— 而这里的原因正是他需要的
   * 下一步（「已在封装「6036 黑」里」）。
   */
  unavailableReason?: (asset: LibraryAssetOut) => string | null;
  /**
   * 打开本地上传的动作；**不传就完全不渲染这个入口**。
   *
   * 上传属于调用方的业务（从哪来到哪去、收哪些类型），通用选择器只负责
   * 把「用户点了上传」这件事交回去 —— 不把混剪/封装的判断写进来。
   */
  onUpload?: () => void;
  /** 有值时上传按钮禁用，字符串就是原因（title + 无障碍说明） */
  uploadDisabledReason?: string;
  /**
   * 受控的「追加到已选」。`open` 只在打开时用 `valueItems` 播种一次，
   * 上传弹窗关掉后选择器还开着 —— 新素材要进已选只能走这条受控通道：
   * 用 `revision` 触发（不用数组引用，否则每次渲染都可能重新注入），
   * 按 id 合并、只增不减。
   *
   * **仅用于多选（`multiple`）**：单选是「换一个」，一次注入多个没有意义，
   * 组件在单选下会直接忽略它。
   */
  selectionAdditions?: {
    assets: LibraryAssetOut[];
    /** 每次有新资产要注入时递增 */
    revision: number;
  };
  /**
   * 在筛选行增加「资产库标签」单选下拉（**可选能力**，默认关闭）。
   *
   * 只在需要按标签挑素材的调用方（混剪素材库）打开；其它选择器不渲染，
   * 也不请求标签词表 —— 它们没有「按资产库标签收窄候选」的业务语义。
   * 单一标签、不展示计数：计数会与调用方自己的候选口径打架。
   */
  enableTagFilter?: boolean;
  /**
   * 在筛选行增加「全选本页 / 取消全选本页」（**可选能力**，默认关闭）。
   *
   * 只作用于**当前页的可选卡片**：翻页后按钮按新页重算，已选靠 `picked`
   * 累计；不可选（`unavailableReason`）的卡片不参与。
   */
  enableSelectAll?: boolean;
  /**
   * 一次最多能确认多少条。超出时整次操作不生效（不会先加一半），
   * 并在底部给出 `role="alert"` 提示；确认按钮同时禁用。
   *
   * 由调用方传入：选择器不知道下游接口的上限（混剪入库是 200 条）。
   */
  maxSelection?: number;
  /**
   * 这些原片 id 不出现在候选里（调用方按「目标位置已添加」下推的排除集合）。
   *
   * 服务端排除而不是前端过滤当前页：否则 `total` 与分页仍按未排除的算，
   * 会出现数字虚高、最后一页空掉。空数组 = 不排除。
   */
  excludeLibraryAssetIds?: string[];
  /**
   * 排除集合还在读取时置 true：此时**不发**候选请求（显示骨架），
   * 避免先闪出一屏马上要消失的重复项。默认 false，行为与以前一致。
   */
  excludeLoading?: boolean;
  /**
   * 列表上方的一行说明（已隐藏 N 条 / 超过预过滤上限的降级说明 / 读取失败）。
   *
   * 只要调用方**传了字符串**（哪怕是空串）就保留这一行的位置：
   * 异步结果到达时不会把下面的网格整体下推。不传 = 不渲染，其它调用点不受影响。
   */
  filterNote?: string;
  /**
   * 自定义「没有候选」的空态文案（调用方知道为什么空：例如目标位置已全部加入）。
   * 关键词 / 标签筛选的空态优先于它 —— 那两种情况用户还能改筛选条件。
   */
  emptyDescription?: string;
  onClose: () => void;
  onConfirm: (assets: LibraryAssetOut[]) => void;
}

/** 未显式传 `kinds` 时的候选类型：文本资产是给提示词占位符用的，默认不进选择器 */
const DEFAULT_KINDS: LibraryAssetKind[] = ['video', 'image', 'audio'];

/**
 * 资产库选择器：给模板库 / 生图 / 工作台挑素材用。
 *
 * 只打 `GET /library/selection`（硬过滤 `state=active`）：草稿与回收站里的东西
 * 绝不能进生成任务，所以这不是一个可以从前端关掉的筛选参数。
 *
 * 选中项按 **id → 资产** 存在本地：确认时要把名称一起带回去（调用方要显示
 * 「已选 3 项：主视觉、产品图…」），只回 id 就得再查一次。
 *
 * 类型口径：`kinds` 未传时默认只给「成片 / 图片 / 音频」，**排除 text**。
 * 只有调用方显式把 `'text'` 放进 `kinds`（文本引用选择器）才会显示文本资产，
 * 否则图片/视频/参考图选择器不会因为后端多返回一种类型就混进文本。
 */
export function LibraryPicker({
  open,
  title = '从资产库选择',
  multiple = true,
  kinds,
  value,
  valueItems,
  unavailableReason,
  onUpload,
  uploadDisabledReason,
  selectionAdditions,
  enableTagFilter = false,
  enableSelectAll = false,
  maxSelection,
  excludeLibraryAssetIds,
  excludeLoading = false,
  filterNote,
  emptyDescription,
  onClose,
  onConfirm,
}: LibraryPickerProps) {
  const [keyword, setKeyword] = useState('');
  const [kind, setKind] = useState('');
  const [tagId, setTagId] = useState('');
  const [page, setPage] = useState(1);
  const [picked, setPicked] = useState<Record<string, LibraryAssetOut>>({});
  /* 超上限的提示：操作被整次拦下时才有值；成功的勾选/取消会清掉它 */
  const [limitMessage, setLimitMessage] = useState('');
  const debounced = useDebouncedValue(keyword, 250);

  /* 打开那一刻要把 `valueItems` 铺进 picked，而这个 useEffect 只认 `open`：
     直接把 valueItems 写进依赖，调用方每次渲染都新建一个数组，会把用户刚点的
     选择重置掉。用 ref 拿「最新的一份」，只在真的打开时才读。 */
  const seed = useRef(valueItems);
  useEffect(() => {
    seed.current = valueItems;
  }, [valueItems]);

  /* kinds 只有一个时把类型下发给服务端：前端过滤会让 total 与分页对不上，
     文本资产排在图片后面时可能翻好几页都看不到。 */
  const singleKind = kinds?.length === 1 ? kinds[0] : undefined;
  /* 标签词表与候选列表同一口径（全部可见集 + 单类型 + 封装成员）：词表里出现
     的标签必须真能筛出东西。只有调用方开启了标签筛选、且选择器打开时才请求。 */
  const tagScope = useMemo(
    () => ({
      ...viewQuery('all'),
      ...(singleKind ? { kind: singleKind } : {}),
      includePackMembers: true,
    }),
    [singleKind],
  );
  const {
    data: tagRows,
    isPending: tagsPending,
    isError: tagsError,
  } = useLibraryTags(tagScope, { enabled: open && enableTagFilter });

  const query = useLibrarySelection({
    keyword: debounced || undefined,
    kind: kind || singleKind || undefined,
    /* 单选标签：选择器内的口径比资产库页简单一级 —— 这里是「收窄候选」，
       不是按维度组合筛选，至多一个 id。 */
    ...(tagId ? { tagIds: [tagId] } : {}),
    /* 服务端排除「已在该位置」：total 与分页跟着变，不能前端滤当前页。 */
    ...(excludeLibraryAssetIds?.length
      ? { excludeLibraryAssetIds }
      : {}),
    page,
    pageSize: 24,
    /* 排除集合还没回来时先别查候选：否则会闪出一屏马上要消失的重复项。 */
    enabled: !excludeLoading,
  });

  useEffect(() => {
    if (!open) return;
    setKeyword('');
    setKind('');
    setTagId('');
    setPage(1);
    setLimitMessage('');
    // 已选项的完整对象先铺进去：翻页 / 搜索之后看不到的项也必须留在结果里，
    // 否则确认时它凭空消失，调用方只能当成「用户解绑了」——文本引用那条链
    // 还会因此把后面的 {{Text N}} 整体前移。
    setPicked(Object.fromEntries((seed.current ?? []).map((item) => [item.id, item])));
  }, [open]);

  /* 受控追加（见 `selectionAdditions`）：只能在 `revision` 变化时合并一次。
     effect 不依赖 `assets` 数组本身——调用方每次渲染都会新建它，放进来会把
     用户刚取消的勾选重新注入回去。读 ref 里的最新一份即可。 */
  const additions = useRef(selectionAdditions);
  useEffect(() => {
    additions.current = selectionAdditions;
  }, [selectionAdditions]);
  const appliedRevision = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!open) {
      // 关掉即忘：页面会清掉上一轮的注入，重新打开再按新的 revision 算
      appliedRevision.current = undefined;
      return;
    }
    // 单选是「换一个」：批量注入没有语义，直接忽略（见 `selectionAdditions`）
    if (!multiple) return;
    const revision = selectionAdditions?.revision;
    if (revision === undefined || revision === appliedRevision.current) return;
    appliedRevision.current = revision;
    const injected = additions.current?.assets ?? [];
    setPicked((previous) => {
      const next: Record<string, LibraryAssetOut> = { ...previous };
      for (const item of injected) next[item.id] = item;
      return next;
    });
    /* 刚上传的素材要能在当前列表里被看见：清掉类型/标签筛选与搜索、回到第 1 页。
       只在这里做——用户自己的筛选习惯不由这个 effect 改。 */
    setPage(1);
    setKeyword('');
    setKind('');
    setTagId('');
  }, [open, selectionAdditions?.revision, multiple]);

  const items = useMemo(() => {
    const list = query.data?.items ?? [];
    const allowed = kinds?.length ? kinds : DEFAULT_KINDS;
    return list.filter((item) => allowed.includes(item.kind));
  }, [query.data?.items, kinds]);

  /* 已选 id 里可能有不在当前页的条目：等它们出现在结果里时补进 picked，
     这样「确认」返回的名称不会丢；找不到的（已删/不可见）就没法带了。 */
  useEffect(() => {
    if (!value?.length) return;
    setPicked((previous) => {
      const next = { ...previous };
      for (const item of items) {
        if (value.includes(item.id) && !next[item.id]) next[item.id] = item;
      }
      return next;
    });
  }, [items, value]);

  const chosen = useMemo(() => {
    const loaded = Object.values(picked);
    // 单选就是「换一个」，顺序没有意义
    if (!multiple) return loaded;
    const order = value ?? [];
    const known = new Set(order);
    // 已选的按 `value` 的顺序排：那是「已经定下来的编号」，不能被后点进来的挤乱
    const preserved = order
      .map((id) => picked[id])
      .filter((item): item is LibraryAssetOut => !!item);
    return [...preserved, ...loaded.filter((item) => !known.has(item.id))];
  }, [picked, value, multiple]);

  /* 全选只覆盖「当前页能选的」：不可选（已在该位置等）的不参与。
     跨页累计由 `picked` 承担，这里不缓存别的页的结果。 */
  const selectableItems = useMemo(
    () => items.filter((item) => !(unavailableReason?.(item) ?? null)),
    [items, unavailableReason],
  );
  const allPageSelected =
    multiple && selectableItems.length > 0 && selectableItems.every((item) => !!picked[item.id]);
  /* 翻页/换筛选时 hook 会先给上一页的占位数据：这段窗口里「全选本页」选中的
     是屏幕上的旧页，不是请求中的新页。宁可禁用，也不把选择记到错页上。 */
  const pageStale = query.isPlaceholderData === true;
  const limitText =
    maxSelection != null ? `最多一次加入 ${maxSelection} 条，请先取消部分已选` : '';

  const toggle = (asset: LibraryAssetOut) => {
    if (!picked[asset.id] && maxSelection != null && Object.keys(picked).length >= maxSelection) {
      /* 超出上限整次不生效：不先加一半，也不把已选的挤出去 */
      setLimitMessage(limitText);
      return;
    }
    setLimitMessage('');
    setPicked((previous) => {
      if (previous[asset.id]) {
        const next = { ...previous };
        delete next[asset.id];
        return next;
      }
      return multiple ? { ...previous, [asset.id]: asset } : { [asset.id]: asset };
    });
  };

  const toggleAllPage = () => {
    // 按钮此时是禁用的；留一道防线防止「加载中」或「旧页」被整页选中
    if (excludeLoading || pageStale) return;
    if (allPageSelected) {
      /* 取消只移除当前页：别的页勾过的不能被顺手清掉 */
      setPicked((previous) => {
        const next = { ...previous };
        for (const item of selectableItems) delete next[item.id];
        return next;
      });
      setLimitMessage('');
      return;
    }
    const additions = selectableItems.filter((item) => !picked[item.id]);
    if (maxSelection != null && Object.keys(picked).length + additions.length > maxSelection) {
      setLimitMessage(limitText);
      return;
    }
    setLimitMessage('');
    setPicked((previous) => {
      const next = { ...previous };
      for (const item of additions) next[item.id] = item;
      return next;
    });
  };

  const totalPages = Math.max(1, Math.ceil((query.data?.total ?? 0) / 24));

  /* 只列能打标的叶子标签；不带任何计数（计数口径属于调用方，选择器不背书）。 */
  const tagOptions = tagsPending
    ? [{ value: '', label: '正在读取标签…' }]
    : tagsError
      ? [{ value: '', label: '标签词表加载失败' }]
      : [
          { value: '', label: '全部标签' },
          ...selectableTags(tagRows ?? []).map((tag) => ({
            value: tag.id,
            label: tagLabel(tag),
          })),
        ];
  /* 超上限可能来自回显（valueItems 已经多于上限），不只是这一次点击 */
  const overLimit = maxSelection != null && chosen.length > maxSelection;
  const alertText = overLimit ? limitText : limitMessage;

  return (
    <Modal open={open} onClose={onClose} title={title} width={760}>
      <div className="space-y-3 p-4.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-[220px]">
            <SearchInput
              value={keyword}
              onChange={(event) => {
                setKeyword(event.target.value);
                setPage(1);
              }}
              placeholder="搜索名称…"
              aria-label="搜索素材"
            />
          </div>
          <div className="w-[120px]">
            <Select
              options={[
                { value: '', label: '全部类型' },
                ...(kinds ?? DEFAULT_KINDS).map((item) => ({
                  value: item,
                  label: KIND_LABEL[item],
                })),
              ]}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value);
                setPage(1);
              }}
              aria-label="类型筛选"
            />
          </div>
          {/* 词表为空就不摆一个只有「全部标签」的空控件；加载中/失败时保留，
              用一个禁用的下拉把原因说出来，且不阻塞下面的素材选择。 */}
          {enableTagFilter && (tagsPending || tagsError || (tagRows?.length ?? 0) > 0) && (
            <div className="w-[160px]">
              <Select
                options={tagOptions}
                value={tagId}
                onChange={(event) => {
                  setTagId(event.target.value);
                  setPage(1);
                }}
                disabled={tagsPending || tagsError}
                title={tagsError ? '标签词表加载失败，可继续按名称或类型筛选' : undefined}
                aria-label="资产库标签"
              />
            </div>
          )}
          <Chip tone={chosen.length ? 'primary' : 'default'}>已选 {chosen.length}</Chip>
          {/* 始终占位：骨架期就渲染（无可选卡片 / 翻页占位时禁用），
              数据到达时不会因为按钮突然出现而把筛选行撑高一行。 */}
          {enableSelectAll && multiple && (
            <Button
              size="sm"
              variant="ghost"
              disabled={excludeLoading || pageStale || selectableItems.length === 0}
              onClick={toggleAllPage}
            >
              {allPageSelected ? '取消全选本页' : '全选本页'}
            </Button>
          )}
          <span className="ml-auto text-meta text-ink-mute">只显示在库素材</span>
        </div>

        {/* 传了字符串就占住这一行（空串也占）：异步提示到达时不把网格下推。
            不传则该行不存在，其它调用点的布局与以前完全一致。 */}
        {filterNote !== undefined && (
          <p className="min-h-[16px] text-micro text-ink-mute">{filterNote}</p>
        )}

        {/* 加载态优先于缓存与错误：`excludeLoading` 期间查询是禁用的，
            但 React Query 会保留上一屏 data（isPending=false）。只按 isPending
            分支会把「无 exclude」的缓存卡片当成可选项渲染出来 —— 用户能在
            「正在读取该位置」的窗口里选中已添加项。加载中一律只出骨架。 */}
        {excludeLoading || query.isPending ? (
          <div
            role="status"
            aria-label="正在加载候选素材"
            aria-busy="true"
            className="grid grid-cols-[repeat(auto-fill,minmax(120px,1fr))] gap-2"
          >
            {Array.from({ length: 8 }).map((_, index) => (
              <Skeleton key={index} className="h-[112px]" />
            ))}
          </div>
        ) : query.isError ? (
          /* 失败不能伪装成「库里没有」：403（缺 library:read）与网络错误都要说清并给重试 */
          <div
            role="alert"
            className="flex flex-col items-center gap-2 rounded-lg bg-panel-soft px-3 py-10 text-ink-mute"
          >
            <span className="text-center text-meta">
              {query.error instanceof Error ? query.error.message : '素材加载失败，请稍后重试'}
            </span>
            <Button size="sm" variant="ghost" onClick={() => void query.refetch()}>
              重试
            </Button>
          </div>
        ) : items.length ? (
          <div className="grid max-h-[340px] grid-cols-[repeat(auto-fill,minmax(120px,1fr))] gap-2 overflow-auto pr-1">
            {items.map((asset) => {
              const active = !!picked[asset.id];
              const blocked = unavailableReason?.(asset) ?? null;
              return (
                <button
                  key={asset.id}
                  type="button"
                  disabled={!!blocked}
                  onClick={() => toggle(asset)}
                  aria-pressed={active}
                  title={blocked ?? undefined}
                  className={cn(
                    'relative rounded-lg border p-1.5 text-left transition',
                    blocked
                      ? 'cursor-not-allowed border-line-soft bg-panel opacity-55'
                      : active
                        ? 'border-primary bg-primary-soft/40 ring-2 ring-primary/15'
                        : 'border-line-soft bg-panel hover:border-line-strong',
                  )}
                >
                  {asset.kind === 'text' ? (
                    /* 文本资产没有缩略图，用摘要画文字卡，别去请求 /thumbnail 落一张破图 */
                    <div className="flex aspect-[4/3] flex-col overflow-hidden rounded-md bg-panel-soft p-1.5">
                      <span className="line-clamp-4 whitespace-pre-wrap break-words text-micro leading-[14px] text-ink-soft">
                        {asset.textExcerpt?.trim() || '（空文本）'}
                      </span>
                    </div>
                  ) : (
                    <CoverImage src={asset.coverUrl ?? undefined} seed={asset.id} className="aspect-[4/3] rounded-md" />
                  )}
                  <div className="mt-1 truncate text-meta text-ink">{displayName(asset.name)}</div>
                  {/* 不可选时说原因，不说类型：这时「它是什么」不重要，
                      「为什么不能选」才是用户要的下一句。 */}
                  <div className={cn('truncate text-micro', blocked ? 'text-warn-deep' : 'text-ink-mute')}>
                    {blocked ?? KIND_LABEL[asset.kind]}
                  </div>
                  {active && !blocked && (
                    <span className="absolute right-1.5 top-1.5 grid size-[18px] place-items-center rounded-full bg-primary text-white">
                      <Check size={11} />
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        ) : (
          <div className="flex flex-col items-center gap-1.5 rounded-lg bg-panel-soft px-3 py-10 text-ink-mute">
            <Library size={22} />
            <span className="text-meta">
              {debounced
                ? '没有匹配的素材'
                : tagId
                  ? '该标签下没有可加入的素材'
                  : (emptyDescription ?? '资产库里还没有可用素材')}
            </span>
          </div>
        )}

        {totalPages > 1 && (
          <div className="flex items-center justify-center gap-2">
            <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              上一页
            </Button>
            <span className="text-meta text-ink-mute">
              {page} / {totalPages}
            </span>
            <Button
              size="sm"
              variant="ghost"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
            >
              下一页
            </Button>
          </div>
        )}

        <div className="flex items-center gap-1.5 border-t border-line-soft pt-3">
          {onUpload && (
            <Button
              size="sm"
              variant="ghost"
              icon={<Upload size={13} />}
              disabled={!!uploadDisabledReason}
              /* 禁用时仍要有解释：只把按钮灰掉，用户不知道缺哪一步 */
              title={uploadDisabledReason}
              aria-label={uploadDisabledReason ? `本地上传（${uploadDisabledReason}）` : undefined}
              onClick={onUpload}
            >
              本地上传
            </Button>
          )}
          <span className="min-w-0 flex-1 truncate text-meta text-ink-mute">
            {chosen.length ? chosen.map((item) => item.name).join('、') : '还没有选择'}
          </span>
          {/* 超限提示贴在确认按钮旁：用户刚刚的勾选/全选没有生效，原因与下一步都在这里 */}
          {alertText && (
            <span role="alert" className="shrink-0 text-micro text-warn-deep">
              {alertText}
            </span>
          )}
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={!chosen.length || overLimit}
            onClick={() => {
              onConfirm(chosen);
              onClose();
            }}
          >
            确认选择
          </Button>
        </div>
      </div>
    </Modal>
  );
}
