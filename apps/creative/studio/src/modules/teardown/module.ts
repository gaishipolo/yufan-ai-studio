import { Activity, Clapperboard, ClipboardCheck, ClipboardList, Film, GitCompareArrows, NotebookPen, Package, ShieldCheck, Sparkles, Swords } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';
import ReportFeedbackOpsSection from '@app/features/teardown/ui/ReportFeedbackOpsSection';

/** 创意拆解产品：顶栏独立切换，侧栏为 创意库 / 产品 / 竞品 / 拆片对比 / AI 洞察。 */
export default defineModule({
  id: 'teardown',
  title: '创意拆解',
  product: 'teardown',
  routes: [
    {
      path: 'teardown/library',
      load: () => import('@app/pages/teardown/LibraryPage'),
      permissions: ['page:teardown-library'],
      nav: { label: '创意库', icon: Clapperboard, group: '创意拆解', groupOrder: 10, order: 1 },
    },
    {
      path: 'teardown/products',
      load: () => import('@app/pages/teardown/ProductsPage'),
      permissions: ['page:teardown-products'],
      nav: { label: '产品', icon: Package, group: '创意拆解', groupOrder: 10, order: 2 },
    },
    {
      path: 'teardown/competitors',
      load: () => import('@app/pages/teardown/CompetitorsPage'),
      permissions: ['page:teardown-competitors'],
      nav: { label: '竞品', icon: Swords, group: '创意拆解', groupOrder: 10, order: 3 },
    },
    {
      path: 'teardown/compare',
      load: () => import('@app/pages/teardown/ComparePage'),
      permissions: ['page:teardown-compare'],
      nav: { label: '拆片对比', icon: GitCompareArrows, group: '创意拆解', groupOrder: 10, order: 4 },
    },
    {
      path: 'teardown/ai-insight',
      load: () => import('@app/pages/teardown/InsightPage'),
      permissions: ['page:teardown-ai-insight'],
      nav: { label: 'AI 洞察', icon: Sparkles, group: '创意拆解', groupOrder: 10, order: 5 },
    },
    {
      path: 'teardown/scripts',
      load: () => import('@app/pages/teardown/ScriptLibraryPage'),
      permissions: ['page:teardown-scripts'],
      nav: { label: '创意脚本', icon: NotebookPen, group: '创意拆解', groupOrder: 10, order: 6 },
    },
    {
      path: 'teardown/scripts/:scriptId',
      load: () => import('@app/pages/teardown/ScriptDeskPage'),
      permissions: ['page:teardown-scripts'],
    },
    {
      path: 'teardown/compliance',
      load: () => import('@app/pages/teardown/CompliancePage'),
      permissions: ['page:teardown-compliance'],
      nav: { label: '卡审台', icon: ShieldCheck, group: '创意拆解', groupOrder: 10, order: 7 },
    },
    {
      path: 'teardown/reviews',
      load: () => import('@app/pages/teardown/ReviewsPage'),
      permissions: ['page:teardown-reviews'],
      nav: { label: '审稿台', icon: ClipboardCheck, group: '创意拆解', groupOrder: 10, order: 8 },
    },
    {
      path: 'teardown/reviews/:reviewId',
      load: () => import('@app/pages/teardown/ReviewsPage'),
      permissions: ['page:teardown-reviews'],
    },
    {
      path: 'teardown/work-orders',
      load: () => import('@app/pages/teardown/WorkOrdersPage'),
      permissions: ['page:teardown-work-orders'],
      nav: { label: '制作单', icon: ClipboardList, group: '创意拆解', groupOrder: 10, order: 9 },
    },
    {
      path: 'teardown/work-orders/:workOrderId',
      load: () => import('@app/pages/teardown/WorkOrderDetailPage'),
      permissions: ['page:teardown-work-orders'],
    },
    {
      path: 'teardown/deliverables',
      load: () => import('@app/pages/teardown/DeliverablesPage'),
      permissions: ['page:teardown-deliverables'],
      nav: { label: '成片', icon: Film, group: '创意拆解', groupOrder: 10, order: 10 },
    },
    {
      path: 'teardown/deliverables/:deliverableId',
      load: () => import('@app/pages/teardown/DeliverableDetailPage'),
      permissions: ['page:teardown-deliverables'],
    },
    {
      path: 'teardown/jobs',
      load: () => import('@app/pages/teardown/JobsPage'),
      permissions: ['page:teardown-library'],
      nav: { label: '任务进度', icon: Activity, group: '创意拆解', groupOrder: 10, order: 11 },
    },
    {
      path: 'teardown/remake',
      load: () => import('@app/pages/teardown/RemakePage'),
      permissions: ['page:teardown-remake'],
    },
    {
      path: 'teardown/templates',
      load: () => import('@app/pages/teardown/TemplatesPage'),
      permissions: ['page:teardown-templates'],
    },
    {
      path: 'teardown/items/:itemId',
      load: () => import('@app/pages/teardown/ItemDetailPage'),
      permissions: ['page:teardown-library'],
    },
  ],
  slots: [
    // 运维面板「拆解结果反馈」闭环区块（点踩处理队列）：挂到公共 OpsPage 的插槽
    { name: 'ops.sections', component: ReportFeedbackOpsSection, order: 20 },
  ],
});
