import { describe, expect, it } from 'vitest';
import { shouldRetryQuery } from './retry';
import { ApiError } from './types';

/* ------------------------------------------------------------------
 * 查询重试策略
 *
 * 这条策略的价值全在「哪些**不**重试」上：4xx 是已经确定的结论，
 * 再发一次只是多一条必然失败的请求与一行噪音日志。
 * 所以用例里 4xx 的分支比 5xx 还多。
 * ------------------------------------------------------------------ */

describe('shouldRetryQuery', () => {
  it('服务端故障（5xx）值得重试一次', () => {
    expect(shouldRetryQuery(0, new ApiError('服务端炸了', 50000))).toBe(true);
    expect(shouldRetryQuery(0, new ApiError('网关错误', 502))).toBe(true);
    expect(shouldRetryQuery(0, new ApiError('找不到模块', 50300))).toBe(true);
  });

  it('请求超时（408）值得重试', () => {
    expect(shouldRetryQuery(0, new ApiError('请求超时，请稍后重试', 408))).toBe(true);
    expect(shouldRetryQuery(0, new ApiError('请求超时', 40800))).toBe(true);
  });

  it('连不上服务（-1）值得重试', () => {
    expect(shouldRetryQuery(0, new ApiError('无法连接后端服务，请确认服务已启动后重试', -1))).toBe(
      true,
    );
  });

  it('4xx 是已经确定的结论，不重试', () => {
    // 401：拦截器会先清场，重发一次只是多一条必然失败的请求
    expect(shouldRetryQuery(0, new ApiError('登录状态已失效', 40100))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError('登录状态已失效', 401))).toBe(false);
    // 403 / 404：权限不足、对象已删，重试多少次都是一样的结果
    expect(shouldRetryQuery(0, new ApiError('没有权限', 40300))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError('对象不存在', 40400))).toBe(false);
    // 429：服务端明确说了「慢点」，重试只会更快撞上限流
    expect(shouldRetryQuery(0, new ApiError('请求过于频繁', 42900))).toBe(false);
  });

  it('已经重试过一次就不再重试', () => {
    expect(shouldRetryQuery(1, new ApiError('服务端炸了', 50000))).toBe(false);
    expect(shouldRetryQuery(5, new ApiError('服务端炸了', 50000))).toBe(false);
  });

  it('不是接口错误（渲染异常、代码 bug）不重试', () => {
    expect(shouldRetryQuery(0, new Error('渲染时炸了'))).toBe(false);
    expect(shouldRetryQuery(0, '字符串错误')).toBe(false);
    expect(shouldRetryQuery(0, null)).toBe(false);
  });
});
