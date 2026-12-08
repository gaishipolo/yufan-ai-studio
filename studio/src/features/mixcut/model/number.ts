/**
 * 数值输入的**唯一**夹紧口径：空/非法回下界，小数向下取整，超过上界夹到上界。
 *
 * 与后端 `int` + `ge/le` 对齐：前端先接受 51 / 1.5 再让请求返 422，用户只会看到
 * 一句滞后的错误。上界传 `null` 表示「暂时没有权威上界」，此时只夹下界——
 * 不要退回某个写死的数字。
 */
export function clampWholeNumber(
  value: string,
  min: number,
  max: number | null,
): number {
  const parsed = Math.floor(Number(value));
  const atLeast = Number.isFinite(parsed) ? Math.max(min, parsed) : min;
  return max === null ? atLeast : Math.min(max, atLeast);
}