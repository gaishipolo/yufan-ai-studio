import { useCan } from '@/shared/access';
import { PageHeader } from '@/shared/ui';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { PrecheckPanel } from './PrecheckPanel';
import { RulesPanel } from './RulesPanel';
import { SubmissionQueue } from './SubmissionQueue';

export default function CompliancePage() {
  const canManage = useCan('teardown:compliance_manage');
  return (
    <TeardownShell>
      <PageHeader title="卡审台" />
      <div className="mt-4 grid items-start gap-3 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.3fr)_minmax(0,1fr)]">
        <RulesPanel canManage={canManage} />
        <PrecheckPanel />
        <SubmissionQueue />
      </div>
    </TeardownShell>
  );
}
