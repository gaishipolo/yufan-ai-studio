import axios, {
  AxiosHeaders,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from 'axios';
import { API_BASE_URL, TEARDOWN_REAL } from '@/shared/config/app';

/* ------------------------------------------------------------------
 * 联调期混合放行：VITE_USE_MOCK=true 时其它模块继续走 mock，
 * 只把「真实后端已实现」的创意拆解接口转发到 Vite 代理的真实后端。
 *
 * 真实后端在开发环境开启匿名演示账号（ALLOW_ANONYMOUS），所以转发前去掉
 * mock 假令牌；等身份模块也切到真实后端后，这里应改为沿用真实 accessToken。
 * 生产构建 VITE_USE_MOCK=false，本文件不参与请求路径。
 * ------------------------------------------------------------------ */

const REAL_TEARDOWN_PATTERNS: RegExp[] = [
  /^\/teardown\/creative\/items(\/[^/]+)?$/,
  /^\/teardown\/creative\/items\/[^/]+\/classification$/,
  /^\/teardown\/creative\/upload$/,
  /^\/teardown\/tag-groups$/,
  /^\/teardown\/tag-groups\/[^/]+\/tags$/,
  /^\/teardown\/tags\/[^/]+$/,
  /^\/teardown\/templates(\/[^/]+)?$/,
  /^\/teardown\/templates\/[^/]+\/duplicate$/,
  /^\/teardown\/items\/[^/]+\/reports$/,
  /^\/teardown\/reports\/[^/]+(\/tags)?$/,
  /^\/teardown\/products(\/[^/]+)?$/,
  /^\/teardown\/products\/[^/]+\/collect$/,
  /^\/teardown\/competitors(\/[^/]+)?$/,
  /^\/teardown\/competitors\/[^/]+\/collect$/,
];

export function shouldPassThroughToReal(path: string): boolean {
  if (!TEARDOWN_REAL) return false;
  return REAL_TEARDOWN_PATTERNS.some((re) => re.test(path));
}

const realAdapter = axios.getAdapter(['xhr', 'http', 'fetch']);

export function passThroughToReal(
  config: InternalAxiosRequestConfig,
): Promise<AxiosResponse> {
  const headers = AxiosHeaders.from(config.headers);
  const auth = headers.get('Authorization');
  if (typeof auth === 'string' && auth.startsWith('Bearer mock-')) {
    headers.delete('Authorization');
  }
  return realAdapter({
    ...config,
    headers,
    baseURL: config.baseURL || API_BASE_URL,
  });
}
