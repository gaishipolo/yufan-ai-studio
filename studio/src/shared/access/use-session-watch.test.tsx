import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/shared/api/types';
import { GUEST_SUBJECT } from './types';
import { REFRESH_TOKEN_STORAGE_KEY, TOKEN_STORAGE_KEY, useSessionStore } from './session';
import { useSessionCrossTabSync, useSessionExpiryWatch } from './use-session-watch';

const requestRefresh = vi.hoisted(() => vi.fn());

vi.mock('@/shared/api/auth', () => ({
  requestRefresh,
  requestLogout: vi.fn().mockResolvedValue(undefined),
}));

const subject = { id: 'u_1', name: '老大', roles: ['admin'], permissions: ['*'] };

function authenticate(expiresAt: number | null, refreshToken: string | null = null) {
  act(() => {
    useSessionStore.setState({
      status: 'authenticated',
      subject,
      token: 'tk',
      expiresAt,
      refreshToken,
      signOutReason: null,
    });
  });
}

describe('useSessionExpiryWatch', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
  });

  /* 复位要连刷新令牌一起清：`signOut` 之外的路径（续期成功）会把 refreshToken
     写回 store，afterEach 漏清的话，下一个用例就带着上一条用例的刷新令牌开跑。
     「有刷新令牌时到点续期」那条用例之后，store 里会残留一张 'rt-renewed'，
     后面任何「没有刷新令牌」的前提都会被它悄悄破坏。 */
  afterEach(() => {
    vi.useRealTimers();
    useSessionStore.setState({
      status: 'anonymous',
      subject: GUEST_SUBJECT,
      token: null,
      expiresAt: null,
      refreshToken: null,
      refreshExpiresAt: null,
      signOutReason: null,
    });
  });

  it('到点自动登出，并留下 expired 原因', () => {
    authenticate(Date.now() + 5_000);
    renderHook(() => useSessionExpiryWatch());

    act(() => {
      vi.advanceTimersByTime(4_000);
    });
    expect(useSessionStore.getState().status).toBe('authenticated');

    act(() => {
      vi.advanceTimersByTime(1_500);
    });
    const state = useSessionStore.getState();
    expect(state.status).toBe('anonymous');
    expect(state.token).toBeNull();
    expect(state.signOutReason?.kind).toBe('expired');
  });

  it('未知到期时刻（后端没给 expiresIn）不会误登出', () => {
    authenticate(null);
    renderHook(() => useSessionExpiryWatch());

    act(() => {
      vi.advanceTimersByTime(60 * 60_000);
    });
    expect(useSessionStore.getState().status).toBe('authenticated');
  });

  it('未登录时不排计时器', () => {
    useSessionStore.setState({ status: 'anonymous', expiresAt: Date.now() + 1_000 });
    renderHook(() => useSessionExpiryWatch());

    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    expect(useSessionStore.getState().status).toBe('anonymous');
    expect(useSessionStore.getState().signOutReason).toBeNull();
  });

  /* FE3-01：后端给了 7 天滑动续期，到点该换票而不是登出。
     否则「每个用户干满 2 小时被踢一次」——服务端本来愿意让他继续待着。 */
  it('有刷新令牌时到点续期，不登出', async () => {
    authenticate(Date.now() + 1_000, 'rt');
    requestRefresh.mockResolvedValue({
      accessToken: 'tk-renewed',
      expiresIn: 7_200,
      refreshToken: 'rt-renewed',
      refreshExpiresIn: 604_800,
    });

    renderHook(() => useSessionExpiryWatch());

    await act(async () => {
      vi.advanceTimersByTime(1_500);
      await Promise.resolve();
    });

    const state = useSessionStore.getState();
    expect(requestRefresh).toHaveBeenCalledWith('rt');
    expect(state.status).toBe('authenticated');
    expect(state.token).toBe('tk-renewed');
    expect(state.refreshToken).toBe('rt-renewed');
    expect(state.signOutReason).toBeNull();
  });

  it('续期失败才登出，并留下 expired 原因', async () => {
    authenticate(Date.now() + 1_000, 'rt');
    requestRefresh.mockRejectedValue(new ApiError('refresh 被吊销', 40102));

    renderHook(() => useSessionExpiryWatch());

    await act(async () => {
      vi.advanceTimersByTime(1_500);
      await Promise.resolve();
      await Promise.resolve();
      // 401 会先等 600ms 看另一个标签页有没有换票，再决定是否清场
      vi.advanceTimersByTime(1_000);
      await Promise.resolve();
      await Promise.resolve();
    });

    const state = useSessionStore.getState();
    expect(state.status).toBe('anonymous');
    expect(state.signOutReason?.kind).toBe('expired');
  });

  it('续期 502 不清场，保留会话等下一轮', async () => {
    authenticate(Date.now() + 1_000, 'rt');
    requestRefresh.mockRejectedValue(new ApiError('bad gateway', 502));

    renderHook(() => useSessionExpiryWatch());

    await act(async () => {
      vi.advanceTimersByTime(1_500);
      await Promise.resolve();
      await Promise.resolve();
    });

    const state = useSessionStore.getState();
    expect(state.status).toBe('authenticated');
    expect(state.refreshToken).toBe('rt');
  });
});

describe('useSessionCrossTabSync', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  /* 本组原本没有复位：store 里的令牌、身份会从上一组漏过来。
     这组用例的前提是「已登录且持有刷新令牌」，所以复位必须把
     refreshToken 一并清掉 —— 否则「没有刷新令牌的旧会话」那条用例
     可能带着别人的刷新令牌开跑，测的就不是它想测的那条路径了。 */
  afterEach(() => {
    useSessionStore.setState({
      status: 'anonymous',
      subject: GUEST_SUBJECT,
      token: null,
      expiresAt: null,
      refreshToken: null,
      refreshExpiresAt: null,
      signOutReason: null,
    });
  });

  it('别的标签页销毁刷新令牌（真登出）→ 本页跟着登出，原因是 external', () => {
    authenticate(Date.now() + 60_000, 'rt');
    renderHook(() => useSessionCrossTabSync());

    act(() => {
      window.dispatchEvent(
        new StorageEvent('storage', { key: REFRESH_TOKEN_STORAGE_KEY, newValue: null }),
      );
    });

    expect(useSessionStore.getState().status).toBe('anonymous');
    expect(useSessionStore.getState().signOutReason?.kind).toBe('external');
  });

  /* FE5-01：另一个标签页冷启动时只清 access 令牌（它还要拿 refresh 去换票），
     那不是退出登录。以前这里会跟着 endSession，把本页还有效的 refresh 一起销毁。 */
  it('别的标签页只清 access 令牌、本页还有刷新令牌 → 本页不动', () => {
    authenticate(Date.now() + 60_000, 'rt');
    renderHook(() => useSessionCrossTabSync());

    act(() => {
      window.dispatchEvent(
        new StorageEvent('storage', { key: TOKEN_STORAGE_KEY, newValue: null }),
      );
    });

    const state = useSessionStore.getState();
    expect(state.status).toBe('authenticated');
    expect(state.refreshToken).toBe('rt');
    expect(state.signOutReason).toBeNull();
  });

  /* 旧版本存下的会话没有刷新令牌，access 被删仍是它唯一可用的退出信号。 */
  it('没有刷新令牌的旧会话，access 被删仍然跟着登出', () => {
    authenticate(Date.now() + 60_000, null);
    renderHook(() => useSessionCrossTabSync());

    act(() => {
      window.dispatchEvent(
        new StorageEvent('storage', { key: TOKEN_STORAGE_KEY, newValue: null }),
      );
    });

    expect(useSessionStore.getState().status).toBe('anonymous');
    expect(useSessionStore.getState().signOutReason?.kind).toBe('external');
  });

  it('令牌被写成新值（换号）不在这里处理，避免留下上个账号的缓存', () => {
    authenticate(Date.now() + 60_000);
    renderHook(() => useSessionCrossTabSync());

    act(() => {
      window.dispatchEvent(
        new StorageEvent('storage', { key: TOKEN_STORAGE_KEY, newValue: 'other-token' }),
      );
    });

    expect(useSessionStore.getState().status).toBe('authenticated');
  });
});
