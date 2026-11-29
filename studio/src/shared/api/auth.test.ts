import { describe, expect, it } from 'vitest';
import { ApiError } from './types';
import { toApiError } from './auth';

describe('认证旁路的错误归一', () => {
  it('已经是 ApiError 时原样透传，不再伪装成网络故障', () => {
    const original = new ApiError('登录状态已失效', 40102);
    const normalized = toApiError(original);
    expect(normalized).toBe(original);
    expect(normalized.code).toBe(40102);
  });
});
