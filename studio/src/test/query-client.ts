import { QueryClient } from '@tanstack/react-query';

/**
 * 测试用的 QueryClient。
 *
 * 默认**不重试**（queries 与 mutations 都是）：测试里重试只会把「立刻失败」变成
 * 「等几秒再失败」，还可能在用例之间串状态。
 *
 * **默认里只有这一项**。staleTime / gcTime / enabled / retryDelay 之类一律由
 * 调用方显式传：统一塞进默认值，等于把「这个用例为什么这样」藏起来 —— 而那正是
 * 用例之间最容易各写各的、后来没人说得清的部分。
 *
 * 例外：app/SessionBootstrap.test.tsx 不用这个 helper —— 它要的是**保留重试**
 * （只是不等退避），语义与默认值相反，就地写清楚更好。
 */
export function createTestQueryClient(
  overrides: {
    queries?: { retry?: boolean; retryDelay?: number; gcTime?: number; enabled?: boolean };
    mutations?: { retry?: boolean };
  } = {},
): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, ...overrides.queries },
      mutations: { retry: false, ...overrides.mutations },
    },
  });
}
