import { BarChart3, Lightbulb, ListChecks, Table2, TrendingUp } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';

/** 数据复盘：柚柚兔投放报表、任务审核、复盘分析与表现分析。 */
export default defineModule({
  id: 'yyt',
  title: '数据复盘',
  product: 'yyt',
  routes: [
    {
      path: 'yyt/analytics',
      load: () => import('@app/pages/yyt/AnalyticsPage'),
      permissions: ['page:yyt-analytics'],
      nav: { label: '复盘分析', icon: Table2, group: '数据复盘', groupOrder: 20, order: 1 },
    },
    {
      path: 'yyt/reports',
      load: () => import('@app/pages/yyt/ReportsPage'),
      permissions: ['page:yyt-reports'],
      nav: { label: '投放报表', icon: BarChart3, group: '数据复盘', groupOrder: 20, order: 2 },
    },
    {
      path: 'yyt/tasks',
      load: () => import('@app/pages/yyt/TasksPage'),
      permissions: ['page:yyt-tasks'],
      nav: { label: '任务与审核', icon: ListChecks, group: '数据复盘', groupOrder: 20, order: 3 },
    },
    {
      path: 'teardown/performance',
      load: () => import('@app/pages/teardown/PerformancePage'),
      permissions: ['page:teardown-performance'],
      nav: { label: '表现分析', icon: TrendingUp, group: '数据复盘', groupOrder: 20, order: 4 },
    },
    {
      path: 'yyt/review',
      load: () => import('@app/pages/teardown/ReviewPage'),
      permissions: ['page:yyt-review'],
      nav: { label: '内容复盘', icon: Lightbulb, group: '数据复盘', groupOrder: 20, order: 5 },
    },
  ],
});
