import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { driverApi } from '@/entities/model/api/driver.api';
import { modelKeys } from '@/entities/model/api/model.queries';
import { Button, FormField, Notice, Panel, Segmented, Switch, TextInput } from '@/shared/ui';
import type { ConfigItemOut } from '@/shared/api/schema';
import { changedFields } from './draft';
import { ApiError } from '@/shared/api/types';

/**
 * 运行时配置：改数据库中的加密配置（白名单、混剪范围限制、供应商接入项与功能开关），
 * 保存后本副本立即生效，其它副本约 1–2 秒内收敛。
 *
 * 输入框自己会说清楚状态，不靠旁边的说明文字：
 * - 非密钥项 value 就是当前生效值；
 * - 密钥项 value 永远是空的，掩码放在 placeholder —— 看得到是哪把 key，
 *   一输入新值占位符自动让位，不输入就是不改；
 * - 只读项置灰 + 锁图标，原因放在 title 里（悬停可见，不占版面）。
 *
 * 每项下面还有一行「来源 · 默认值」：来源是环境变量时改库不生效，默认值决定
 * 「取消改动 / 留空」之后回到哪。整数项在前端先按后端同一套区间挡一遍，
 * 非法值（零、负数、超范围）当场说明原因并禁用保存。
 *
 * 「当前值」是运行时会用的那个值：环境变量写成 `yes` 这类合法别名时后端已经
 * 归一成 `true`，写成 `abc` 这类非法值后端直接给默认值并附 `warning`。页面
 * 不自己解释原文，否则开关的显示态会和运行态相反。
 */

const VENDOR_GROUP = '供应商接入';

/**
 * 一项配置的「来源 · 默认值」说明。
 *
 * 只写来源不够：看不到默认值，用户取消改动后不知道会回到哪；只写默认值也不够：
 * 当前值可能来自环境变量，改库根本不生效。两项都摆在行下面，不改文案就都看得见。
 */
function sourceText(item: ConfigItemOut): string {
  // 常态（库里覆盖、又没有默认值）不占一行：每项都挂一句「来源：数据库」只是噪声。
  if (!item.default && item.source === 'database') return '';
  const source =
    item.source === 'environment'
      ? '环境变量（只读）'
      : item.source === 'database'
        ? '数据库'
        : '默认值';
  if (item.source === 'default') {
    return item.default
      ? `来源：默认值（尚未覆盖，默认 ${item.default}）`
      : '来源：默认值（尚未覆盖）';
  }
  return item.default
    ? `来源：${source} · 默认 ${item.default}`
    : `来源：${source}`;
}

/** 整数项的取值范围文案；与后端校验口径一致（只认十进制正整数）。 */
function rangeText(item: ConfigItemOut): string {
  const min = item.minimum;
  const max = item.maximum;
  if (min == null && max == null) return '整数';
  if (min != null && max != null) return `${min}–${max} 的整数`;
  if (min != null) return `不小于 ${min} 的整数`;
  return `不大于 ${max} 的整数`;
}

/**
 * 整数项在提交前的校验：后端会拒，但让人先在这里看到原因，不必等一次往返。
 * 留空 = 恢复默认值（与其它可选配置项一致），不算非法。
 */
function integerError(item: ConfigItemOut, raw: string): string | undefined {
  if (item.inputType !== 'integer') return undefined;
  const text = raw.trim();
  if (!text) return undefined;
  const range = rangeText(item);
  if (!/^[0-9]+$/.test(text)) {
    return `只能是 ${range}（不能带负号、小数点或单位）`;
  }
  const value = Number(text);
  if (
    (item.minimum != null && value < item.minimum) ||
    (item.maximum != null && value > item.maximum)
  ) {
    return `必须是 ${range}（当前 ${value}）`;
  }
  return undefined;
}

function splitVendor(label: string): { vendor: string; field: string } {
  const parts = label.trim().split(/\s+/);
  if (parts.length < 2) return { vendor: '', field: label };
  return { vendor: parts[0], field: parts.slice(1).join(' ') };
}

function SectionHeading({
  id,
  title,
  hint,
}: {
  id: string;
  title: string;
  hint?: string;
}) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <h3 id={id} className="text-lead font-semibold tracking-[.2px] text-ink">
        {title}
      </h3>
      {hint ? <p className="text-micro text-ink-mute">{hint}</p> : null}
    </div>
  );
}

function ConfigRow({
  item,
  value,
  label,
  onChange,
}: {
  item: ConfigItemOut;
  value: string;
  label?: string;
  onChange: (key: string, value: string) => void;
}) {
  const id = `config-${item.key.toLowerCase().replace(/_/g, '-')}`;
  const editable = item.editable !== false;
  const fromEnv = item.source === 'environment';
  /* 必填但当前没配：白名单这类项留空 = 校验只剩兜底规则，
     后端也会拒绝写空值，页面得先让人看见这件事。 */
  const missing = Boolean(item.required) && !item.secret && !item.configured;
  const visibleLabel = label ?? item.label;
  const invalid = integerError(item, value);
  const error = missing ? '必填项当前未配置' : invalid;

  const choices = item.choices ?? [];
  if (item.inputType === 'select' && choices.length > 0) {
    const current = value || item.default || choices[0].value;
    return (
      <div className="flex min-w-0 flex-col gap-0.5">
        <FormField label={visibleLabel} htmlFor={id} required={item.required}>
          <Segmented
            options={choices.map((choice) => ({
              value: choice.value,
              label: choice.label,
            }))}
            value={current}
            onChange={(next) => onChange(item.key, next)}
            disabledValues={
              editable ? undefined : choices.map((choice) => choice.value)
            }
            aria-label={item.label}
          />
        </FormField>
        {item.hint ? <p className="text-micro text-ink-mute">{item.hint}</p> : null}
        {sourceText(item) ? (
          <p className="text-micro text-ink-mute">{sourceText(item)}</p>
        ) : null}
        {item.warning ? (
          <p className="text-micro text-warn-deep">{item.warning}</p>
        ) : null}
      </div>
    );
  }

  return (
    // 外面这层 div 是必须的：ConfigRow 被放进 grid 当作单元格，返回 Fragment 会让
    // 「来源」那行单独占一格，输入框和说明就错位了。
    <div className="flex min-w-0 flex-col gap-0.5">
      <FormField
        label={visibleLabel}
        htmlFor={id}
        required={item.required}
        hint={item.inputType === 'integer' ? rangeText(item) : undefined}
        error={error}
      >
        <TextInput
          id={id}
          value={value}
          onChange={(event) => onChange(item.key, event.target.value)}
          disabled={!editable}
          autoComplete="off"
          inputMode={item.inputType === 'integer' ? 'numeric' : undefined}
          aria-invalid={Boolean(error) || undefined}
          placeholder={
            item.secret
              ? item.masked || '未配置'
              : item.inputType === 'integer' && item.default
                ? `留空恢复默认 ${item.default}`
                : undefined
          }
          title={
            fromEnv
              ? '由进程环境变量提供，页面改动不会影响生效值'
              : item.hint || undefined
          }
          aria-label={item.label}
        />
      </FormField>
      {sourceText(item) ? (
        <p className="text-micro text-ink-mute">{sourceText(item)}</p>
      ) : null}
      {item.warning ? (
        <p className="text-micro text-warn-deep">{item.warning}</p>
      ) : null}
    </div>
  );
}

function SwitchRow({
  item,
  checked,
  disabled,
  onToggle,
}: {
  item: ConfigItemOut;
  checked: boolean;
  /**
   * 只表示「正在保存」；只读（环境变量）由 item.editable 自己管，
   * 否则只读开关的状态文字会变成「保存中…」，看不出到底是开还是关。
   */
  disabled: boolean;
  onToggle: (key: string, value: string) => void;
}) {
  const id = `config-${item.key.toLowerCase().replace(/_/g, '-')}`;
  const editable = item.editable !== false && !disabled;
  const fromEnv = item.source === 'environment';

  return (
    <div
      className="flex items-start justify-between gap-4 rounded-card border border-line-soft bg-panel-soft/60 px-3.5 py-3"
      title={
        fromEnv
          ? '由进程环境变量提供，页面改动不会影响生效值'
          : item.hint || undefined
      }
    >
      <div className="min-w-0">
        <label htmlFor={id} className="text-meta font-medium text-ink-soft">
          {item.label}
        </label>
        {item.hint ? (
          <p className="mt-0.5 text-micro text-ink-mute">{item.hint}</p>
        ) : null}
        {sourceText(item) ? (
          <p className="mt-0.5 text-micro text-ink-mute">{sourceText(item)}</p>
        ) : null}
        {item.warning ? (
          <p className="mt-0.5 text-micro text-warn-deep">{item.warning}</p>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Switch
          id={id}
          checked={checked}
          disabled={!editable}
          onChange={(next) => onToggle(item.key, next ? 'true' : 'false')}
          ariaLabel={item.label}
        />
        <span className="text-meta text-ink-soft">
          {disabled ? '保存中…' : checked ? '开启' : '关闭'}
        </span>
      </div>
    </div>
  );
}

export default function RuntimeConfigSection({
  groups: groupFilter,
}: {
  /** 只展示这些分组（运维页按分类分页切换用）；不传 = 全部展示。 */
  groups?: readonly string[];
} = {}) {
  const queryClient = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ['ops', 'runtime-config'],
    queryFn: driverApi.config,
  });
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<string[] | null>(null);

  useEffect(() => {
    // 非密钥项回填当前值；密钥项留空，掩码在 placeholder 里。
    // 开关自动保存后同样会触发 refetch——此时保留用户还没保存的文本框草稿，
    // 否则切一次开关就把正在编辑的白名单/网关冲掉。
    setDrafts((prev) => {
      const fresh: Record<string, string> = {};
      for (const item of data?.items ?? []) {
        const server = item.secret ? '' : (item.value ?? '');
        const keepDraft =
          item.inputType !== 'boolean' &&
          prev[item.key] !== undefined &&
          prev[item.key] !== server;
        fresh[item.key] = keepDraft ? prev[item.key] : server;
      }
      return fresh;
    });
    // 这里**不**清 saved：保存成功会 invalidate 配置查询，refetch 回来的新
    // data 正是这次保存的结果。在这里清掉会让「已生效」一闪而过。
    // 用户下一次编辑（change / toggle）时才清。
  }, [data]);

  const mutation = useMutation({
    mutationFn: driverApi.updateConfig,
    onSuccess: (result) => {
      setSaved(result.updated ?? []);
      if (result.updated?.includes('LIBTV_FREE_QUEUE_ENABLED')) {
        // 免费队列开关会改变 LibTV 模型的 billingMode 选项；让生成页下次读新目录
        void queryClient.invalidateQueries({ queryKey: modelKeys.all });
      }
      void queryClient.invalidateQueries({ queryKey: ['ops', 'runtime-config'] });
    },
  });

  const allowed = groupFilter ? new Set(groupFilter) : null;
  const items = (data?.items ?? []).filter((item) => !allowed || allowed.has(item.group));
  const groups = (data?.groups ?? ['白名单', VENDOR_GROUP]).filter(
    (group) => !allowed || allowed.has(group),
  );
  const editableItems = items.filter((item) => item.editable !== false);
  // 开关是即时动作：切换就保存，不参与「保存配置」这一批
  const batchItems = editableItems.filter((item) => item.inputType !== 'boolean');
// 「有改动」的判定在 draft.ts：只有回填过的字段才算改动。
  const changed = changedFields(drafts, batchItems);
  const hasDraft = changed.length > 0;
  // 前端先挡一道非法值（零、负数、超范围）：后端同样会拒，但没必要先让人等一次往返。
  const hasInvalid = batchItems.some(
    (item) => integerError(item, drafts[item.key] ?? '') !== undefined,
  );

  function change(key: string, value: string) {
    setDrafts((prev) => ({ ...prev, [key]: value }));
    setSaved(null);
  }

  function toggle(key: string, value: string) {
    const previous = drafts[key];
    setDrafts((prev) => ({ ...prev, [key]: value }));
    setSaved(null);
    mutation.mutate(
      { values: { [key]: value } },
      {
        onError: () =>
          setDrafts((prev) => ({ ...prev, [key]: previous ?? '' })),
      },
    );
  }

  function save() {
    setSaved(null);
    const values: Record<string, string> = {};
    for (const item of changed) {
      values[item.key] = drafts[item.key];
    }
    mutation.mutate({ values });
  }

  const visibleGroups = groups
    .map((group) => ({ group, items: items.filter((item) => item.group === group) }))
    .filter((entry) => entry.items.length > 0);

  return (
    <Panel className="p-4">
      <section aria-label="运行时配置">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
          <div>
            <h2 className="text-lead font-semibold tracking-[.2px] text-ink">运行时配置</h2>
            <p className="mt-0.5 text-micro text-ink-mute">
              数据库 · 保存后约 1–2 秒全副本生效
            </p>
          </div>
          <div className="flex items-center gap-2">
            {hasInvalid ? (
              <span className="text-micro text-danger">有非法值，请先修正</span>
            ) : hasDraft ? (
              <span className="text-micro text-warn-deep">有未保存修改</span>
            ) : null}
            <Button
              onClick={save}
              disabled={mutation.isPending || !hasDraft || hasInvalid}
              aria-label="保存配置"
            >
              {mutation.isPending ? '保存中…' : '保存配置'}
            </Button>
          </div>
        </div>

        {isLoading && <p className="mt-4 text-meta text-ink-mute">加载配置中…</p>}
        {error && (
          <Notice tone="error" title="配置读取失败" className="mt-3">
            {error instanceof ApiError ? error.message : '请查看后端日志'}
          </Notice>
        )}
        {mutation.isError && (
          <Notice tone="error" title="保存失败" className="mt-3">
            {mutation.error instanceof ApiError ? mutation.error.message : '请查看后端日志'}
          </Notice>
        )}
        {saved && (
          <Notice tone="success" title="已生效" className="mt-3">
            {saved.length ? `${saved.length} 项已更新` : '没有需要保存的改动'}
          </Notice>
        )}

        {!isLoading && !error && (
          <div className="mt-4 flex flex-col gap-6">
            {visibleGroups.length === 0 && (
              <p className="text-meta text-ink-mute">当前分类下暂无可配置的项。</p>
            )}
            {visibleGroups.map(({ group, items: groupItems }) => {
              const titleId = `runtime-config-${group}`;
              if (group === VENDOR_GROUP) {
                const vendors = new Map<string, ConfigItemOut[]>();
                for (const item of groupItems) {
                  const { vendor } = splitVendor(item.label);
                  const key = vendor || '其他';
                  vendors.set(key, [...(vendors.get(key) ?? []), item]);
                }
                return (
                  <section key={group} aria-labelledby={titleId}>
                    <SectionHeading
                      id={titleId}
                      title={group}
                      hint="密钥只显示掩码，留空表示不改"
                    />
                    <div className="mt-3 grid grid-cols-1 items-start gap-3 md:grid-cols-2 xl:grid-cols-3">
                      {[...vendors.entries()].map(([vendor, vendorItems]) => (
                        <div
                          key={vendor}
                          className="rounded-card border border-line-soft bg-panel-soft/60 p-3.5"
                        >
                          <h4 className="text-meta font-medium tracking-[.02em] text-ink-soft">
                            {vendor}
                          </h4>
                          <div className="mt-2.5 flex flex-col gap-3">
                            {vendorItems.map((item) => (
                              <ConfigRow
                                key={item.key}
                                item={item}
                                value={drafts[item.key] ?? ''}
                                label={splitVendor(item.label).field}
                                onChange={change}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                );
              }

              /* 组里混着开关与数字项时**逐项**渲染。
                 原来要求整组都是 boolean 才给开关，否则一个开关会退化成一个
                 要手输 true/false 的文本框 —— 用户根本看不出它是开关。
                 而本组件的约定一直是「开关是即时动作：切换就保存，不参与
                 「保存配置」这一批」，逐项渲染才是与这个约定一致的做法。 */
              if (groupItems.some((item) => item.inputType === 'boolean')) {
                return (
                  <section key={group} aria-labelledby={titleId}>
                    <SectionHeading id={titleId} title={group} />
                    <div className="mt-3 flex flex-col gap-2">
{groupItems.map((item) =>
                        item.inputType === 'boolean' ? (
                          <SwitchRow
                            key={item.key}
                            item={item}
                            checked={(drafts[item.key] ?? '') === 'true'}
                            disabled={mutation.isPending}
                            onToggle={toggle}
                          />
                        ) : (
                          /* 同一组里，开关有底座、数字项没有，视觉就参差了。
                             组里混着两类时，非开关项也套上同一个底座。 */
                          <div
                            key={item.key}
                            className="rounded-card border border-line-soft bg-panel-soft/60 px-3.5 py-3"
                          >
                            <ConfigRow
                              item={item}
                              value={drafts[item.key] ?? ''}
                              onChange={change}
                            />
                          </div>
                        ),
                      )}
                    </div>
                  </section>
                );
              }

              return (
                <section key={group} aria-labelledby={titleId}>
                  <SectionHeading
                    id={titleId}
                    title={group}
                    hint={group === '白名单' ? '必填；留空会让落盘与外部入库静默降级' : undefined}
                  />
                  <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                    {groupItems.map((item) => (
                      <ConfigRow
                        key={item.key}
                        item={item}
                        value={drafts[item.key] ?? ''}
                        onChange={change}
                      />
                    ))}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </section>
    </Panel>
  );
}
