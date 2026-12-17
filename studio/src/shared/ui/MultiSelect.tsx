import {
  cloneElement,
  isValidElement,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactElement,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { useDropPlacement } from '@/shared/hooks/useDropPlacement';
import { SearchInput } from './SearchInput';

/** 浮层大致高度：列表 196 + 内边距 + 搜索框（开启时约 44）。下方不够就朝上展开。 */
const POPOVER_MIN_SPACE = 250;
/** 开启搜索时的额外高度：方向判断要把它算进去，否则浮层底部会溢出视口。 */
const SEARCH_EXTRA_SPACE = 44;

/** 浮层渲染到 body 时的层级：必须高于 Modal 的 Z_BASE(100) + 栈位偏移，
    否则在弹窗里展开的浮层会被弹窗自己盖住。 */
const POPOVER_Z_INDEX = 300;

export interface MultiSelectOption {
  value: string;
  label: string;
  /** 第二行说明：角色显示标识，分组显示小组说明 */
  description?: string;
  /** 右上角小标记，如「超管」「内置」 */
  badge?: string;
  /** 子选项（如二级标签）：有子项的选项是一级分组头，可折叠/展开，自身仍可勾选 */
  children?: MultiSelectOption[];
}

export interface MultiSelectProps {
  options: MultiSelectOption[];
  value: string[];
  onChange: (values: string[]) => void;
  /** 未选择时收起态的文案 */
  placeholder?: string;
  /** 一个选项都没有时的空态文案 */
  emptyText?: string;
  /**
   * 空态里的行动入口。
   *
   * 空态文案本身是个**死角**：告诉用户「还没有角色，请先去另一个页签创建」，
   * 却不给路。`emptyAction` 把那个入口直接摆出来 —— 死胡同里必须留个门。
   *
   * 点完这个入口，浮层会**自动收起**（见 `closeOnEmptyAction` 的处理）：
   * 浮层开着的时候它会抢走 Escape 键（用户以为关的是刚开的弹窗，
   * 结果只是收起了下拉），而且它盖在新建弹窗下面，看着像没反应。
   * 收起动作注入在 `onClick` 里 —— 不能提前到 `pointerdown`，
   * 那一刻按钮还没收到 click，浮层一关按钮就被卸载，click 永远不触发。
   */
  emptyAction?: ReactNode;
  disabled?: boolean;
  /** 关联 FormField 的 label（label 点击会聚焦这个按钮） */
  id?: string;
  /** 可访问名；不传则用收起态文本 */
  ariaLabel?: string;
  /**
   * 展开后在选项列表**上方**显示搜索框。
   *
   * 默认关：多数组合只有几项（角色、小组），搜索框纯占地方。
   * 标签词表几十条时才值得开 —— 调用点自己知道自己的规模。
   * 搜索只过滤候选，不改选中：输入关键字时已选的那几项仍保持勾选。
   */
  searchable?: boolean;
  /** 搜索框占位文字；传了 searchable 才有意义 */
  searchPlaceholder?: string;
}

/**
 * 多选下拉：收起时是一行，展开后是带复选框的选项列表。
 *
 * 为什么不直接用原生 `<select multiple>`：它在浏览器里渲染成固定高度列表框，
 * 既不是「下拉」，也没法给每项带上第二行说明。而建号弹窗里角色需要多选，
 * 又要把原来占半屏的复选框长列表收起来。
 *
 * **浮层方向按空间自适应**：默认向下展开；下方放大约 250px 时向上翻。
 * 原先写死向下，在「贴底部的批量栏」里展开后整块落在视口外，用户只看到一条
 * 被裁掉的边——控件明明在那里，就是点不到。
 *
 * 组件只管「选哪些」，不认识角色或小组；选项由调用方从服务端数据映射。
 */
export function MultiSelect({
  options,
  value,
  onChange,
  placeholder = '请选择',
  emptyText = '暂无可选项',
  emptyAction,
  disabled = false,
  id,
  ariaLabel,
  searchable = false,
  searchPlaceholder = '搜索…',
}: MultiSelectProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  /* 展开的一级分组 value；默认全部收起，搜索时命中项自动展开 */
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const rootRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const restoreFocus = useRef(false);
  const listId = useId();
  /* 浮层朝上还是朝下：量出来的，不是声明的。贴底的批量栏里朝下展开会落到视口外
     （只看得到一条边）。方向逻辑在 `useDropPlacement` 里，模板封装的 @ 候选面板
     用的是同一份 —— 两份实现漂移就是「同一个浮层两个页面表现不一样」。 */
  const { side, space } = useDropPlacement(
    rootRef,
    listRef,
    open,
    POPOVER_MIN_SPACE + (searchable ? SEARCH_EXTRA_SPACE : 0),
  );
  const dropUp = side === 'top';

  /* 浮层用 Portal 渲染到 body（见下方 JSX），所以不能靠 `absolute` 挂在 root 上 ——
     Modal 内容区是 `overflow-auto`，祖先的裁剪会把浮层切掉（资产库上传弹窗里
     下拉框只露出半截）。这里自己记住锚点的视口坐标，用 `fixed` 定位绕开所有祖先。
     useDropPlacement 只回答方向/剩余空间，不含坐标；它还要给模板 @ 候选面板用，
     不为一个调用点改返回形状。 */
  const [anchorRect, setAnchorRect] = useState<DOMRect | null>(null);
  useLayoutEffect(() => {
    if (!open) {
      setAnchorRect(null);
      return undefined;
    }
    const measure = () => {
      const rect = rootRef.current?.getBoundingClientRect();
      if (rect) setAnchorRect(rect);
    };
    measure();
    window.addEventListener('scroll', measure, true);
    window.addEventListener('resize', measure);
    return () => {
      window.removeEventListener('scroll', measure, true);
      window.removeEventListener('resize', measure);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      /* Portal 出去的浮层不在 rootRef 里 —— 不把 listRef 也算进来，
         点 checkbox 会被当成「点在外面」，浮层当场收起，一个都选不上。 */
      if (!rootRef.current?.contains(target) && !listRef.current?.contains(target)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        restoreFocus.current = true;
        setOpen(false);
      }
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open]);

  /* 打开后焦点要进浮层：portal 挂在 body 末尾，留在触发按钮上再按 Tab
     会跳过整个列表（或者跑到页面末尾）。 */
  useEffect(() => {
    if (!open) return undefined;
    const timer = window.setTimeout(() => {
      const target = searchable
        ? searchRef.current
        : listRef.current?.querySelector<HTMLElement>('input:not([disabled])');
      target?.focus();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open, searchable]);

  useEffect(() => {
    if (open || !restoreFocus.current) return;
    restoreFocus.current = false;
    triggerRef.current?.focus();
  }, [open]);

  const findOption = (items: MultiSelectOption[], target: string): MultiSelectOption | undefined => {
    for (const option of items) {
      if (option.value === target) return option;
      const child = option.children ? findOption(option.children, target) : undefined;
      if (child) return child;
    }
    return undefined;
  };
  const labelOf = (item: string) => findOption(options, item)?.label ?? item;
  const selectedLabels = value.map(labelOf);
  // 收起态只占一行：多选时不把所有名字铺出来（否则弹窗会被撑变形），
  // 完整清单放 title，hover 即可看到。
  const summary =
    value.length === 0
      ? placeholder
      : value.length === 1
        ? selectedLabels[0]
        : `已选 ${value.length} 项`;

  const toggle = (item: string) => {
    onChange(value.includes(item) ? value.filter((v) => v !== item) : [...value, item]);
  };
  const toggleGroup = (groupValue: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(groupValue)) next.delete(groupValue);
      else next.add(groupValue);
      return next;
    });
  };

  /* 空态动作点完要收起浮层。收起逻辑注入到子元素的 `onClick` 里：
     不能靠 `pointerdown`（那时 click 还没发生，按钮会随浮层一起被卸载），
     也不能靠外层 div 的冒泡（a11y 规则不允许 div 带 click 处理器）。
     调用方给的 `onClick` 保留 —— 收起是**追加**行为，不是替换。 */
  const emptyActionNode = useMemo(() => {
    if (!emptyAction || !isValidElement(emptyAction)) return emptyAction;
    const element = emptyAction as ReactElement<{ onClick?: (event: React.MouseEvent) => void }>;
    const original = element.props.onClick;
    return cloneElement(element, {
      onClick: (event: React.MouseEvent) => {
        original?.(event);
        setOpen(false);
      },
    });
  }, [emptyAction]);

  /* 打开时量一次可用空间再决定方向，而不是靠调用方传 placement：
     同一个组件在批量栏（贴底）和详情弹窗（页面中部）要用不同方向，量比重申可靠。
     估算高度 = 列表 196 + 内边距 + 新建行，取 250。 */
  const toggleOpen = () => {
    /* 每次展开都从空查询开始：上次搜的关键字留在框里，下次打开只看到
       那一两条，会以为标签只剩这些了。 */
    if (searchable) setQuery('');
    if (!open) {
      /* 重新打开时自动展开含已选子项的分组，免得已选内容藏在收起的分组里 */
      setExpanded((current) => {
        const next = new Set(current);
        for (const option of options) {
          if (option.children?.some((child) => value.includes(child.value))) {
            next.add(option.value);
          }
        }
        return next;
      });
    }
    setOpen(!open);
  };

  const keyword = query.trim().toLowerCase();
  const matchesOption = (option: MultiSelectOption) =>
    option.label.toLowerCase().includes(keyword) ||
    (option.description ?? '').toLowerCase().includes(keyword);
  const rows: Array<{
    option: MultiSelectOption;
    depth: number;
    hasChildren: boolean;
    expanded: boolean;
  }> = [];
  if (keyword) {
    /* 搜索时按「自身或子项命中」筛分组；命中的分组临时展开，不受折叠状态影响 */
    for (const option of options) {
      const children = option.children ?? [];
      const selfMatch = matchesOption(option);
      const matchingChildren = children.filter((child) => selfMatch || matchesOption(child));
      if (!selfMatch && matchingChildren.length === 0) continue;
      const hasChildren = children.length > 0;
      rows.push({option, depth: 0, hasChildren, expanded: hasChildren});
      for (const child of matchingChildren) {
        rows.push({option: child, depth: 1, hasChildren: false, expanded: false});
      }
    }
  } else {
    for (const option of options) {
      const hasChildren = (option.children?.length ?? 0) > 0;
      const groupExpanded = hasChildren && expanded.has(option.value);
      rows.push({option, depth: 0, hasChildren, expanded: groupExpanded});
      if (groupExpanded) {
        for (const child of option.children ?? []) {
          rows.push({option: child, depth: 1, hasChildren: false, expanded: false});
        }
      }
    }
  }

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        id={id}
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-controls={listId}
        disabled={disabled}
        title={selectedLabels.join('、') || undefined}
        onClick={toggleOpen}
        className={cn(
          'flex h-8 w-full items-center gap-1.5 rounded-lg border border-line bg-panel px-2.5 text-left text-xs',
          'transition-colors hover:border-line-strong focus:border-primary-line focus:outline-none focus:ring-2 focus:ring-primary/70',
          'disabled:cursor-not-allowed disabled:bg-panel-soft',
          open && 'border-primary-line',
        )}
      >
        <span className={cn('min-w-0 flex-1 truncate', value.length === 0 && 'text-ink-mute')}>
          {summary}
        </span>
        <ChevronDown
          size={12}
          className={cn('shrink-0 text-ink-mute transition-transform', open && 'rotate-180')}
        />
      </button>

      {open && anchorRect && createPortal(
        <div
          id={listId}
          ref={listRef}
          role="group"
          aria-label={ariaLabel ?? '选项'}
          data-placement={dropUp ? 'top' : 'bottom'}
          /* fixed 定位：脱离 Modal 的 overflow-auto 祖先，浮层不再被弹窗边框切掉。
             maxHeight 用 hook 量出的那一侧剩余空间封顶，别让它溢出视口。 */
          style={{
            position: 'fixed',
            left: anchorRect.left,
            width: anchorRect.width,
            zIndex: POPOVER_Z_INDEX,
            maxHeight: Math.max(96, space),
            ...(dropUp
              ? { bottom: window.innerHeight - anchorRect.top + 4 }
              : { top: anchorRect.bottom + 4 }),
          } satisfies CSSProperties}
          className="flex flex-col overflow-hidden rounded-lg border border-line bg-panel shadow-pop"
        >
          {searchable && options.length > 0 && (
            <div className="shrink-0 border-b border-line-soft p-1.5">
              <SearchInput
                ref={searchRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={searchPlaceholder}
                aria-label={`搜索${ariaLabel ?? '选项'}`}
              />
            </div>
          )}
          {options.length === 0 || rows.length === 0 ? (
            <div className="px-3 py-4 text-center">
              <p className="text-meta text-ink-mute">
                {options.length === 0
                  ? emptyText
                  : `没有匹配「${query.trim()}」的${ariaLabel ?? '选项'}`}
              </p>
              {options.length === 0 && emptyActionNode && (
                <div className="mt-2 flex justify-center">{emptyActionNode}</div>
              )}
            </div>
          ) : (
            <ul className="min-h-0 flex-1 space-y-0.5 overflow-auto p-1.5">
              {rows.map((row) => {
                const option = row.option;
                const checked = value.includes(option.value);
                if (row.hasChildren) {
                  return (
                    <li key={`group-${option.value}`}>
                      <div
                        className={cn(
                          'flex items-center rounded-lg transition-colors',
                          checked ? 'bg-primary-soft' : 'hover:bg-panel-soft',
                        )}
                      >
                        <button
                          type="button"
                          aria-label={`${row.expanded ? '收起' : '展开'}「${option.label}」`}
                          aria-expanded={row.expanded}
                          onClick={() => toggleGroup(option.value)}
                          className="grid size-7 shrink-0 place-items-center rounded-md text-ink-mute hover:bg-panel hover:text-ink-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                        >
                          <ChevronDown
                            size={12}
                            className={cn('transition-transform', !row.expanded && '-rotate-90')}
                          />
                        </button>
                        <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1.5 pr-2">
                          <input
                            type="checkbox"
                            className="h-3 w-3 shrink-0 accent-primary"
                            checked={checked}
                            disabled={disabled}
                            onChange={() => toggle(option.value)}
                          />
                          <span className="flex min-w-0 flex-1 flex-col">
                            <span className="flex min-w-0 items-center gap-1.5">
                              <span className="truncate text-xs text-ink">{option.label}</span>
                              {option.badge && (
                                <span className="shrink-0 rounded bg-primary-soft px-1 py-px text-micro text-primary">
                                  {option.badge}
                                </span>
                              )}
                            </span>
                            {option.description && (
                              <span className="truncate text-meta text-ink-mute">
                                {option.description}
                              </span>
                            )}
                          </span>
                          {checked && <Check size={12} className="shrink-0 text-primary" />}
                        </label>
                      </div>
                    </li>
                  );
                }
                return (
                  <li key={option.value}>
                    <label
                      className={cn(
                        'flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 transition-colors',
                        row.depth > 0 && 'pl-7',
                        checked ? 'bg-primary-soft' : 'hover:bg-panel-soft',
                      )}
                    >
                      <input
                        type="checkbox"
                        className="h-3 w-3 shrink-0 accent-primary"
                        checked={checked}
                        disabled={disabled}
                        onChange={() => toggle(option.value)}
                      />
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate text-xs text-ink">{option.label}</span>
                          {option.badge && (
                            <span className="shrink-0 rounded bg-primary-soft px-1 py-px text-micro text-primary">
                              {option.badge}
                            </span>
                          )}
                        </span>
                        {option.description && (
                          <span className="truncate text-meta text-ink-mute">
                            {option.description}
                          </span>
                        )}
                      </span>
                      {checked && <Check size={12} className="shrink-0 text-primary" />}
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </div>,
        document.body,
      )}
    </div>
  );
}
