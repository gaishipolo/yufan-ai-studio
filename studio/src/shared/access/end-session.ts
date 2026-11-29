import { requestLogout } from '@/shared/api/auth';
import { queryClient } from '@/shared/api/query-client';
import { useSessionStore, type SignOutReason } from './session';

/* ------------------------------------------------------------------
 * 结束会话 —— 唯一的出口
 *
 * 会话有**五条**结束路径，分别落在五个文件里：
 *   manual        用户点退出（widgets/user-menu/use-sign-out）
 *   expired       令牌到点且续期失败（use-session-watch）、冷启动换票被拒（SessionBootstrap）
 *   unauthorized  任意接口 401 且续期失败（shared/api/http 的拦截器）
 *   external      另一个标签页退出（use-session-watch 的 storage 监听）
 *   password      本人刚改过密码（features/auth/ChangePasswordModal）——
 *                 后端 `revoke_all` 已经把会话吊销，前端只是把本地状态跟上
 *
 * 只有第一条会经过 React 组件，另外三条都是**被动发生**的：用户不会在那时
 * 想到「该有人清缓存了」。以前清缓存的 `queryClient.clear()` 只写在手动退出里，
 * 于是「401 → 回登录页 → 同标签页换账号登录」会在 staleTime 内把上一个账号的
 * 生图历史、角色列表当成新账号的数据渲染出来——用户会当成数据串了报过来。
 *
 * 所以「结束会话」本身必须是原子的：清会话状态 + 清查询缓存，一处写完，
 * 五个入口都调它。清缓存是幂等的，多调一次无害，不存在顺序陷阱。
 *
 * 跳转仍然不在**这里**做：路由守卫读 status 自己会重定向，
 * 拦截器不碰路由（否则拦截器与路由会互相打架）。
 *
 * ------------------------------------------------------------------
 * 哪些路径会通知服务端
 *
 * 后端有 `POST /identity/logout`（作废当前会话，幂等）。只要清场前手里还有
 * access，除 `external` 外都尽力调一次：
 *   - manual：用户明确说「让我下线」，必须真的作废；
 *   - expired / unauthorized：本地会话不可用，但旧 access 仍能解析出 sid，
 *     服务端那条 refresh 会话可能还能活 7 天，必须吊销；
 *   - password：服务端改密已 `revoke_all`，多调一次无害；
 *   - external：另一个标签页退出时已经调过。
 *
 * 顺序是**先清本地、再发请求**，而且请求不阻塞、失败不报错：
 * 反过来会出现「网络断了就退不出去」，用户被困在一个已经不想待的页面里。
 * 请求要用清场**之前**取下的令牌——store 清空后拦截器注不进鉴权头，
 * 服务端就不知道该吊销哪一条会话（见 `shared/api/auth` 的旁路通道）。
 * ------------------------------------------------------------------ */

export function endSession(reason: SignOutReason = 'manual') {
  const { token } = useSessionStore.getState();

  useSessionStore.getState().signOut(reason);
  queryClient.clear();

  if (token && reason !== 'external') {
    // 除了「别的标签页已经调过」之外，只要手上还有 access 就尽力吊销：
    // expired / unauthorized 也可能留着一条仍可用 7 天的 refresh 会话。
    // fire-and-forget：退出体验优先于「确认服务端已作废」，失败也只是提前过期。
    void Promise.resolve(requestLogout(token)).catch(() => undefined);
  }
}
