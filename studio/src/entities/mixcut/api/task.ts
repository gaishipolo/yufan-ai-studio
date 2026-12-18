/**
 * 任务中心/审片页的唯一取数入口（页面/组件只从这里 import）。
 *
 * 分层：`task.api.ts`（HTTP）→ `task.queries.ts`（React Query/轮询/键）→ 本文件
 * （barrel）。详情/审片/写操作复用既有 `mixcut.queries` 实现，不重复造逻辑。
 */
export { taskApi } from './task.api';
export type {
  MixcutOrderSummaryParams,
  MixcutOrderSummarySort,
} from './task.api';

export {
  taskKeys,
  useMixcutOrderSummaries,
  useMixcutReviewSummaries,
  useRenderError,
  useMixcutOrder,
  useMixcutReviewDetail,
  useReviewMixcutCut,
  useApproveAllMixcutCuts,
  useRetryMixcutCut,
} from './task.queries';

/* 页面同属任务域、但仍由既有实现提供的取数（审片人候选/类别词表/临时成片）。 */
export {
  adaptivePollDelay,
  useMixcutCutSubtitle,
  useMixcutCutVideo,
  useMixcutLibraryCuts,
  useMixcutRenderVideo,
  useMixcutReviewers,
  useMixcutTaxonomy,
  useUpdateMixcutCutSubtitle,
} from './mixcut.queries';
