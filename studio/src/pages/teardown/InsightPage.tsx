import { Sparkles } from 'lucide-react';
import { EmptyState, PageHeader, Panel } from '@/shared/ui';
import { TeardownShell } from '@/features/teardown/ui/TeardownShell';

export default function InsightPage() {
  return (
    <TeardownShell active="ai-insight">
      <PageHeader title="AI 洞察" meta={<span>基于已拆解报告的问答案例</span>} />
      <Panel>
        <EmptyState
          icon={<Sparkles size={28} />}
          title="AI 洞察暂未开放"
          description="首版先占位。后续将支持按产品/竞品/标签筛选或手动勾选创意，进行只读问答、统计与对比，结论带出处引用。"
        />
      </Panel>
    </TeardownShell>
  );
}
