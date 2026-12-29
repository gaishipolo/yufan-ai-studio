import { BarChart3, ListChecks, Table2 } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';

/** 柚柚兔数据：只读接入投放报表与任务审核进度。 */
export default defineModule({
  id: 'yyt',
  title: '柚柚兔数据',
  product: 'yyt',
  routes: [
    {
      path: 'yyt/analytics',
      load: () => import('@app/pages/yyt/AnalyticsPage'),
      permissions: ['page:yyt-analytics'],
      nav: { label: '复盘分析', icon: Table2, group: '柚柚兔数据', groupOrder: 20, order: 1 },
    },
    {
      path: 'yyt/reports',
      load: () => import('@app/pages/yyt/ReportsPage'),
      permissions: ['page:yyt-reports'],
      nav: { label: '投放报表', icon: BarChart3, group: '柚柚兔数据', groupOrder: 20, order: 2 },
    },
    {
      path: 'yyt/tasks',
      load: () => import('@app/pages/yyt/TasksPage'),
      permissions: ['page:yyt-tasks'],
      nav: { label: '任务与审核', icon: ListChecks, group: '柚柚兔数据', groupOrder: 20, order: 3 },
    },
  ],
});
