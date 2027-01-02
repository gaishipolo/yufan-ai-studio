import { useEffect, useState } from 'react';
import type { ComplianceRuleIn, ComplianceRuleOut, ComplianceRuleUpdateIn } from '@/shared/api/schema';
import { Button, FormField, Modal, Select, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useCreateComplianceRule,
  useUpdateComplianceRule,
} from '@app/entities/teardown/api/teardown.queries';
import {
  FIELD_OPTIONS,
  MATCH_TYPE_OPTIONS,
  RISK_OPTIONS,
  type RiskLevel,
  type RuleField,
  type RuleMatchType,
} from './meta';

function splitTerms(text: string): string[] {
  return text
    .split(/[;；\n\r]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function splitList(text: string): string[] {
  return text
    .split(/[;；,，、]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function joinList(values?: string[]): string {
  return (values ?? []).join('；');
}

export function RuleFormModal({
  open,
  rule,
  onClose,
}: {
  open: boolean;
  rule: ComplianceRuleOut | null;
  onClose: () => void;
}) {
  const create = useCreateComplianceRule();
  const update = useUpdateComplianceRule();
  const [violationType, setViolationType] = useState('');
  const [riskLevel, setRiskLevel] = useState<RiskLevel>('high');
  const [matchType, setMatchType] = useState<RuleMatchType>('literal');
  const [termsText, setTermsText] = useState('');
  const [fieldScope, setFieldScope] = useState<RuleField[]>(['voiceover', 'subtitle', 'title']);
  const [safeReplacement, setSafeReplacement] = useState('');
  const [basisCase, setBasisCase] = useState('');
  const [platformsText, setPlatformsText] = useState('');
  const [industriesText, setIndustriesText] = useState('');
  const [effectiveFrom, setEffectiveFrom] = useState('');
  const [effectiveTo, setEffectiveTo] = useState('');
  const [status, setStatus] = useState<'active' | 'inactive'>('active');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setViolationType(rule?.violationType ?? '');
    setRiskLevel((rule?.riskLevel as RiskLevel | undefined) ?? 'high');
    setMatchType((rule?.matchType as RuleMatchType | undefined) ?? 'literal');
    setTermsText((rule?.terms ?? []).join('；'));
    const scope = (rule?.fieldScope ?? []).filter((item): item is RuleField =>
      FIELD_OPTIONS.some((option) => option.value === item),
    );
    setFieldScope(scope.length ? scope : ['voiceover', 'subtitle', 'title']);
    setSafeReplacement(rule?.safeReplacement ?? '');
    setBasisCase(rule?.basisCase ?? '');
    setPlatformsText(joinList(rule?.platforms));
    setIndustriesText(joinList(rule?.industries));
    setEffectiveFrom(rule?.effectiveFrom ?? '');
    setEffectiveTo(rule?.effectiveTo ?? '');
    setStatus(rule?.status === 'inactive' ? 'inactive' : 'active');
    setError('');
  }, [open, rule]);

  const toggleField = (field: RuleField) => {
    setFieldScope((prev) =>
      prev.includes(field) ? prev.filter((item) => item !== field) : [...prev, field],
    );
  };

  const submit = async () => {
    const violation = violationType.trim();
    const terms = splitTerms(termsText);
    if (!violation) {
      setError('请填写违规类型');
      return;
    }
    if (terms.length === 0) {
      setError('请填写至少一个词条或正则');
      return;
    }
    if (fieldScope.length === 0) {
      setError('至少选择一个作用字段');
      return;
    }
    if (effectiveFrom && effectiveTo && effectiveFrom > effectiveTo) {
      setError('生效开始日期不能晚于结束日期');
      return;
    }
    setError('');
    try {
      if (rule) {
        const body: ComplianceRuleUpdateIn = {
          violationType: violation,
          riskLevel,
          matchType,
          terms,
          fieldScope,
          platforms: splitList(platformsText),
          industries: splitList(industriesText),
          safeReplacement: safeReplacement.trim(),
          basisCase: basisCase.trim(),
          effectiveFrom: effectiveFrom || null,
          effectiveTo: effectiveTo || null,
          status,
        };
        const saved = await update.mutateAsync({ id: rule.id, body });
        toast(`已保存规则 ${saved.code}`, 'success');
      } else {
        const body: ComplianceRuleIn = {
          violationType: violation,
          riskLevel,
          matchType,
          terms,
          fieldScope,
          platforms: splitList(platformsText),
          industries: splitList(industriesText),
          safeReplacement: safeReplacement.trim(),
          basisCase: basisCase.trim(),
          effectiveFrom: effectiveFrom || null,
          effectiveTo: effectiveTo || null,
          status,
          sourceChannel: 'manual',
        };
        const saved = await create.mutateAsync(body);
        toast(`已新建规则 ${saved.code}`, 'success');
      }
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存规则失败');
    }
  };

  const busy = create.isPending || update.isPending;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={rule ? `编辑规则 ${rule.code}` : '新建规则'}
      width={560}
    >
      <div className="flex max-h-[70vh] flex-col gap-3 overflow-y-auto p-4.5">
        <FormField label="违规类型" htmlFor="rule-violation-type" required>
          <TextInput
            id="rule-violation-type"
            value={violationType}
            onChange={(e) => setViolationType(e.target.value)}
            maxLength={80}
            placeholder="例如：广告法极限词"
          />
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="风险等级" htmlFor="rule-risk-level">
            <Select
              id="rule-risk-level"
              value={riskLevel}
              options={RISK_OPTIONS}
              onChange={(e) => setRiskLevel(e.target.value as RiskLevel)}
            />
          </FormField>
          <FormField label="匹配方式" htmlFor="rule-match-type">
            <Select
              id="rule-match-type"
              value={matchType}
              options={MATCH_TYPE_OPTIONS}
              onChange={(e) => setMatchType(e.target.value as RuleMatchType)}
            />
          </FormField>
        </div>
        <FormField label="词条" htmlFor="rule-terms" required>
          <textarea
            id="rule-terms"
            value={termsText}
            onChange={(e) => setTermsText(e.target.value)}
            rows={3}
            placeholder="多个词条用分号分隔；正则可写 全网最低价|最低价"
            className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
          />
        </FormField>
        <div>
          <p className="mb-1.5 text-meta text-ink-soft">作用字段</p>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {FIELD_OPTIONS.map((option) => (
              <label key={option.value} className="flex items-center gap-1.5 text-xs text-ink">
                <input
                  type="checkbox"
                  checked={fieldScope.includes(option.value)}
                  onChange={() => toggleField(option.value)}
                />
                {option.label}
              </label>
            ))}
          </div>
          <p className="mt-1 text-meta text-ink-mute">本批只扫描口播、字幕、标题；画面提示词规则入库，不参与预检。</p>
        </div>
        <FormField label="安全替代 / 改法建议" htmlFor="rule-safe-replacement">
          <TextInput
            id="rule-safe-replacement"
            value={safeReplacement}
            onChange={(e) => setSafeReplacement(e.target.value)}
            maxLength={500}
            placeholder="命中后建议怎么改"
          />
        </FormField>
        <FormField label="依据案例 / 来源说明" htmlFor="rule-basis-case">
          <textarea
            id="rule-basis-case"
            value={basisCase}
            onChange={(e) => setBasisCase(e.target.value)}
            rows={2}
            maxLength={2000}
            placeholder="为什么属于违规，或来自哪个驳回案例"
            className="w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
          />
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="适用平台" htmlFor="rule-platforms">
            <TextInput
              id="rule-platforms"
              value={platformsText}
              onChange={(e) => setPlatformsText(e.target.value)}
              placeholder="留空 = 通用；多个用分号分隔"
            />
          </FormField>
          <FormField label="适用行业" htmlFor="rule-industries">
            <TextInput
              id="rule-industries"
              value={industriesText}
              onChange={(e) => setIndustriesText(e.target.value)}
              placeholder="留空 = 通用；多个用分号分隔"
            />
          </FormField>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="生效开始" htmlFor="rule-effective-from">
            <TextInput
              id="rule-effective-from"
              type="date"
              value={effectiveFrom}
              onChange={(e) => setEffectiveFrom(e.target.value)}
            />
          </FormField>
          <FormField label="生效结束" htmlFor="rule-effective-to">
            <TextInput
              id="rule-effective-to"
              type="date"
              value={effectiveTo}
              onChange={(e) => setEffectiveTo(e.target.value)}
            />
          </FormField>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-meta text-ink-soft">状态</span>
          <Select
            aria-label="规则状态"
            value={status}
            options={[
              { value: 'active', label: '生效' },
              { value: 'inactive', label: '下架' },
            ]}
            onChange={(e) => setStatus(e.target.value as 'active' | 'inactive')}
            className="w-28"
          />
        </div>
        {error && <p className="text-meta text-danger">{error}</p>}
        <div className="flex justify-end gap-1.5">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button size="sm" variant="primary" loading={busy} onClick={() => void submit()}>
            保存规则
          </Button>
        </div>
      </div>
    </Modal>
  );
}
