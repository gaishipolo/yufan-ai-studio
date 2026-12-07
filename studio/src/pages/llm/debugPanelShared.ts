import { ApiError } from '@/shared/api/types';

/** 两个 LLM 调试页共用的等宽结果框样式。 */
export const DEBUG_CODE_BOX =
  'scroll-thin max-h-72 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-line-soft bg-panel-soft p-3 font-mono text-micro leading-relaxed text-ink';

export function debugErrorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : String(error);
}