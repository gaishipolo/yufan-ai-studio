/** 统一响应包装：后端所有接口都返回该结构 */
export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T | null;
}

/** 分页响应 */
export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}

/** 分页请求参数 */
export interface PageParams {
  page?: number;
  pageSize?: number;
}

/** 业务错误码：0 表示成功 */
export const API_CODE_OK = 0;

/**
 * 从业务码还原 HTTP 语义。
 *
 * 后端约定 `code = http_status * 100 + 模块号 * 10 + 序号`（见 `core/exceptions.py`），
 * 因此 `code // 100` 恒等于 HTTP 状态码：40121 → 401、42900 → 429、50000 → 500。
 *
 * 前端**不要**按完整业务码分支——每个模块在自己的号段里编号（identity 的登录失败是
 * 40121 而不是框架的 40100），写死具体码会在换个模块或调整序号时静默失效。
 * 只按状态段判断，具体原因仍然看 `message`。
 *
 * mock 适配器不造业务码，直接透传 HTTP 状态码（401 / 429），这里一并兼容。
 */
export function errorHttpStatus(code: number): number {
  if (!Number.isFinite(code) || code < 1_000) return code;
  return Math.floor(code / 100);
}

export class ApiError extends Error {
  readonly code: number;
  /**
   * 后端错误里的附加信息（`details`）。
   *
   * 只在「同码不同处置」时使用，例如删除共享资产返回 409 并带
   * `canRevokeAndDelete`：界面据此把按钮换成「撤销共享并删除」，
   * 而不是让用户自己去猜顺序。判定仍然以后端为准。
   */
  readonly details: unknown;

  constructor(message: string, code: number = -1, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.details = details;
  }
}

/**
 * 这次失败是不是「乐观锁落败」。
 *
 * 后端给 `409 + details.reason === 'state_changed'`：数据没坏、动作没生效，
 * 只是你读到的那一份状态被别的写入者先改了。它随时会发生（轮询写进度时点删除），
 * 所以处置是「重读权威状态」，不是「报一个错误让用户自己刷新」。
 * 判定收在这里，与 `isUnauthorizedError` 同处：同码不同处置的入口只留一个。
 */
export function isStateChanged(error: unknown): boolean {
  return error instanceof ApiError
    && (error.details as {reason?: string} | null | undefined)?.reason === 'state_changed';
}

/**
 * 这次失败重试是否要求「可能已扣费的二次确认」。
 *
 * 后端对已带 `externalId` 的失败任务返回 `409 + details.confirmChargedRequired === true`，
 * 前端据此把重试按钮切换为「已核对，仍要重提」并带上 `confirmCharged=true`；
 * 不再靠正则匹配中文文案，避免提示语微调后确认开关悄然失效。
 */
export function isConfirmChargedRequired(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  const details = error.details as { confirmChargedRequired?: unknown; reason?: unknown } | null | undefined;
  return details?.confirmChargedRequired === true || details?.reason === 'confirm_charged_required';
}

/**
 * 这次失败是不是「登录态失效」。
 *
 * 401 有专门的处理路径（拦截器清场 + 守卫跳登录页），
 * 其余失败必须走错误态展示 —— 两者不能混为一谈，所以判定收在一处。
 */
export function isUnauthorizedError(error: unknown): boolean {
  return error instanceof ApiError && errorHttpStatus(error.code) === 401;
}
