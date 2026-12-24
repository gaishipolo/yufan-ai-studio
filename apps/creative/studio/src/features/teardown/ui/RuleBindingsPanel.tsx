import { useState } from 'react';
import { ErrorState, FormField, Panel, PanelHeader, Select, Skeleton } from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useDeleteRuleBinding,
  useProducts,
  useRuleBindings,
  useSetRuleBinding,
  useTemplates,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type { TeardownRuleBindingItem } from '@app/entities/teardown/model/types';

/** 拆解规则绑定：公司默认 + 按商品默认；拆解时未指定模板则按 商品默认 → 公司默认 → 内置模板 解析。 */
export function RuleBindingsPanel() {
  const canManage = useCan('teardown:manage');
  const bindingsQ = useRuleBindings();
  const templatesQ = useTemplates();
  const productsQ = useProducts();
  const setBinding = useSetRuleBinding();
  const deleteBinding = useDeleteRuleBinding();
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const templates = templatesQ.data ?? [];
  const products = productsQ.data ?? [];
  const company = bindingsQ.data?.company ?? null;
  const bindingsByProduct = new Map(
    (bindingsQ.data?.products ?? []).map((b) => [b.productId ?? '', b]),
  );

  const templateOptions = (current: TeardownRuleBindingItem | null, emptyLabel: string) => {
    const options = [
      { value: '', label: emptyLabel },
      ...templates.map((t) => ({
        value: t.id,
        label: t.name + (t.builtIn ? '（内置）' : ''),
      })),
    ];
    const currentId = current?.templateId ?? '';
    if (currentId && !options.some((o) => o.value === currentId)) {
      options.push({ value: currentId, label: current?.templateName || currentId });
    }
    return options;
  };

  const save = async (productId: string, templateId: string) => {
    if (!canManage || busyKey) return;
    setBusyKey(productId || 'company');
    try {
      if (templateId) {
        await setBinding.mutateAsync({ productId, templateId });
        toast('规则已保存', 'success');
      } else {
        await deleteBinding.mutateAsync(productId);
        toast('已取消规则绑定', 'success');
      }
    } catch (e) {
      toast(e instanceof Error && e.message ? e.message : '保存失败，请稍后重试', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <Panel>
      <PanelHeader title="规则绑定" meta="未指定模板时：商品默认 → 公司默认 → 内置模板" />
      {bindingsQ.isLoading ? (
        <Skeleton className="h-36 w-full" />
      ) : bindingsQ.isError ? (
        <ErrorState
          title="规则绑定加载失败"
          error={bindingsQ.error}
          onRetry={() => void bindingsQ.refetch()}
        />
      ) : (
        <div className="flex flex-col gap-3">
          <FormField label="公司默认模板" htmlFor="rule-company-template" className="max-w-sm">
            <Select
              id="rule-company-template"
              block
              value={company?.templateId ?? ''}
              options={templateOptions(company, '未设置（使用内置模板）')}
              disabled={!canManage || busyKey !== null}
              onChange={(e) => void save('', e.target.value)}
            />
          </FormField>
          <div>
            <p className="text-xs font-medium text-ink">按商品默认</p>
            {products.length === 0 ? (
              <p className="mt-1.5 text-meta text-ink-mute">暂无产品</p>
            ) : (
              <div className="mt-1.5 grid grid-cols-1 gap-2 md:grid-cols-2">
                {products.map((p) => {
                  const bound = bindingsByProduct.get(p.id) ?? null;
                  return (
                    <div
                      key={p.id}
                      className="flex flex-wrap items-center gap-2 rounded-lg border border-line-soft bg-panel-soft/40 px-2.5 py-2"
                    >
                      <span className="min-w-0 flex-1 truncate text-xs text-ink" title={p.name}>
                        {p.name}
                      </span>
                      <Select
                        aria-label={'按商品默认：' + p.name}
                        className="w-52"
                        value={bound?.templateId ?? ''}
                        options={templateOptions(bound, '未单独设置')}
                        disabled={!canManage || busyKey !== null}
                        onChange={(e) => void save(p.id, e.target.value)}
                      />
                      {bound && (
                        <span className="w-full text-meta text-ink-mute">
                          {[bound.updatedBy, bound.updatedAt ? formatDateTime(bound.updatedAt) : '']
                            .filter(Boolean)
                            .join(' · ')}
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </Panel>
  );
}
