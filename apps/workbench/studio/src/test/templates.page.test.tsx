import '@app/mocks-register';
/**
 * 页面级 mock 验证：模板库 / 模板封装在 mock 模式下**真的渲染得出来**。
 *
 * 之前只有路由层证据（adapter.test.ts 断言 URL 能命中 mock 路由），
 * 那证明不了「页面拿到这份数据后不出错态」—— 评审里那句
 * 「mock 模式下模板库 / 模板封装可用」要立得住，得有页面级证据。
 *
 * 这里**不 mock 任何 hook**：把 mock 适配器装到 axios 实例上，
 * 让页面用真的查询钩子发真的请求，一路走到 mock 路由再回到页面。
 * 页面上冒出 ErrorState（连接不上服务 / 这个接口还没有实现）就是失败。
 */
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import {render, screen} from '@testing-library/react';
import {createMemoryRouter, MemoryRouter, RouterProvider} from 'react-router-dom';
import {afterEach, beforeAll, beforeEach, describe, expect, it} from 'vitest';
import {useSessionStore} from '@/shared/access/session';
import {http} from '@/shared/api/http';
import {SpecLibrary} from '@app/features/template-library/SpecLibrary';
import {SpecWorkspace} from '@app/features/template-specs/SpecWorkspace';
import {mockAdapter} from '@/mocks/adapter';

/** 页面级失败态的标题。出现任意一条就说明 mock 下这张页面拿不到数据。 */
const ERROR_TITLES = [
  '连接不上服务',
  '这个接口还没有实现',
  '数据加载失败',
  '模板列表加载失败',
  '回收站加载失败',
];

function makeClient() {
  return createTestQueryClient();
}

function expectNoErrorState() {
  for (const title of ERROR_TITLES) {
    expect(screen.queryByText(title)).toBeNull();
  }
}

beforeAll(() => {
  /* 桌面宽度：jsdom 的 matchMedia 要么没有、要么一律 false，
     那模板库会走窄屏分支（底栏 + 面板按钮只留一份）。
     这里显式钉成桌面，两种布局都能测，但断言要稳定。 */
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: (query: string) => ({
      matches: true,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }),
  });
});

beforeEach(() => {
  /* 装 mock 适配器：axios 在进入拦截器链之前就把 adapter 合进 config，
     所以这里改 defaults 对**下一个**请求生效 —— 正好是我们要的。 */
  http.defaults.adapter = mockAdapter;
  useSessionStore.setState({
    status: 'authenticated',
    token: 'mock-token',
    /* mock 数据里两份模板的作者都是 u_001 */
    subject: {id: 'u_001', name: '老大', roles: [], permissions: []},
  });
});

afterEach(() => {
  http.defaults.adapter = undefined;
});

describe('模板库（填表页）在 mock 模式下', () => {
  it('出卡片、出槽位、出模型，不落错误态', async () => {
    const client = makeClient();
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/templates/library']}>
          <SpecLibrary />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    /* 卡片与右栏标题各一处「超市抢购」 */
    expect((await screen.findAllByText('超市抢购')).length).toBeGreaterThan(0);
    /* 槽位区出了内容（不是只有一张空卡片） */
    expect((await screen.findAllByText('主角参考图')).length).toBeGreaterThan(0);
    /* 模型目录也读到了：右栏显示友好名而不是裸 id */
    expect((await screen.findAllByText('Seedance 2.5')).length).toBeGreaterThan(0);

    expectNoErrorState();
  });
});

describe('模板封装（定表页）在 mock 模式下', () => {
  it('出模板列表，不落错误态', async () => {
    const client = makeClient();
    /* useBlocker 要求 data router，MemoryRouter 不行 */
    const router = createMemoryRouter([{path: '/', element: <SpecWorkspace />}]);
    render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText('模板封装')).toBeInTheDocument();
    /* 我的模板列表：mock 里有已发布与测试中各一份 */
    expect((await screen.findAllByText('超市抢购')).length).toBeGreaterThan(0);
    expect((await screen.findAllByText('产品特写')).length).toBeGreaterThan(0);

    expectNoErrorState();
  });
});
