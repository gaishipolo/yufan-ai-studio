import { Link, useLocation } from 'react-router-dom';
import { can } from '@/shared/access/evaluate';
import { useSubject } from '@/shared/access/use-access';
import { PRODUCTS } from '@/shared/config/products';
import { cn } from '@/shared/lib/cn';
import { productHomePath } from '@/shared/registry/first-accessible';
import { navGroupsForProduct, productForPath } from '@/shared/registry/products';
import { useRegistry } from '@/shared/registry/use-registry';

export function ProductSwitch() {
  const registry = useRegistry();
  const subject = useSubject();
  const { pathname } = useLocation();
  const current = productForPath(registry.routes, pathname);

  const visible = PRODUCTS.filter((product) =>
    navGroupsForProduct(registry.navGroups, product.id).some((group) =>
      group.items.some((item) => can(subject, item.permissions)),
    ),
  );

  if (visible.length === 0) return null;

  return (
    <nav
      aria-label="切换产品"
      className="flex items-center gap-0.5 rounded-pill border border-line bg-panel/75 p-0.5 shadow-well backdrop-blur-md"
    >
      {visible.map((product) => {
        const active = product.id === current;
        const target = active ? pathname : productHomePath(subject, registry, product);
        return (
          <Link
            key={product.id}
            to={target}
            aria-current={active ? 'page' : undefined}
            className={cn(
              'whitespace-nowrap rounded-pill px-3 py-1 text-meta font-medium transition-all duration-200 ease-smooth',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
              active
                ? 'bg-panel text-ink shadow-switch ring-1 ring-inset ring-gold-line'
                : 'text-ink-mute hover:text-ink',
            )}
          >
            {product.label}
          </Link>
        );
      })}
    </nav>
  );
}
