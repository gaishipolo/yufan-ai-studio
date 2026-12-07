import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/* ------------------------------------------------------------------
 * mock 模式下的认证链路（集成级）
 *
 * 这条用例存在的理由很具体：mock 适配器挂在**主干** axios 实例上，
 * 而续期 / 登出走的是另一条旁路实例。一次改动里漏掉 `authHttp` 的适配器时，
 * 类型检查、lint、其它用例全绿 —— 只有真跑 mock 才会发现「续期直接打到真后端」，
 * 而那时通常是演示现场。
 *
 * 断言覆盖：登录拿到刷新令牌 → 续期轮换 → 登出后旧票失效。
 * 任何一步走了真实网络都会立刻失败（jsdom 里没有后端）。
 * ------------------------------------------------------------------ */

const CREDENTIALS = { username: 'admin', password: 'admin@12345' };

async function loadMockMode() {
  vi.stubEnv('VITE_USE_MOCK', 'true');
  vi.resetModules();
  const http = await import('./http');
  const auth = await import('./auth');
  return { ...http, ...auth };
}

describe('mock 模式 · 登录 / 续期 / 登出', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  /* 超时给到 15s，而不是默认 5s：这条是集成级用例（6 次真实 axios 往返 + 整模块重置），
     单跑约 1.4s，但在全量并行池里会被同批文件的环境初始化挤过 5s。
     放宽超时不降低判定力 —— 真出问题（比如续期漏挂 mock 适配器、打到真网络）
     的表现是 reject，不是超时。 */
  it('走 mock 适配器完成整条链路（登录 → 续期 → 登出后失效）', async () => {
    const { api, requestRefresh, requestLogout } = await loadMockMode();

    const login = await api.post<{ accessToken: string; refreshToken: string; expiresIn: number }>(
      '/identity/login',
      CREDENTIALS,
    );
    /* 断言具体形状而不是「非空」：mock 的令牌格式是 `mock-token:<user>:<ts>:<jti>` /
       `mock-refresh:<user>:<jti>`。写成 toBeTruthy() 的话，
       「拿到的是别的东西」也照样绿 —— 那种失败正是这条用例要拦的。 */
    expect(login.accessToken).toMatch(/^mock-token:admin:/);
    expect(login.refreshToken).toMatch(/^mock-refresh:admin:/);
    // 与后端同口径：2 小时 access + 7 天 refresh
    expect(login.expiresIn).toBe(7_200);

    const renewed = await requestRefresh(login.refreshToken);
    expect(renewed.accessToken).not.toBe(login.accessToken);
    expect(renewed.refreshToken).not.toBe(login.refreshToken);

    // 轮换后旧刷新令牌不能再换东西（mock 与后端同口径：401「登录状态已失效」）
    await expect(requestRefresh(login.refreshToken)).rejects.toMatchObject({
      code: 401,
      message: '登录状态已失效，请重新登录',
    });

    await expect(requestLogout(renewed.accessToken as string)).resolves.toBeUndefined();

    // 登出后那张 access 立刻失效（mock 也记 revoked，不只是前端删本地）
    await expect(
      api.get('/identity/me', undefined, {
        headers: { Authorization: `Bearer ${renewed.accessToken}` },
      }),
    ).rejects.toMatchObject({ code: 401, message: '登录状态已失效，请重新登录' });
  }, 15_000);
});
