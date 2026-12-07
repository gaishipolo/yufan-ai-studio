import { cn } from '@/shared/lib/cn';

export interface TabItem<T extends string = string> {
  value: T;
  label: string;
  count?: number;
}

export interface TabsProps<T extends string = string> {
  items: TabItem<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
  /**
   * 页签的两种语言：
   *
   * - `underline`（默认）：目录条目 —— 只有一条下划线，选中是墨线墨字。
   * - `block`：状态筛选 —— 选中是**墨块反白**，与左栏「当前所在」同一套规则。
   *
   * 为什么给状态页签另一种：状态页签是「我现在在看哪一类」，不是目录；
   * 页面级页签（概览 / 花费 / 明细）仍保留下划线，不被这一处改动波及。
   */
  variant?: 'underline' | 'block';
}

export function Tabs<T extends string = string>({ items, value, onChange, className, variant = 'underline' }: TabsProps<T>) {
  const block = variant === 'block';
  return (
    <div className={cn('flex flex-wrap items-center gap-1.5', className)}>
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(item.value)}
            className={cn(
              'inline-flex h-[27px] items-center gap-1.5 px-3 text-xs transition-colors duration-150',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 focus-visible:ring-offset-2 focus-visible:ring-offset-panel',
              /* 选中态**不加粗**。字重一变，中文的宽度就变了：
                 「进行中」三个字半粗比常规宽约 12px，选中那个页签一变宽，
                 后面所有页签就横着挪一排 —— 切页签时整行都在动。
                 选中靠**颜色与底**表达：墨块反白 / 墨线墨字。
                 （这也是「报纸栏目式」的本意：栏目条靠线与墨色区分，不靠字重。） */
              block
                ? cn(
                    'rounded-xs',
                    active
                      ? 'bg-primary text-white'
                      : 'text-ink-mute hover:bg-line-soft hover:text-ink-soft',
                  )
                : cn(
                    /* 报纸栏目式页签：没有药丸、没有底色块，
                       只有一条下划线 —— 选中是墨线墨字，未选中是浅字。
                       页签是「目录里的条目」，不是按钮。 */
                    'border-b-2',
                    active
                      ? 'border-primary text-ink'
                      : 'border-transparent text-ink-mute hover:text-ink-soft',
                  ),
            )}
          >
            {item.label}
            {/* 计数槽位**永远占位**（哪怕这一帧还没有数字）。
                数字出现、消失、或从 9 变成 10，宽度一变，
                后面所有页签就横着挪一排 —— 整条页签都在动。
                槽位定宽两位数，数字没到也留着空位。 */}
            {'count' in item && (
              <span
                className={cn(
                  'inline-block min-w-[2ch] text-meta tabular-nums',
                  active ? (block ? 'text-white/80' : 'text-ink-soft') : 'text-ink-mute',
                )}
              >
                {item.count ?? ''}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
