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

  it('柚柚兔数据产品更名为数据复盘，表现分析迁入该产品', () => {
    const product = appRegistry.products.find((item) => item.id === 'yyt');
    expect(product?.label).toBe('数据复盘');
    expect(product?.title).toBe('数据复盘');
    const navItems = appRegistry.navGroups.flatMap((group) => group.items);
    const perf = navItems.find((item) => item.path === '/teardown/performance');
    expect(perf?.product).toBe('yyt');
    expect(perf?.label).toBe('表现分析');
    expect(perf?.group).toBe('数据复盘');
    expect(perf?.permissions).toEqual(['page:teardown-performance']);
    expect(
      navItems
        .filter((item) => item.product === 'yyt')
        .map((item) => item.label),
    ).toEqual(['复盘分析', '投放报表', '任务与审核', '表现分析', '内容复盘']);
    expect(navItems.some((item) => item.product === 'teardown' && item.label === '表现分析')).toBe(
      false,
    );
  });

  it('创意脚本挂在创意拆解产品下，权限码是 page:teardown-scripts', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/teardown/scripts');
    expect(nav?.product).toBe('teardown');
    expect(nav?.label).toBe('创意脚本');
    expect(nav?.permissions).toEqual(['page:teardown-scripts']);
  });

  it('卡审台挂在创意拆解产品下，权限码是 page:teardown-compliance', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/teardown/compliance');
    expect(nav?.product).toBe('teardown');
    expect(nav?.label).toBe('卡审台');
    expect(nav?.permissions).toEqual(['page:teardown-compliance']);
  });

  it('审稿台挂在创意拆解产品下，权限码是 page:teardown-reviews', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/teardown/reviews');
    expect(nav?.product).toBe('teardown');
    expect(nav?.label).toBe('审稿台');
    expect(nav?.permissions).toEqual(['page:teardown-reviews']);
  });

  it('制作单挂在创意拆解产品下，权限码是 page:teardown-work-orders', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/teardown/work-orders');
    expect(nav?.product).toBe('teardown');
    expect(nav?.label).toBe('制作单');
    expect(nav?.permissions).toEqual(['page:teardown-work-orders']);
  });

  it('成片挂在创意拆解产品下，权限码是 page:teardown-deliverables', () => {
    const nav = appRegistry.navGroups
      .flatMap((group) => group.items)
      .find((item) => item.path === '/teardown/deliverables');
    expect(nav?.product).toBe('teardown');
    expect(nav?.label).toBe('成片');
    expect(nav?.permissions).toEqual(['page:teardown-deliverables']);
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
