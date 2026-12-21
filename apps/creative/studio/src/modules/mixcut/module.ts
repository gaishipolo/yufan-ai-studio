import { BadgeCheck, Clapperboard, Film, Library, ListChecks } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';
import VoiceoverTermsSection from '@app/features/mixcut/ui/VoiceoverTermsSection';

/** 混剪产品：与 AI 工作台通过顶栏切换隔离，侧栏只显示这五页。 */
export default defineModule({
  id: 'mixcut',
  title: '混剪',
  product: 'mixcut',
  routes: [
    {
      path: 'mixcut/assets',
      load: () => import('@app/pages/mixcut/AssetsPage'),
      permissions: ['page:mixcut-assets'],
      nav: { label: '镜头库', icon: Library, group: '混剪', groupOrder: 10, order: 1 },
    },
    {
      path: 'mixcut/library',
      load: () => import('@app/pages/mixcut/LibraryPage'),
      // 成片库看的是「能看任务就能看」的成片：复用任务中心页面权限，
      // 已有混剪角色无需额外授权（接口侧另判 mixcut:order:read / read:any / review）。
      permissions: ['page:mixcut-tasks'],
      nav: { label: '成片库', icon: Film, group: '混剪', groupOrder: 10, order: 2 },
    },
    {
      path: 'mixcut/create',
      load: () => import('@app/pages/mixcut/CreateOrderPage'),
      permissions: ['page:mixcut-create'],
      nav: { label: '创建工单', icon: Clapperboard, group: '混剪', groupOrder: 10, order: 3 },
    },
    {
      path: 'mixcut/tasks',
      load: () => import('@app/pages/mixcut/TaskCenterPage'),
      permissions: ['page:mixcut-tasks'],
      nav: { label: '任务中心', icon: ListChecks, group: '混剪', groupOrder: 10, order: 4 },
    },
    {
      path: 'mixcut/review',
      load: () => import('@app/pages/mixcut/ReviewPage'),
      permissions: ['page:mixcut-review'],
      nav: { label: '审片', icon: BadgeCheck, group: '混剪', groupOrder: 10, order: 5 },
    },
  ],
  slots: [
    // 运维页的「口播词表」分区属于混剪产品：通过注册表 slot 挂载，
    // 公共 OpsPage 不认识混剪；工作台应用不加载本模块时这一栏自然不出现。
    { name: 'ops.sections', component: VoiceoverTermsSection, order: 10 },
  ],
});