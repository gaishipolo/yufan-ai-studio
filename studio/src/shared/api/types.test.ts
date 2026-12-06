import { describe, expect, it } from 'vitest';
import {
  ApiError,
  errorHttpStatus,
  isConfirmChargedRequired,
  isStateChanged,
  isUnauthorizedError,
} from './types';

/* ------------------------------------------------------------------
 * 业务码 → HTTP 语义的还原，以及「同码不同处置」的三个判定入口
 *
 * `errorHttpStatus` 是全前端唯一把业务码翻回状态码的地方：
 * 后端约定 `code = http_status * 100 + 模块号 * 10 + 序号`，
 * 所以判定只按状态段（`code // 100`）做，具体原因仍然看 message。
 * ------------------------------------------------------------------ */

describe('errorHttpStatus', () => {
  it('业务码按百位还原出状态码', () => {
    expect(errorHttpStatus(40121)).toBe(401);
    expect(errorHttpStatus(42900)).toBe(429);
    expect(errorHttpStatus(50000)).toBe(500);
    expect(errorHttpStatus(40900)).toBe(409);
  });

  it('已经是状态码的原样返回（mock 适配器透传 HTTP 状态码）', () => {
    expect(errorHttpStatus(401)).toBe(401);
    expect(errorHttpStatus(429)).toBe(429);
    expect(errorHttpStatus(500)).toBe(500);
  });

  it('小于 1000 的非状态码数字也原样返回，不去凑整', () => {
    expect(errorHttpStatus(999)).toBe(999);
    expect(errorHttpStatus(0)).toBe(0);
  });

  it('非有限数字原样返回，不当成 0 状态码', () => {
    expect(Number.isFinite(errorHttpStatus(Number.NaN))).toBe(false);
    expect(errorHttpStatus(Number.POSITIVE_INFINITY)).toBe(Number.POSITIVE_INFINITY);
  });
});

describe('ApiError', () => {
  it('默认 code 是 -1（连不上服务），details 缺省为 undefined', () => {
    const error = new ApiError('出错了');
    expect(error.code).toBe(-1);
    expect(error.details).toBeUndefined();
    expect(error.name).toBe('ApiError');
    expect(error.message).toBe('出错了');
  });

  it('带 details 时原样保留（同码不同处置靠它区分）', () => {
    const error = new ApiError('状态已变', 40900, { reason: 'state_changed' });
    expect(error.code).toBe(40900);
    expect(error.details).toEqual({ reason: 'state_changed' });
  });
});

describe('isUnauthorizedError', () => {
  it('401 判为登录态失效', () => {
    expect(isUnauthorizedError(new ApiError('登录状态已失效', 40121))).toBe(true);
    expect(isUnauthorizedError(new ApiError('登录状态已失效', 401))).toBe(true);
  });

  it('其它状态码与普通异常都不算', () => {
    expect(isUnauthorizedError(new ApiError('没有权限', 40300))).toBe(false);
    expect(isUnauthorizedError(new Error('登录状态已失效'))).toBe(false);
    expect(isUnauthorizedError(null)).toBe(false);
  });
});

describe('isStateChanged', () => {
  it('409 且 details.reason 为 state_changed 才算乐观锁落败', () => {
    expect(isStateChanged(new ApiError('状态已变', 40900, { reason: 'state_changed' }))).toBe(true);
  });

  it('其它 reason、其它状态码、普通异常都不算', () => {
    expect(isStateChanged(new ApiError('冲突', 40900, { reason: 'other' }))).toBe(false);
    expect(isStateChanged(new ApiError('状态已变', 40900))).toBe(false);
    expect(isStateChanged(new Error('state_changed'))).toBe(false);
  });
});

describe('isConfirmChargedRequired', () => {
  it('details 标记 confirmChargedRequired 或 reason 为 confirm_charged_required 都算', () => {
    expect(
      isConfirmChargedRequired(new ApiError('可能已扣费', 40900, { confirmChargedRequired: true })),
    ).toBe(true);
    expect(
      isConfirmChargedRequired(new ApiError('可能已扣费', 40900, { reason: 'confirm_charged_required' })),
    ).toBe(true);
  });

  it('没有这些标记就不算', () => {
    expect(isConfirmChargedRequired(new ApiError('普通冲突', 40900, { reason: 'state_changed' }))).toBe(
      false,
    );
    expect(isConfirmChargedRequired(new ApiError('普通冲突', 40900))).toBe(false);
    expect(isConfirmChargedRequired(new Error('confirmChargedRequired'))).toBe(false);
  });
});
