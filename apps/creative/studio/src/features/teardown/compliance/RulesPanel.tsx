import { useState } from 'react';
import { Plus, ShieldCheck, Upload } from 'lucide-react';
import type { ComplianceRuleOut } from '@/shared/api/schema';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Pager,
  Panel,
  PanelHeader,
  SearchInput,
  Segmented,
  Skeleton,
} from '@/shared/ui';
import { useComplianceRules } from '@app/entities/teardown/api/teardown.queries';
import { RuleFormModal } from './RuleFormModal';
import { RuleImportModal } from './RuleImportModal';
import { MATCH_TYPE_LABELS, isVisualRule, riskMeta, ruleScopeText, ruleTermsText } from './meta';

type RuleFilter = 'all' | 'high' | 'visual' | 'inactive';

const FILTER_OPTIONS: { value: RuleFilter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'high', label: '高风险' },
  { value: 'visual', label: '画面类' },
  { value: 'inactive', label: '已下架' },
];

const PAGE_SIZE = 20;

export function RulesPanel({ canManage }: { canManage: boolean }) {
  const [filter, setFilter] = useState<RuleFilter>('all');
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ComplianceRuleOut | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const q = useComplianceRules({
    q: keyword.trim(),
    riskLevel: filter === 'high' ? 'high' : '',
    visual: filter === 'visual',
    status: filter === 'inactive' ? 'inactive' : '',
    page,
    pageSize: PAGE_SIZE,
  });
  const items = q.data?.items ?? [];
  const summary = q.data?.summary;
  const total = q.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };
  const openEdit = (rule: ComplianceRuleOut) => {
    if (!canManage) return;
    setEditing(rule);
    setFormOpen(true);
  };

  return (
    <Panel>
      <PanelHeader
        title="卡审规则库"
        meta={`${summary?.active ?? 0} 生效 / ${summary?.total ?? 0} 条`}
        actions={
          canManage ? (
            <>
              <Button size="sm" variant="ghost" icon={<Upload size={13} />} onClick={() => setImportOpen(true)}>
                导入
              </Button>
              <Button size="sm" variant="primary" icon={<Plus size={13} />} onClick={openCreate}>
                新建规则
              </Button>
            </>
          ) : undefined
        }
      />
      <div className="flex flex-col gap-2">
        <SearchInput
          aria-label="搜索规则编号、违规类型或词条"
          placeholder="搜编号 / 违规类型 / 词条"
          value={keyword}
          onChange={(e) => {
            setKeyword(e.target.value);
            setPage(1);
          }}
        />
        <Segmented
          aria-label="规则筛选"
          options={FILTER_OPTIONS}
          value={filter}
          onChange={(value) => {
            setFilter(value);
            setPage(1);
          }}
        />
      </div>

      <div className="mt-3">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState title="规则库加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<ShieldCheck size={22} />}
            title={keyword.trim() ? '没有匹配的规则' : '还没有卡审规则'}
            description={keyword.trim() ? '换个关键词或切换筛选。' : '新建规则或导入规则表。'}
          />
        ) : (
          <ul className="flex flex-col">
            {items.map((rule) => {
              const risk = riskMeta(rule.riskLevel);
              const inactive = rule.status === 'inactive';
              return (
                <li key={rule.id} className="border-b border-line-soft last:border-b-0">
                  <button
                    type="button"
                    aria-disabled={!canManage}
                    aria-label={`${rule.code} ${rule.violationType ?? ''}`}
                    onClick={() => openEdit(rule)}
                    className={`w-full px-1 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${
                      canManage ? 'hover:bg-panel-soft/50' : 'cursor-default'
                    }`}
                  >
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-meta text-ink-mute">{rule.code}</span>
                      <Chip tone={risk.tone}>{risk.label}</Chip>
                      {isVisualRule(rule) && <Chip>画面类</Chip>}
                      {inactive && <Chip tone="default">已下架</Chip>}
                      <span className="ml-auto text-meta text-ink-mute">
                        {MATCH_TYPE_LABELS[rule.matchType ?? ''] ?? rule.matchType}
                      </span>
                    </span>
                    <span className="mt-1 block text-xs font-medium text-ink">
                      {rule.violationType || '未分类'}
                    </span>
                    <span className="mt-1 block break-words text-meta text-ink-soft">
                      {ruleTermsText(rule)}
                    </span>
                    <span className="mt-1 flex flex-wrap gap-x-2 text-meta text-ink-mute">
                      <span>{ruleScopeText(rule)}</span>
                      {rule.safeReplacement && <span>改法：{rule.safeReplacement}</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {totalPages > 1 && (
          <div className="mt-3">
            <Pager page={page} totalPages={totalPages} busy={q.isFetching} onChange={setPage} />
          </div>
        )}
      </div>

      <RuleFormModal open={formOpen} rule={editing} onClose={() => setFormOpen(false)} />
      <RuleImportModal open={importOpen} onClose={() => setImportOpen(false)} />
    </Panel>
  );
}
