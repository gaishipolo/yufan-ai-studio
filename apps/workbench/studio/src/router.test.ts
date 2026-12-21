import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';
import { appRegistry } from '@app/registry';
import { createAppRouter } from '@/app/router';
import { RequireAuth } from '@/shared/access/RequireAuth';
import { RequirePermission } from '@/shared/access/RequirePermission';
import { isResolvablePermission } from '@/entities/role/model/permission-catalog';
import { PERMISSION_CODES, PERMISSION_GROUPS } from '@/shared/api/permissions';
import { HOME_PATH, LOGIN_PATH } from '@/shared/config/app';

/**
 * 路由装配的不变量：
 * 1. 注册表 ⇄ router 一一对应（shell 路由进外壳，bare 路由在顶层）；
 * 2. 每个页面都被权限守卫包住（否则声明了 permissions 也白搭）；
 * 3. 外壳被登录守卫包住，bare 页面不被包（否则登录页会被守卫送回自己）。
 */
interface RouteChild {
  path?: string;
  index?: boolean;
  element?: ReactElement;
}

/* 路由对象是 Data Router 的内部结构（AgnosticDataRouteObject），不含 element，
   这里按实际读取的字段收窄一次，避免每个断言都写断言 */
const router = createAppRouter(appRegistry);
const shell = router.routes[0] as unknown as RouteChild & { children?: RouteChild[] };
const children = shell.children ?? [];
const pageRoutes = children.filter((child) => child.path && child.path !== '*');

const bareRoutes = appRegistry.routes.filter((route) => route.layout === 'bare');
const shellPageRoutes = appRegistry.routes.filter((route) => route.layout === 'shell');

/**
 * 明确豁免「必须声明权限」的页面。
 *
 * 写成显式数组而不是"空 permissions 就跳过"，是为了让每一次豁免都留下理由：
 * 后端还没有对应权限点时，写上权限码只会让页面永久打不开（fail-closed 且静默）。
 *
 * 目前是**空的**：用量看板已接上后端，补上了页面码 `page:usage`（2026-11-22）。
 * 下面那条反向断言会盯着这个名单 —— 页面补上权限后，豁免必须一起删掉，
 * 否则豁免会永远留在那儿，把「这一页有门禁」这件事慢慢变成谎话。
 */
const NO_PERMISSION_PATHS = new Set<string>();

/** 顶层路由里除 `'/'` 之外的那批（即 bare 页面） */
const topLevelOthers = router.routes.filter(
  (route) => route.path !== '/',
) as unknown as RouteChild[];

describe('router 装配', () => {
  it('外壳内页面的路径与注册表中 layout=shell 的路由一致', () => {
    const expected = shellPageRoutes.map((route) => route.path.replace(/^\//, '')).sort();
    expect(pageRoutes.map((child) => child.path).sort()).toEqual(expected);
  });

  it('独立布局页面作为顶层路由存在，且不在外壳内', () => {
    expect(bareRoutes.length).toBeGreaterThan(0);
    expect(topLevelOthers.map((route) => route.path).sort()).toEqual(
      bareRoutes.map((route) => route.path).sort(),
    );

    const shellPaths = new Set(pageRoutes.map((child) => child.path));
    for (const route of bareRoutes) {
      expect(shellPaths.has(route.path.replace(/^\//, ''))).toBe(false);
    }
  });

  it('/ 与未知路径都有兜底', () => {
    expect(children.some((child) => child.index)).toBe(true);
    expect(children.some((child) => child.path === '*')).toBe(true);
  });

  it('每个外壳内页面都被 RequirePermission 包裹', () => {
    for (const child of pageRoutes) {
      const element = child.element as ReactElement<{ children?: unknown }> | undefined;
      expect(element?.type, `路由 ${child.path} 没有元素`).toBe(RequirePermission);
      expect(element?.props.children).toBeTruthy();
    }
  });

  /* 上面那条只检查「有没有被守卫包住」，不检查守卫里有没有东西：
     `can(subject, [])` 恒为 true，所以一条 permissions 都不写的页面
     对任何登录用户都放行，而包裹关系看起来完全正常。
     这里把「必须声明权限」也变成断言，新增模块时会被迫想一次「这页要不要门禁」。 */
  it('除显式豁免外，每个外壳页面都声明了权限点', () => {
    for (const route of shellPageRoutes) {
      if (NO_PERMISSION_PATHS.has(route.path)) {
        // 反向断言：豁免项一旦补上权限，这条名单就该删掉，否则豁免会永远留着
        expect(route.permissions, `${route.path} 已声明权限，请从豁免名单移除`).toHaveLength(0);
        continue;
      }
      expect(
        route.permissions.length,
        `路由 ${route.path} 没有声明 permissions —— 任何登录用户都能直接访问`,
      ).toBeGreaterThan(0);
    }
  });

  it('外壳页面的入口权限是页面码，且都在后端目录里', () => {
    // 页面可见性与接口权限分两层：路由入口只写页面码（`page:*`），
    // 按钮级的接口码留在 `Can` 里。写混了会出现两种怪事：
    // 入口写接口码 → 关掉页面时接口还开着；入口写页面码但目录里没有 →
    // 路由守卫永远拦住（fail-closed 且静默）。
    for (const route of shellPageRoutes) {
      if (NO_PERMISSION_PATHS.has(route.path)) continue;
      for (const code of route.permissions ?? []) {
        expect(code, `路由 ${route.path} 的入口权限必须是页面码`).toMatch(/^page:/);
        expect(PERMISSION_CODES, `路由 ${route.path} 的页面码不在后端目录里`).toContain(code);
      }
    }
  });

  it('每个页面码都带「关联接口」——没有它，关掉页面时它的接口不会失效', () => {
    // 这是「禁用页面 ⇒ 该页接口自动禁用」这条规则的**前半段**：
    // 服务端门控靠「接口码 → 声明它的页面」反查，页面码没有 requires
    // 就等于没声明任何接口 → 关掉那一页，它的接口仍然可用。
    //
    // 后端有守卫盯着「有判定点却没页面声明」的码（test_permission_coverage），
    // 但那守卫看的是后端；前端这边保证「每个页面都真的关联了接口」，
    // 两边合起来才是完整的。
    const pages = PERMISSION_GROUPS.flatMap((group) => group.items).filter((item) =>
      item.code.startsWith('page:'),
    );
    expect(pages.length).toBeGreaterThan(0);

    const orphans = pages
      .filter((item) => !item.requires || item.requires.length === 0)
      .map((item) => item.code);
    expect(orphans, '这些页面码没有关联任何接口，关掉它什么都不会失效').toEqual([]);
  });

  it('外壳被 RequireAuth 包裹，登录页不被包裹', () => {
    const shellElement = shell.element as ReactElement<{ children?: unknown }> | undefined;
    expect(shellElement?.type).toBe(RequireAuth);

    for (const route of topLevelOthers) {
      const element = route.element as ReactElement<{ children?: unknown }> | undefined;
      expect(element?.type, `独立路由 ${route.path} 不应套登录守卫`).not.toBe(RequireAuth);
    }
  });

  /* 权限码拼错不会报错，只会让那个入口对**所有人**永久隐藏（fail-closed 且静默）。
     目录内容由后端生成物 + 字节比对守卫保证，这里只负责"声明的点确实存在"。 */
  it('模块声明的权限点都在权限目录里', () => {
    expect(appRegistry.declaredPermissions.length).toBeGreaterThan(0);

    for (const permission of appRegistry.declaredPermissions) {
      expect(isResolvablePermission(permission), `权限点 ${permission} 不在目录里（检查拼写）`).toBe(
        true,
      );
    }
  });

  /* 骨架常量（HOME_PATH / LOGIN_PATH）与模块声明是两份数据，只能靠人记得同步。
     改了路由名忘了改常量时，tsc、lint、全部单测都是绿的 —— 只有用户点「退出登录」
     才会掉进 404，因为守卫跳的是常量，而注册表里已经没有那个路径。
     app.test.ts 只验了「是不是绝对路径」，那是一条永远为真的断言。 */
  it('骨架常量指向的路由确实存在，且登录页是裸页', () => {
    const byPath = new Map(appRegistry.routes.map((route) => [route.path, route]));

    expect(byPath.has(HOME_PATH), `HOME_PATH=${HOME_PATH} 不是任何模块声明的路由`).toBe(true);

    const login = byPath.get(LOGIN_PATH);
    expect(login, `LOGIN_PATH=${LOGIN_PATH} 不是任何模块声明的路由`).toBeTruthy();
    // 包在外壳里会形成「未登录 → 送登录页 → 又被登录守卫送回登录页」的死循环
    expect(login?.layout, '登录页必须是 layout: bare').toBe('bare');
  });
});
