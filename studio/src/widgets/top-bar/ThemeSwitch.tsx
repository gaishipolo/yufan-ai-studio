import { Moon, Sun } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { useThemeStore } from '@/shared/theme/theme';

/**
 * 顶栏昼夜双主题切换开关：
 * - 白天：建筑暖白 × 纯净光学玻璃
 * - 黑夜：阳极氧化黑曜石 × 烟熏香槟金玻璃
 */
export function ThemeSwitch() {
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);

  return (
    <div
      role="group"
      aria-label="切换白天与黑夜主题"
      className="inline-flex items-center gap-0.5 rounded-pill border border-line bg-panel/75 p-0.5 shadow-well backdrop-blur-md"
    >
      <button
        type="button"
        aria-pressed={theme === 'light'}
        onClick={() => setTheme('light')}
        title="切换到白天模式"
        className={cn(
          'inline-flex h-7 items-center gap-1 rounded-pill px-2.5 text-meta font-medium transition-all duration-200 ease-smooth',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
          theme === 'light'
            ? 'bg-panel text-ink shadow-switch ring-1 ring-inset ring-gold-line'
            : 'text-ink-mute hover:text-ink',
        )}
      >
        <Sun size={13} className={theme === 'light' ? 'text-gold' : undefined} aria-hidden />
        <span className="hidden sm:inline">白天</span>
      </button>
      <button
        type="button"
        aria-pressed={theme === 'dark'}
        onClick={() => setTheme('dark')}
        title="切换到黑夜模式"
        className={cn(
          'inline-flex h-7 items-center gap-1 rounded-pill px-2.5 text-meta font-medium transition-all duration-200 ease-smooth',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
          theme === 'dark'
            ? 'bg-panel text-ink shadow-switch ring-1 ring-inset ring-gold-line'
            : 'text-ink-mute hover:text-ink',
        )}
      >
        <Moon size={13} className={theme === 'dark' ? 'text-gold' : undefined} aria-hidden />
        <span className="hidden sm:inline">黑夜</span>
      </button>
    </div>
  );
}
