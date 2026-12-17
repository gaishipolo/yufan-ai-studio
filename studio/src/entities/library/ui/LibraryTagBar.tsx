import { useMemo, useState } from 'react';
import { ChevronDown, Settings2, X } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import type { LibraryTagStatOut } from '@/shared/api/schema';
import { sortByCreated, tagLabel } from '@/entities/library/model/tagTree';
import { tagSelection, toggleTagSelection } from '@/shared/lib/tagSelection';
import { Button, Notice } from '@/shared/ui';
import {
  TAG_ACTIVE as ACTIVE,
  TAG_IDLE as IDLE,
  TAG_PILL as PILL,
  TAG_ROW_LABEL as ROW_LABEL,
  TAG_SEARCH_INPUT,
} from '@/shared/ui/tagPill';

export interface LibraryTagBarProps {
  /** 后端已按添加时间排好序；这里再排一次只是防 mock / 旧缓存混进乱序数据 */
  tags: LibraryTagStatOut[];
  /** URL 里选中的 tag id：最多一个维度 + 一个取值（取值默认带着父维度） */
  selected: string[];
  busy?: boolean;
  /** 标签查询失败时显式提示 + 重试，不能伪装成空词表 */
  error?: Error | null;
  onRetry?: () => void;
  /** 交回**完整**的选中数组：容器只负责写 URL，取舍在组件里算 */
  onChange: (next: string[]) => void;
  onClear: () => void;
  /** 有 `library:tag:manage` 时才给管理入口 */
  onManage?: () => void;
  canManage?: boolean;
  /**
   * 展开还是收起（默认展开）。
   *
   * 维度/取值两行不短：它们占掉资产库首屏大半，卡片只剩一行露头。
   * 容器按「有没有已选标签」决定初始状态 —— 有筛选时不该把它藏起来，
   * 没筛选时收起，把版面让给卡片。
   */
  defaultOpen?: boolean;
  /** 不作为筛选项展示的标签 id（如候选集本身）；只影响展示，选中仍按完整词表解析 */
  excludeIds?: string[];
  /** 不显示一级维度行（调用方已经限定在某一档标签范围里） */
  hideTopLevel?: boolean;
  /** 取值行是否随已选维度收窄（默认 true；需要在所有取值间切换时传 false） */
  narrowValues?: boolean;
}

/** 标签筛选条：**两行**，第一行是**维度**（产品 / 画面类型 / 角色），
 * 第二行是**取值**（6036 / 正面图 / 菜菜）。每行的排布都是
 * 「行标题 → 搜索框 → 全部 → 标签胶囊」。
 *
 * **每层最多一个**：一级维度至多一个、二级取值至多一个。
 * 点一级会切换维度并清掉旧取值；点二级会自动选中它的父维度（一级保持高亮），
 * 同级再点另一个会替换；点已选中的二级只取消取值，父维度仍在。
 *
 * 二级行随选中的一级收窄：选了「产品」，二级行只剩产品的取值。
 * 一级行始终列全部维度，换方向不用先清空。每行有自己的搜索框。
 *
 * 计数来自 `GET /library/tags`，后端给的是「自身 + 全部下级」去重后的合计，
 * 与点进去看到的条数一致。
 *
 * **0 条标签彻底隐藏**（2026-12-10 用户拍板）：具体类别与「全部」都只展示
 * 当前 scope 下 `assetCount > 0` 的维度/取值；不提供「N 个 0 条」折叠入口。
 * 标签管理弹窗仍拿完整词表（由容器另行传入）。
 */
export function LibraryTagBar({
  tags,
  selected,
  busy,
  error,
  onRetry,
  onChange,
  onClear,
  onManage,
  canManage,
  defaultOpen = true,
  excludeIds = [],
  hideTopLevel = false,
  narrowValues = true,
}: LibraryTagBarProps) {
  const [topQuery, setTopQuery] = useState('');
  const [secondQuery, setSecondQuery] = useState('');
  const [open, setOpen] = useState(defaultOpen);

  const ordered = useMemo(() => sortByCreated(tags), [tags]);
  /* 选中态与请求仍按**完整词表**解析：0 条行只是不展示，已选标签的父链
     在「已选摘要」里还能读出来（容器会在数据回来后清掉 0 条的已选）。 */
  const selection = useMemo(() => tagSelection(ordered, selected), [ordered, selected]);
  const top = selection.dimensions;
  const second = selection.values;
  const active = selection.activeIds;
  const hasFilterable = ordered.some((tag) => (tag.assetCount ?? 0) > 0);

  function toggle(tag: LibraryTagStatOut) {
    onChange(toggleTagSelection(ordered, selected, tag));
  }

  const excluded = useMemo(() => new Set(excludeIds), [excludeIds]);
  const visibleTop = top.filter(
    (tag) =>
      (tag.assetCount ?? 0) > 0 &&
      !excluded.has(tag.id) &&
      tag.name.includes(topQuery.trim()),
  );
  const secondBase = narrowValues ? second : ordered.filter((tag) => !!tag.parentId);
  const visibleSecond = secondBase.filter(
    (tag) =>
      (tag.assetCount ?? 0) > 0 &&
      !excluded.has(tag.id) &&
      tagLabel(tag).includes(secondQuery.trim()),
  );

  /* 收起时也要看得见「现在筛了什么」：只留一个标题的话，
     用户会以为筛选没生效。 */
  const selectedLabels = selected
    .map((id) => ordered.find((tag) => tag.id === id))
    .filter((tag): tag is LibraryTagStatOut => Boolean(tag))
    .map(tagLabel);

  return (
    <div className="space-y-1.5" role="group" aria-label="标签筛选">
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="inline-flex shrink-0 items-center gap-1 text-body font-semibold text-ink"
        >
          <ChevronDown
            size={12}
            aria-hidden
            className={cn('transition-transform', !open && '-rotate-90')}
          />
          标签筛选
        </button>
        {!open && selectedLabels.length > 0 && (
          <span className="min-w-0 truncate text-body text-ink-mute">
            {selectedLabels.join(' · ')}
          </span>
        )}
        {canManage && onManage && (
          <button
            type="button"
            onClick={onManage}
            className="inline-flex items-center gap-1 rounded-pill border border-line-soft bg-panel-soft px-1.5 py-[2px] text-xs text-ink-soft transition hover:border-primary-line hover:text-primary-deep"
          >
            <Settings2 size={11} /> 管理标签
          </button>
        )}
        {selected.length > 0 && (
          <button
            type="button"
            onClick={onClear}
            className="inline-flex items-center gap-0.5 text-body text-ink-mute hover:text-primary-deep"
          >
            <X size={11} /> 清除筛选
          </button>
        )}
      </div>

      {/* 收起时这两行与空态文案都不画：它们占掉资产库首屏大半，
          卡片只剩一行露头。收起态只留标题、已选摘要与管理/清除入口。 */}
      {open && (
        /* 展开态固定高度 + 内部纵向滚动：标签换行、加载骨架、错误与空态
           都在同一高度的盒子里，切类别时首行卡片不会被上下拖动。
           收起态不渲染这个盒子，保持原高度。 */
        <div
          data-testid="tag-bar-scroll"
          className="h-60 overflow-y-auto overscroll-contain pr-1 sm:h-32"
        >
          <div className="space-y-1.5">
            {error && (
              <Notice tone="error" title="标签加载失败">
                {error.message || '请稍后重试'}
                {onRetry && (
                  <div className="mt-2">
                    <Button size="sm" onClick={onRetry}>
                      重试
                    </Button>
                  </div>
                )}
              </Notice>
            )}
            {busy ? (
              /* 切类别换查询键时 data 会短暂为空：用两行骨架占位，
                 外层固定高度保证不塌陷。 */
              <>
                <SkeletonRow ariaLabel="维度标签" />
                <SkeletonRow ariaLabel="取值标签" />
              </>
            ) : (
              <>
                {/* 行标题用**用户视角的概念**（「维度」/「取值」），不用「一级」「二级」——
                    「一级」「二级」是存储结构的说法：看标签词（「产品」「6036」「正面图」）
                    的人分不出哪行是分类、哪行是内容。

                    单选规则（点别的替换当前、再点取消）并进行标题的 `title`：
                    悬浮才看，常驻版面干净。 */}
                {!hideTopLevel && (
                  <TagRow
                    label="维度"
                    labelHint="单选：点别的维度会替换并清掉已选取值"
                    ariaLabel="维度标签"
                    allLabel="全部标签"
                    query={topQuery}
                    onQuery={setTopQuery}
                    searchLabel="搜索维度标签"
                    allActive={selected.length === 0}
                    onAll={onClear}
                    items={visibleTop}
                    active={active}
                    onToggle={toggle}
                    showParentName={false}
                  />
                )}

                <TagRow
                  label="取值"
                  labelHint="单选：点二级会自动选中父维度；再点取消取值"
                  ariaLabel="取值标签"
                  allLabel="全部标签（取值行）"
                  query={secondQuery}
                  onQuery={setSecondQuery}
                  searchLabel="搜索取值标签"
                  allActive={selected.length === 0}
                  onAll={onClear}
                  items={visibleSecond}
                  active={active}
                  onToggle={toggle}
                  showParentName
                />

                {!error && !hasFilterable && (
                  <p className="text-body text-ink-mute">
                    {tags.length === 0
                      ? '还没有标签，给素材打标后会出现在这里'
                      : '暂无可筛选标签'}
                  </p>
                )}
                {!error && hasFilterable && !second.length && (
                  <p className="text-xs text-ink-mute">还没有取值标签</p>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

/** 标签加载骨架：两行的行高与真实行一致（min-h-[30px]），切换类别不塌陷。 */
function SkeletonRow({ ariaLabel }: { ariaLabel: string }) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      aria-busy="true"
      data-testid="tag-skeleton-row"
      className="flex min-h-[30px] flex-wrap items-center gap-1.5"
    >
      <span className={ROW_LABEL} />
      <span className="h-[26px] w-20 animate-pulse rounded-pill bg-panel-soft" />
      <span className="h-[26px] w-14 animate-pulse rounded-pill bg-panel-soft" />
      <span className="h-[26px] w-24 animate-pulse rounded-pill bg-panel-soft" />
    </div>
  );
}

interface TagRowProps {
  label: string;
  /** 这一行的**组合语义**（并进 `title`，悬浮才看 —— 它约束的是这一行）。 */
  labelHint?: string;
  /** 稳定的分组名（第二、三行标题会随当前上级变化，不能拿它当 aria-label） */
  ariaLabel: string;
  allLabel: string;
  query: string;
  onQuery: (value: string) => void;
  searchLabel: string;
  allActive: boolean;
  onAll: () => void;
  items: LibraryTagStatOut[];
  active: Set<string>;
  onToggle: (tag: LibraryTagStatOut) => void;
  showParentName: boolean;
}

function TagRow({
  label,
  labelHint,
  ariaLabel,
  allLabel,
  query,
  onQuery,
  searchLabel,
  allActive,
  onAll,
  items,
  active,
  onToggle,
  showParentName,
}: TagRowProps) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className="flex min-h-[30px] flex-wrap items-center gap-1.5"
    >
      <span className={ROW_LABEL} title={labelHint ?? label}>
        {label}
      </span>
      <input
        type="search"
        value={query}
        onChange={(event) => onQuery(event.target.value)}
        aria-label={searchLabel}
        placeholder="搜索…"
        className={TAG_SEARCH_INPUT}
      />
      <button
        type="button"
        onClick={onAll}
        aria-label={allLabel}
        aria-pressed={allActive}
        title="清空所有层级的标签筛选"
        className={cn(PILL, allActive ? ACTIVE : IDLE)}
      >
        全部
      </button>
      {items.map((tag) => {
        const count = tag.assetCount ?? 0;
        const isActive = active.has(tag.id);
        /* 显示用短名，悬停说明用完整路径（用户 2026-11-17 拍板）：
           胶囊上写「正面图 / 正面图 / 正面图」这种前缀太丑，
           但鼠标移上去仍要看得见它挂在哪条轴上。 */
        const text = tag.name;
        const full = showParentName ? tagLabel(tag) : tag.name;
        return (
          <button
            key={tag.id}
            type="button"
            onClick={() => onToggle(tag)}
            aria-pressed={isActive}
            title={`筛选「${full}」· 当前范围 ${count} 条`}
            className={cn(PILL, isActive ? ACTIVE : IDLE)}
          >
            <span className="max-w-[150px] truncate">{text}</span>
            <span
              className={cn(
                'min-w-[18px] rounded-xs px-1 text-center text-xs tabular-nums',
                isActive ? 'bg-white/25 text-white' : 'bg-panel text-ink-mute',
              )}
            >
              {count}
            </span>
          </button>
        );
      })}
    </div>
  );
}
