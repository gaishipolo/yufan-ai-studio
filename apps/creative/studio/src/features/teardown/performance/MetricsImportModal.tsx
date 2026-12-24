import { useRef, useState } from 'react';
import { Download, RefreshCw, Upload } from 'lucide-react';
import { Button, FormField, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { teardownApi } from '@app/entities/teardown/api/teardown.api';
import {
  useImportMetricsExcel,
  useMatchMetrics,
  usePullMetrics,
} from '@app/entities/teardown/api/teardown.queries';

export function MetricsImportModal({
  open,
  onClose,
  canManage,
}: {
  open: boolean;
  onClose: () => void;
  canManage: boolean;
}) {
  const [mode, setMode] = useState<'excel' | 'yyt'>('excel');
  const [file, setFile] = useState<File | null>(null);
  const [periodStart, setPeriodStart] = useState('');
  const [periodEnd, setPeriodEnd] = useState('');
  const [includeUnspent, setIncludeUnspent] = useState(false);
  const [authorType, setAuthorType] = useState('1');
  const [authorId, setAuthorId] = useState('');
  const [error, setError] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);
  const importExcel = useImportMetricsExcel();
  const pull = usePullMetrics();
  const match = useMatchMetrics();
  const busy = importExcel.isPending || pull.isPending || match.isPending;

  const downloadTemplate = async () => {
    try {
      const blob = await teardownApi.performance.metricsTemplate();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = '柚柚兔投放数据导入模板.xlsx';
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast(e instanceof Error ? e.message : '模板下载失败', 'error');
    }
  };

  const submit = () => {
    setError('');
    if (!canManage) return;
    if (mode === 'excel') {
      if (!file) {
        setError('请选择柚柚兔报表 Excel 文件');
        return;
      }
      importExcel.mutate(
        { file, periodStart, periodEnd, includeUnspent },
        {
          onSuccess: (res) => {
            toast(
              '已导入批次：有效 ' + res.itemCount + ' 条，排除 ' + res.excludedCount + ' 行',
              'success',
            );
            setFile(null);
            onClose();
          },
          onError: (e) => setError(e instanceof Error ? e.message : '导入失败'),
        },
      );
      return;
    }
    if (!periodStart || !periodEnd) {
      setError('从柚柚兔接口拉取时必须填写开始日期和结束日期');
      return;
    }
    if (!authorId.trim()) {
      setError('请填写团队 / 小组 / 成员 ID');
      return;
    }
    pull.mutate(
      {
        startDate: periodStart,
        endDate: periodEnd,
        authorType: Number(authorType) as 1 | 2 | 3,
        authorId: authorId.trim(),
        refresh: true,
      },
      {
        onSuccess: (res) => {
          toast('已拉取 ' + res.pulled + ' 条投放快照', 'success');
          onClose();
        },
        onError: (e) => setError(e instanceof Error ? e.message : '拉取失败'),
      },
    );
  };

  return (
    <Modal open={open} onClose={onClose} title="投放数据" width={620}>
      <div className="flex max-h-[72vh] flex-col gap-3 overflow-y-auto p-4.5">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" icon={<Download size={13} />} onClick={() => void downloadTemplate()}>
            下载 Excel 模板
          </Button>
          <Button
            size="sm"
            icon={<RefreshCw size={13} />}
            loading={match.isPending}
            disabled={!canManage}
            onClick={() =>
              match.mutate(undefined, {
                onSuccess: (res) =>
                  toast(
                    '已重新匹配：已匹配 ' + res.matched + ' · 手动 ' + res.manual + ' · 未匹配 ' + res.unmatched,
                    'success',
                  ),
                onError: (e) => toast(e instanceof Error ? e.message : '匹配失败', 'error'),
              })
            }
          >
            重新匹配素材
          </Button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Button size="sm" variant={mode === 'excel' ? 'primary' : 'secondary'} onClick={() => setMode('excel')}>
            Excel 兜底导入
          </Button>
          <Button size="sm" variant={mode === 'yyt' ? 'primary' : 'secondary'} onClick={() => setMode('yyt')}>
            柚柚兔接口拉取
          </Button>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="统计开始日期" htmlFor="perf-period-start">
            <TextInput
              id="perf-period-start"
              type="date"
              value={periodStart}
              onChange={(e) => setPeriodStart(e.target.value)}
            />
          </FormField>
          <FormField label="统计结束日期" htmlFor="perf-period-end">
            <TextInput
              id="perf-period-end"
              type="date"
              value={periodEnd}
              onChange={(e) => setPeriodEnd(e.target.value)}
            />
          </FormField>
        </div>
        {mode === 'excel' ? (
          <>
            <FormField label="柚柚兔报表 Excel（xlsx，≤8MB）" htmlFor="perf-excel-file" required>
              <input
                ref={fileRef}
                id="perf-excel-file"
                type="file"
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                disabled={!canManage}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="w-full rounded-lg border border-line bg-panel px-3 py-2 text-xs text-ink-soft file:mr-3 file:rounded-pill file:border-0 file:bg-primary-soft file:px-3 file:py-1 file:text-xs file:text-ink"
              />
            </FormField>
            <label className="flex items-center gap-2 text-xs text-ink-soft">
              <input
                type="checkbox"
                checked={includeUnspent}
                disabled={!canManage}
                onChange={(e) => setIncludeUnspent(e.target.checked)}
              />
              也采集未投放素材（消耗为空 / 0 的行）
            </label>
            <p className="text-meta leading-relaxed text-ink-mute">
              同一视频的多条观察行分别保留、不累加；同一文件同区间重复导入幂等。净成交 ROI 暂缓，模板与口径页已标注。
            </p>
          </>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <FormField label="维度" htmlFor="perf-author-type">
                <Select
                  id="perf-author-type"
                  block
                  value={authorType}
                  disabled={!canManage}
                  onChange={(e) => setAuthorType(e.target.value)}
                  options={[
                    { value: '1', label: '团队' },
                    { value: '2', label: '小组' },
                    { value: '3', label: '成员' },
                  ]}
                />
              </FormField>
              <FormField label="团队 / 小组 / 成员 ID" htmlFor="perf-author-id" required>
                <TextInput
                  id="perf-author-id"
                  value={authorId}
                  disabled={!canManage}
                  onChange={(e) => setAuthorId(e.target.value)}
                  placeholder="与柚柚兔素材接口的维度 ID 一致"
                />
              </FormField>
            </div>
            <p className="text-meta leading-relaxed text-ink-mute">
              按所选维度与日期区间分页拉取 /yyt/materials 并落快照；接口只有支付口径（无净成交金额）。
            </p>
          </>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        {!canManage && (
          <Notice tone="info">当前账号只能查看投放数据，导入与重新匹配需要管理权限。</Notice>
        )}
        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon={<Upload size={13} />}
            loading={busy}
            disabled={!canManage}
            onClick={submit}
          >
            {mode === 'excel' ? '开始导入' : '开始拉取'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
