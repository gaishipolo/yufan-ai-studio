export { createRegistry } from './create-registry';
export { defineModule } from './define-module';
export { firstAccessiblePath } from './first-accessible';
export { navGroupsForProduct, productDef, productForPath } from './products';
export { RegistryProvider } from './RegistryProvider';
export { Slot } from './Slot';
export { useRegistry, useOptionalRegistry } from './use-registry';
export type {
  AppModule,
  AppRegistry,
  ModuleRouteDef,
  NavGroup,
  NavItemDef,
  Permission,
  ResolvedNavItem,
  ResolvedRoute,
  ResolvedSlot,
  RouteNavDef,
  SlotContribution,
  SlotName,
} from './types';
export type { ProductDef, ProductId } from '@/shared/config/products';
