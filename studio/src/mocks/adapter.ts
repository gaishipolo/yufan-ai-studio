import { AxiosError, type AxiosAdapter, type AxiosResponse } from 'axios';
import './routes';
import {
  delay,
  jsonHeaders,
  ok,
  pathOf,
  randomLatency,
  readBody,
  readHeaders,
  type HttpError,
  type MockContext,
  type MockMethod,
} from './kernel';
import { passThroughToReal, shouldPassThroughToReal } from './hybrid';
import { mockRouteTable, resolveMockRoute } from './registry';

/* ------------------------------------------------------------------
 * Mock 适配器：在 axios 适配器层拦截请求，模拟真实后端
 *
 * 这里只做「分发」：路由表来自 src/mocks/routes/*.mock.ts 与
 * src/modules/<id>/mock.ts 的自动注册，因此新增接口不用改本文件。
 * 后端就绪后把 VITE_USE_MOCK 置为 false 即可整体停用。
 * ------------------------------------------------------------------ */

export const mockAdapter: AxiosAdapter = async (config) => {
  const method = (config.method ?? 'get').toUpperCase() as MockMethod;
  const path = pathOf(config.url ?? '');

  /* 联调期混合放行：真实后端已实现的创意拆解接口直接转发，其余继续走 mock */
  if (shouldPassThroughToReal(path)) {
    return passThroughToReal(config);
  }

  await delay(randomLatency());
  const route = resolveMockRoute(method, path);

  if (!route) {
    const registered = mockRouteTable()
      .map((item) => `${item.method} ${item.pattern}`)
      .join(' | ');
    /* 未实现的接口给一个**能识别**的状态（501），而不是没有 response 的裸错误：
       没有 response 时前端会把它归一成 status < 0，ErrorState 于是说
       「连接不上服务 / 请确认后端已启动」—— 真实原因只是 mock 少了一条路由，
       那句文案把排查方向指向了后端进程。 */
    console.warn(
      `[mock] 未实现的接口：${method} ${path}。已注册：${registered || '无'}`,
    );
    const message = `[mock] 未实现的接口：${method} ${path}`;
    return Promise.reject(
      new AxiosError(
        message,
        'ERR_NOT_IMPLEMENTED',
        config,
        null,
        {
          data: { code: 501, message, data: null },
          status: 501,
          statusText: 'NOT IMPLEMENTED',
          headers: jsonHeaders(),
          config,
        },
      ),
    );
  }

  const ctx: MockContext = {
    method,
    path,
    params: (config.params ?? {}) as Record<string, unknown>,
    body: readBody(config),
    headers: readHeaders(config),
  };

  try {
    const payload = route.handler(ctx);
    const response: AxiosResponse = {
      data: ok(payload),
      status: route.status ?? 200,
      statusText: 'OK',
      headers: jsonHeaders(),
      config,
    };
    return response;
  } catch (error) {
    const err = error as HttpError;
    const status = err.status ?? 500;
    return Promise.reject(
      new AxiosError(
        err.message || '服务器异常',
        status === 404 ? 'ERR_NOT_FOUND' : 'ERR_BAD_REQUEST',
        config,
        null,
        {
          data: {
            code: status,
            message: err.message,
            data: null,
            ...(err.details === undefined ? {} : { details: err.details }),
          },
          status,
          statusText: 'ERROR',
          headers: jsonHeaders(),
          config,
        },
      ),
    );
  }
};
