import { defineModule } from '@/shared/registry/define-module';

/**
 * 消息与待办：站内信 + 待办统一收件箱。
 *
 * 入口是顶栏铃铛（最近未读 / 查看全部），因此不占侧栏导航；
 * 路由守卫写页面码 `page:inbox`（接口码 `inbox:read` 归这一页门控）。
 */
export default defineModule({
  id: 'inbox',
  title: '消息与待办',
  routes: [
    {
      path: 'messages',
      load: () => import('@/pages/inbox/InboxPage'),
      permissions: ['page:inbox'],
    },
  ],
});
