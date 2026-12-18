import { BadgeCheck, Clapperboard, Film, Library, ListChecks } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';

/** 混剪产品：与 AI 工作台通过顶栏切换隔离，侧栏只显示这五页。 */
export default defineModule({
  id: 'mixcut',
  title: '混剪',
  product: 'mixcut',
  routes: [
    {
      path: 'mixcut/assets',
      load: () => import('@/pages/mixcut/AssetsPage'),
      permissions: ['page:mixcut-assets'],
      nav: { label: '镜头库', icon: Library, group: '混剪', groupOrder: 10, order: 1 },
    },
    {
      path: 'mixcut/library',
      load: () => import('@/pages/mixcut/LibraryPage'),
      // 成片库看的是「能看任务就能看」的成片：复用任务中心页面权限，
      // 已有混剪角色无需额外授权（接口侧另判 mixcut:order:read / read:any / review）。
      permissions: ['page:mixcut-tasks'],
      nav: { label: '成片库', icon: Film, group: '混剪', groupOrder: 10, order: 2 },
    },
    {
      path: 'mixcut/create',
      load: () => import('@/pages/mixcut/CreateOrderPage'),
      permissions: ['page:mixcut-create'],
      nav: { label: '创建工单', icon: Clapperboard, group: '混剪', groupOrder: 10, order: 3 },
    },
    {
      path: 'mixcut/tasks',
      load: () => import('@/pages/mixcut/TaskCenterPage'),
      permissions: ['page:mixcut-tasks'],
      nav: { label: '任务中心', icon: ListChecks, group: '混剪', groupOrder: 10, order: 4 },
    },
    {
      path: 'mixcut/review',
      load: () => import('@/pages/mixcut/ReviewPage'),
      permissions: ['page:mixcut-review'],
      nav: { label: '审片', icon: BadgeCheck, group: '混剪', groupOrder: 10, order: 5 },
    },
  ],
});