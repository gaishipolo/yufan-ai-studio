import { useEffect, useId, useRef } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { ChevronDown } from 'lucide-react';
import { can } from '@/shared/access/evaluate';
import { useSubject } from '@/shared/access/use-access';
import { cn } from '@/shared/lib/cn';
import { isPathActive } from '@/shared/lib/path';
import { useStickyFitHeight } from '@/shared/hooks/useStickyFitHeight';
import { Slot } from '@/shared/registry/Slot';
import { useRegistry } from '@/shared/registry/use-registry';
import { navGroupsForProduct, productForPath } from '@/shared/registry/products';
import type { NavGroup, ResolvedNavItem } from '@/shared/registry/types';
import { useCollapsedGroups } from './use-collapsed-groups';

function SidebarItem({ item }: { item: ResolvedNavItem }) {
  const Icon = item.icon;
  const Badge = item.badge;

  return (
    <NavLink
      to={item.path}
      className={({ isActive }) =>
        cn(
          'relative flex h-11 shrink-0 items-center gap-3 whitespace-nowrap rounded-xl px-3.5 text-body transition-all duration-200 ease-smooth',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
          isActive
            ? 'bg-panel font-semibold text-ink ring-1 ring-inset ring-line'
            : 'font-medium text-ink-soft hover:bg-panel/70 hover:text-ink md:hover:translate-x-0.5',
        )
      }
    >
      {({ isActive }) => (
        <>
          {isActive && (
            <span className="absolute left-0 bottom-2.5 top-2.5 w-[3px] rounded-full bg-primary max-md:hidden" />
          )}
          <Icon size={18} className={isActive ? 'text-primary' : 'text-ink-mute'} />
          <span>{item.label}</span>
          {Badge && <Badge />}
        </>
      )}
    </NavLink>
  );
}

function SidebarGroup({
  group,
  items,
  panelId,
  collapsed,
  hasActive,
  onToggle,
}: {
  group: NavGroup;
  items: ResolvedNavItem[];
  panelId: string;
  collapsed: boolean;
  hasActive: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="flex shrink-0 items-center gap-1.5 md:mb-4 md:block">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={!collapsed}
        aria-controls={panelId}
        className={cn(
          'hidden w-full items-center gap-1.5 rounded-md px-3.5 pb-2 pt-2 text-left',
          'text-meta font-medium tracking-[.12em] text-ink-mute transition-colors md:flex',
          'hover:text-ink-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
          hasActive && !collapsed && 'text-ink-soft',
        )}
      >
        <ChevronDown
          size={13}
          strokeWidth={2.2}
          aria-hidden
          className={cn('shrink-0 transition-transform duration-200 ease-smooth', collapsed && '-rotate-90')}
        />
        <span className="truncate">{group.title}</span>
        {collapsed && hasActive && (
          <span className="ml-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-primary" aria-hidden />
        )}
      </button>

      <div
        id={panelId}
        role="group"
        aria-label={group.title}
        className={cn(
          'flex items-center gap-1.5 md:flex-col md:items-stretch md:gap-1',
          collapsed && 'md:hidden',
        )}
      >
        {items.map((item) => (
          <SidebarItem key={item.path} item={item} />
        ))}
      </div>
    </div>
  );
}

export function Sidebar() {
  const { navGroups, routes } = useRegistry();
  const { pathname } = useLocation();
  const subject = useSubject();
  const { isCollapsed, toggle, expand } = useCollapsedGroups();
  const groupIdPrefix = useId();
  /* 侧栏与主内容同处 document 滚动：菜单超出视口时，用 hook 按**自然位置**
     算出高度上限 + 内部纵向滚动，底部分组不必滚整页才能点到。
     移动端侧栏是 static，hook 返回 undefined，行为不变。 */
  const { ref: navRef, maxHeight } = useStickyFitHeight();

  const product = productForPath(routes, pathname);
  const scopedNavGroups = navGroupsForProduct(navGroups, product);

  const groups = scopedNavGroups
    .map((group) => ({
      group,
      items: group.items.filter((item) => can(subject, item.permissions)),
    }))
    .filter((entry) => entry.items.length > 0);

  const activeGroup = groups.find((entry) =>
    entry.items.some((item) => isPathActive(pathname, item.path)),
  )?.group.title;

  const previousPath = useRef(pathname);
  useEffect(() => {
    if (previousPath.current === pathname) return;
    previousPath.current = pathname;
    if (activeGroup) expand(activeGroup);
  }, [pathname, activeGroup, expand]);

  return (
    <nav
      ref={navRef}
      style={{ maxHeight }}
      aria-label="主导航"
      className={cn(
        /* Oura 的 app-shell 行：当前激活项是一张纸白卡 + 石材指示条，不投影 */
        'flex gap-1.5 overflow-x-auto pb-2 pt-1 scrollbar-none',
        'md:sticky md:top-[82px] md:flex-col md:gap-0 md:px-1 md:pb-5 md:pt-1',
        /* 桌面：高度上限来自 hook；内部纵向滚动，横向裁掉 hover 位移/焦点环溢出。
           滚动条默认隐藏，悬停侧栏或键盘聚焦时显示；gutter 稳定避免宽度跳动。 */
        'md:overflow-y-auto md:overflow-x-clip md:overscroll-contain',
        'md:scroll-thin-hover md:[scrollbar-gutter:stable]',
      )}
    >
      {groups.map((entry, index) => (
        <SidebarGroup
          key={entry.group.title}
          group={entry.group}
          items={entry.items}
          panelId={`${groupIdPrefix}-nav-${index}`}
          collapsed={isCollapsed(entry.group.title)}
          hasActive={entry.group.title === activeGroup}
          onToggle={() => toggle(entry.group.title)}
        />
      ))}

      <div className="hidden md:mt-auto md:block">
        <Slot name="sidebar.footer" />
      </div>
    </nav>
  );
}
