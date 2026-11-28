import { useEffect, useState } from 'react';

/**
 * 简单的媒体查询 hook（CSR）。
 *
 * jsdom 里没有 `matchMedia`，默认按 `fallback` 处理——测试环境是桌面布局，
 * 避免同一操作在 DOM 里出现两份（移动底栏 + 桌面右栏）。
 */
export function useMediaQuery(query: string, fallback = true): boolean {
  const read = () =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia(query).matches
      : fallback;
  const [matches, setMatches] = useState(read);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mql = window.matchMedia(query);
    const onChange = () => setMatches(mql.matches);
    onChange();
    mql.addEventListener('change', onChange);
    return () => mql.removeEventListener('change', onChange);
  }, [query]);

  return matches;
}