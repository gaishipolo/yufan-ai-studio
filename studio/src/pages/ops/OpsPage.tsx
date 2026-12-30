import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { driverApi } from '@/entities/model/api/driver.api';
import { Slot } from '@/shared/registry';
import { PageHeader, Tabs } from '@/shared/ui';
import DriverDirectorySection from './DriverDirectorySection';
import RuntimeConfigSection from './RuntimeConfigSection';
import TagDimensionsSection from './TagDimensionsSection';

/**
 * 运维页：按分类分页，不再把所有配置堆成一条越来越长的页面。
 *
 * 分类（运行时配置的分组）按服务端 `GET /model-driver/config` 的 `groups` 动态装配：
 * - 声明过的分组归到对应页签（生成编排 / 模型与计费 / 内容与资产 / 账号与通知）；
 * - 服务端新出现、这里没归类的分组自动落进「其他配置」—— 新增分组不会在页面上
 *   静默消失；
 * - 标签维度、驱动目录各自一页。
 *
 * 运行时配置的三档页签共用同一个 `RuntimeConfigSection` 实例（只换 `groups` 过滤）：
 * 跨分类切页时未保存的草稿不会丢；其它页签用 `hidden` 挂起而不是卸载。
 */
type TabEntry = { value: string; label: string; groups?: readonly string[] };

const RUNTIME_CATEGORIES: readonly (TabEntry & { groups: readonly string[] })[] = [
  { value: 'generation', label: '生成编排', groups: ['生成编排'] },
  { value: 'models', label: '模型与计费', groups: ['供应商接入', '计费', '功能开关'] },
  { value: 'content', label: '内容与资产', groups: ['白名单', '混剪', '有米云'] },
  { value: 'account', label: '账号与通知', groups: ['浏览器登录', '飞书通知', '工作台'] },
];
const TAGS_TAB: TabEntry = { value: 'tags', label: '标签维度' };
const DRIVERS_TAB: TabEntry = { value: 'drivers', label: '驱动目录' };

function buildTabs(serverGroups: readonly string[] | undefined): TabEntry[] {
  if (serverGroups === undefined) {
    /* 配置还没回来（或读取失败）：先按声明分类摆出来，内容区自己显示加载/错误。 */
    return [...RUNTIME_CATEGORIES, TAGS_TAB, DRIVERS_TAB];
  }
  const used = new Set<string>();
  const runtimeTabs: TabEntry[] = [];
  for (const category of RUNTIME_CATEGORIES) {
    const matched = category.groups.filter((group) => serverGroups.includes(group));
    if (matched.length === 0) continue;
    for (const group of matched) used.add(group);
    runtimeTabs.push({ value: category.value, label: category.label, groups: matched });
  }
  const rest = serverGroups.filter((group) => !used.has(group));
  if (rest.length > 0) runtimeTabs.push({ value: 'other', label: '其他配置', groups: rest });
  return [...runtimeTabs, TAGS_TAB, DRIVERS_TAB];
}

export default function OpsPage() {
  const [active, setActive] = useState('generation');
  /* 与 RuntimeConfigSection 同一个 queryKey：共享缓存，不会多发一次请求。 */
  const config = useQuery({ queryKey: ['ops', 'runtime-config'], queryFn: driverApi.config });
  const tabs = useMemo(() => buildTabs(config.data?.groups), [config.data]);
  const activeTab = tabs.find((tab) => tab.value === active) ?? tabs[0];

  return (
    <>
      <PageHeader title="运维" meta="运行时配置 · 标签维度 · 驱动目录" />
      <Tabs
        items={tabs.map((tab) => ({ value: tab.value, label: tab.label }))}
        value={activeTab.value}
        onChange={setActive}
        className="mb-4"
      />
      <div hidden={!activeTab.groups}>
        <RuntimeConfigSection groups={activeTab.groups} />
        {activeTab.value === 'content' ? <Slot name="ops.sections" /> : null}
      </div>
      <div hidden={activeTab.value !== TAGS_TAB.value}>
        <TagDimensionsSection />
      </div>
      <div hidden={activeTab.value !== DRIVERS_TAB.value}>
        <DriverDirectorySection />
      </div>
    </>
  );
}
