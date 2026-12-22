import { Bot } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';

/**
 * 混剪/拆解工作台的 LLM 配置入口：页面主体在共享层，两个调试页签由本产品挂入。
 * 顶级菜单 page:llm 与接口码 llm_config:* 分开：路由守卫管进不进页面，接口码由后端逐个校验。
 */
export default defineModule({
  id: 'llm',
  title: 'LLM 配置',
  routes: [
    {
      path: 'llm',
      load: () => import('@app/pages/llm/LlmConfigPage'),
      permissions: ['page:llm'],
      nav: {
        label: 'LLM 配置',
        icon: Bot,
        group: '运维',
        groupOrder: 10,
        order: 2,
      },
    },
  ],
});
