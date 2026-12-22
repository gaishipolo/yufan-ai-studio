import { describe, expect, it } from 'vitest';
import { appRegistry } from '@app/registry';

describe('creative registry · LLM 配置入口', () => {
  it('LLM 配置挂在混剪产品下，权限码是 page:llm', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/llm');
    expect(nav?.product).toBe('mixcut');
    expect(nav?.permissions).toEqual(['page:llm']);
    expect(nav?.label).toBe('LLM 配置');
  });

  it('创意拆解产品的侧栏不包含 LLM 配置', () => {
    const teardownNav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .filter((item) => item.product === 'teardown');
    expect(teardownNav.some((item) => item.path === '/llm')).toBe(false);
  });

  it('语音识别配置挂在混剪产品下，权限码是 page:asr', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/asr');
    expect(nav?.product).toBe('mixcut');
    expect(nav?.permissions).toEqual(['page:asr']);
    expect(nav?.label).toBe('语音识别配置');
  });
});
