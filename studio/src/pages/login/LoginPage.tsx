import { Navigate, useLocation } from 'react-router-dom';
import { Info, Sparkles } from 'lucide-react';
import { LoginForm } from '@/features/auth/LoginForm';
import { useSubject } from '@/shared/access/use-access';
import { useSessionStatus } from '@/shared/access/use-session';
import { firstAccessiblePath } from '@/shared/registry';
import { useRegistry } from '@/shared/registry/use-registry';
import type { LoginRedirectState } from '@/shared/access/RequireAuth';
import type { SignOutReason } from '@/shared/access/session';
import {
  APP_BRAND,
  APP_BRAND_EN,
  APP_NAME,
  APP_VERSION,
  LOGIN_PATH,
} from '@/shared/config/app';
import { useThemeStore } from '@/shared/theme/theme';
import { FullPageLoader } from '@/shared/ui/FullPageLoader';
import { BrandMark, Notice, Toaster } from '@/shared/ui';
import { ThemeSwitch } from '@/widgets/top-bar/ThemeSwitch';
import { SilkClothCanvas } from './SilkClothCanvas';

const SESSION_ENDED_NOTICE: Partial<Record<SignOutReason, string>> = {
  expired: '登录状态已过期，请重新登录后继续。',
  unauthorized: '登录状态已失效（可能已在别处被重置），请重新登录。',
  external: '此账号已在其他标签页退出登录。',
  password: '密码已修改，所有设备已退出登录，请用新密码重新登录。',
};

/**
 * 奢品 3D 流金丝绸登录页（`layout: 'bare'`）。
 *
 * 全屏 Three.js 实时飘动香槟金真丝画布 + 悬浮光学磨砂玻璃登录舱；
 * 完整保留会话恢复、权限落地页与深链接回跳逻辑。
 */
export default function LoginPage() {
  const status = useSessionStatus();
  const subject = useSubject();
  const registry = useRegistry();
  const location = useLocation();
  const theme = useThemeStore((state) => state.theme);
  const state = location.state as LoginRedirectState | null;
  const from = state?.from;
  const notice = state?.reason ? SESSION_ENDED_NOTICE[state.reason] : undefined;

  if (status === 'loading') return <FullPageLoader label="正在恢复登录状态…" />;

  if (status === 'authenticated') {
    const target = from && from !== LOGIN_PATH ? from : firstAccessiblePath(subject, registry);
    return <Navigate to={target} replace />;
  }

  return (
    <div className="relative min-h-screen overflow-hidden bg-canvas text-ink">
      {/* Three.js 实时 3D 飘动香槟金真丝画布 */}
      <SilkClothCanvas theme={theme} />

      {/* 极克制的左侧文字护航遮罩，让大面积实拍真丝完整透出 */}
      <div
        aria-hidden="true"
        className="login-hero-scrim pointer-events-none fixed inset-0 z-0 opacity-85"
      />

      {/* 顶栏浮层：纯代码高精 YF Logo + 昼夜主题切换 */}
      <header className="relative z-10 mx-auto flex max-w-[1440px] items-center justify-between px-6 pt-6 md:px-12 md:pt-8">
        <div className="flex items-center gap-3.5 rounded-pill border border-line/60 bg-panel/55 px-4 py-2 shadow-float backdrop-blur-2xl">
          <BrandMark size={36} />
          <div className="flex flex-col leading-none">
            <b className="text-lead font-semibold tracking-[.22em] text-ink">{APP_BRAND}</b>
            <span className="mt-1 font-mono text-micro font-medium tracking-[.22em] text-gold-deep">
              {APP_BRAND_EN}
            </span>
          </div>
          <div className="hidden h-5 w-px bg-line-strong sm:block" />
          <span className="hidden text-body font-medium tracking-[.04em] text-ink-soft sm:inline">
            {APP_NAME}
          </span>
        </div>

        <ThemeSwitch />
      </header>

      {/* 主体：左宏大品牌叙事 + 右悬浮液态光学玻璃登录舱 */}
      <div className="relative z-10 mx-auto grid min-h-[calc(100vh-96px)] max-w-[1440px] items-center gap-10 px-6 py-10 md:grid-cols-[1.15fr_minmax(0,440px)] md:px-12 lg:gap-16">
        <aside className="hidden flex-col justify-center animate-fadeIn md:flex">
          <div className="inline-flex w-fit items-center gap-2 rounded-pill border border-gold-line bg-panel/65 px-3.5 py-1.5 font-mono text-micro font-medium tracking-[.16em] text-gold-deep shadow-card backdrop-blur-xl">
            <span className="h-1.5 w-1.5 rounded-full bg-gold" aria-hidden />
            AI CINEMA STUDIO · {APP_VERSION}
          </div>

          <p className="mt-6 text-hero font-semibold leading-[1.16] tracking-[-.02em] text-ink">
            从一句创意
            <br />
            到可直接投放的短视频
          </p>

          <p className="mt-5 max-w-[460px] text-lead leading-[1.7] text-ink">
            分镜、生成、素材与审核在同一条流水线上完成，
            团队按角色分工，权限精确到按钮。
          </p>

          <div className="mt-8 max-w-[440px] rounded-panel border border-gold-line/60 bg-panel/65 p-5 shadow-float backdrop-blur-2xl">
            <ul className="divide-y divide-line/70">
              {[
                '全链路任务追踪，失败自动重试',
                '多模型与时长按项目统一编排',
                '账号、角色、权限点三层精细管控',
              ].map((item) => (
                <li
                  key={item}
                  className="flex items-center gap-2.5 py-2.5 text-body text-ink first:pt-0 last:pb-0"
                >
                  <Sparkles size={14} className="shrink-0 text-gold" aria-hidden />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>

          <p className="mt-8 font-mono text-meta tracking-[.1em] text-ink-soft">
            © 2026 {APP_BRAND} {APP_BRAND_EN} · INTERNAL STUDIO EDITION
          </p>
        </aside>

        <main className="mx-auto w-full max-w-[420px] animate-popIn">
          <div className="glass-panel rounded-panel border border-gold-line/70 p-7 shadow-pop sm:p-8">
            <div className="mb-6">
              <div className="font-mono text-micro font-medium tracking-[.2em] text-gold-deep">
                STUDIO ACCESS
              </div>
              <h1 className="mt-1.5 text-display font-semibold tracking-[-.01em] text-ink">
                登录
              </h1>
              <p className="mt-1.5 text-xs leading-[1.6] text-ink-mute">
                忘记密码请联系管理员重置。
              </p>
            </div>

            {notice && (
              <Notice tone="warning" className="mb-4">
                <span className="flex items-start gap-1.5">
                  <Info size={14} className="mt-0.5 shrink-0" aria-hidden />
                  {notice}
                </span>
              </Notice>
            )}

            <LoginForm />
          </div>
        </main>
      </div>

      <Toaster />
    </div>
  );
}
