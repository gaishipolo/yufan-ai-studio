import type { ScriptTask } from './types';

export const SCRIPT_SELECTION_STALE_MESSAGE = '该镜头已重新拆解，请重新选择镜头';

/** 旧脚本/重拆后选择失效提示；有效时返回空串。 */
export function scriptSelectionNotice(
  task: Pick<ScriptTask, 'selectionStale' | 'selectionError'>,
): string {
  if (!task.selectionStale) return '';
  return task.selectionError || SCRIPT_SELECTION_STALE_MESSAGE;
}

/** 任务所选镜头的当前序号范围（优先用后端按稳定编号解析出的镜头）。 */
export function scriptTaskShotRangeLabel(
  task: Pick<ScriptTask, 'shots' | 'brief' | 'selectionStale'>,
): string {
  const indices =
    task.shots.length > 0
      ? task.shots.map((shot) => shot.index)
      : (task.brief.shotIndices ?? []);
  if (indices.length === 0) return task.selectionStale ? '镜头已重新拆解' : '未选镜头';
  if (indices.length === 1) return `镜 ${indices[0]}`;
  return `镜 ${indices[0]}–${indices[indices.length - 1]}`;
}
