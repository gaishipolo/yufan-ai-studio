import { Link, useLocation } from 'react-router-dom';
import { Slot } from '@/shared/registry/Slot';
import { BrandMark } from '@/shared/ui';
import { APP_BRAND, APP_BRAND_EN, APP_NAME, APP_VERSION, HOME_PATH } from '@/shared/config/app';
import { PRODUCTS } from '@/shared/config/products';
import { productHomePath } from '@/shared/registry/first-accessible';
import { productForPath } from '@/shared/registry/products';
import { useRegistry } from '@/shared/registry/use-registry';
import { useSubject } from '@/shared/access/use-access';
import { UserMenu } from '@/widgets/user-menu/UserMenu';
import { ProductSwitch } from './ProductSwitch';
import { ThemeSwitch } from './ThemeSwitch';

export function TopBar() {
  const registry = useRegistry();
  const subject = useSubject();
  const { pathname } = useLocation();
  const currentProductId = productForPath(registry.routes, pathname);
  const currentProduct = PRODUCTS.find((item) => item.id === currentProductId);
  const brandTarget = currentProduct
    ? productHomePath(subject, registry, currentProduct)
    : HOME_PATH;

  return (
    <header className="sticky top-0 z-30">
      <div className="glass-bar relative flex h-16 items-center justify-between px-4 md:px-6 2xl:px-7">
        <Link
          to={brandTarget}
          className="group flex min-w-0 items-center gap-3 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
        >
          <BrandMark size={36} className="group-hover:scale-[1.04]" />
          <div className="flex shrink-0 flex-col leading-none whitespace-nowrap">
            <b className="text-lead font-semibold tracking-[.18em] text-ink">{APP_BRAND}</b>
            <span className="mt-1 font-mono text-micro font-medium tracking-[.18em] text-gold-deep">
              {APP_BRAND_EN}
            </span>
          </div>
          <div className="hidden h-5 w-px shrink-0 bg-line-strong sm:block" />
          <span className="hidden whitespace-nowrap text-body font-medium tracking-[.02em] text-ink sm:inline">
            {currentProduct?.id === 'mixcut'
              ? '智能混剪工作台'
              : currentProduct?.id === 'teardown'
                ? '创意拆解工作台'
                : APP_NAME}
          </span>
          <span className="hidden shrink-0 whitespace-nowrap rounded-pill border border-gold-line bg-gold-soft px-2 py-0.5 font-mono text-micro font-medium tabular-nums text-gold-deep xl:inline">
            {APP_VERSION}
          </span>
        </Link>

        {/* 大屏居中悬浮光学胶囊产品切换（匹配方向 A 极净建筑对称） */}
        <div className="hidden lg:absolute lg:left-1/2 lg:block lg:-translate-x-1/2">
          <ProductSwitch />
        </div>

        <div className="flex shrink-0 items-center gap-2.5">
          <div className="lg:hidden">
            <ProductSwitch />
          </div>
          <ThemeSwitch />
          <Slot name="topbar.actions" />
          <UserMenu />
        </div>
      </div>

      <div className="film-edge" aria-hidden />
    </header>
  );
}
