/** 确认框打开后条件是否还成立：缺项变化或版本变了都不该继续提交。 */
export function confirmStillValid(
  missingCount: number,
  confirmedVersion: number | null,
  currentVersion: number | null | undefined,
): boolean {
  return (
    missingCount === 0 &&
    (confirmedVersion ?? currentVersion ?? null) === (currentVersion ?? null)
  );
}
