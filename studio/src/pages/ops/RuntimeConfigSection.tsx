import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { driverApi } from '@/entities/model/api/driver.api';
import { modelKeys } from '@/entities/model/api/model.queries';
import { Button, FormField, Notice, Panel, Switch, TextInput } from '@/shared/ui';
import type { ConfigItemOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';

/**
 * 运行时配置：改数据库中的加密配置（白名单、供应商接入项与功能开关），
 * 保存后本副本立即生效，其它副本约 1–2 秒内收敛。
 *
 * 输入框自己会说清楚状态，不靠旁边的说明文字：
 * - 非密钥项 value 就是当前生效值；
 * - 密钥项 value 永远是空的，掩码放在 placeholder —— 看得到是哪把 key，
 *   一输入新值占位符自动让位，不输入就是不改；
 * - 只读项置灰 + 锁图标，原因放在 title 里（悬停可见，不占版面）。
 */

const VENDOR_GROUP = '供应商接入';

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

  return (
    <FormField
      label={visibleLabel}
      htmlFor={id}
      required={item.required}
      error={missing ? '必填项当前未配置' : undefined}
    >
      <TextInput
        id={id}
        value={value}
        onChange={(event) => onChange(item.key, event.target.value)}
        disabled={!editable}
        autoComplete="off"
        aria-invalid={missing || undefined}
        placeholder={item.secret ? (item.masked || '未配置') : undefined}
        title={
          fromEnv
            ? '由进程环境变量提供，页面改动不会影响生效值'
            : item.hint || undefined
        }
        aria-label={item.label}
      />
    </FormField>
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

export default function RuntimeConfigSection() {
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

  const items = data?.items ?? [];
  const groups = data?.groups ?? ['白名单', VENDOR_GROUP];
  const editableItems = items.filter((item) => item.editable !== false);
  // 开关是即时动作：切换就保存，不参与「保存配置」这一批
  const batchItems = editableItems.filter((item) => item.inputType !== 'boolean');
  // 密钥的「原值」视为空：掩码在 placeholder 里，不是输入框的值，输入才算改
  const baseline = (item: ConfigItemOut) => (item.secret ? '' : (item.value ?? ''));
  const hasDraft = batchItems.some(
    (item) => (drafts[item.key] ?? '') !== baseline(item),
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
    for (const item of batchItems) {
      const draft = drafts[item.key] ?? '';
      if (draft !== baseline(item)) values[item.key] = draft;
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
            {hasDraft ? (
              <span className="text-micro text-warn-deep">有未保存修改</span>
            ) : null}
            <Button
              onClick={save}
              disabled={mutation.isPending || !hasDraft}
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
                            disabled={!item.editable || mutation.isPending}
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