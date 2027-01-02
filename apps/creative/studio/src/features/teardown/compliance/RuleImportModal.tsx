import { useState } from 'react';
import { Button, Modal, Notice } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useImportComplianceRules } from '@app/entities/teardown/api/teardown.queries';

export function RuleImportModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const importRules = useImportComplianceRules();
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState('');

  const close = () => {
    setFile(null);
    setError('');
    onClose();
  };

  const submit = async () => {
    if (!file) {
      setError('请选择 .xlsx 或 .csv 规则表');
      return;
    }
    setError('');
    try {
      const result = await importRules.mutateAsync(file);
      toast(`已导入 ${result.created ?? 0} 条规则`, 'success');
      close();
    } catch (e) {
      const message = e instanceof Error ? e.message : '导入失败';
      setError(message);
      toast(message, 'error');
    }
  };

  return (
    <Modal open={open} onClose={close} title="导入卡审规则表" width={500}>
      <div className="flex flex-col gap-3 p-4.5">
        <Notice tone="info">
          第一行需为表头：违规类型、词条为必需列；可选 风险等级（高/中/低）、匹配方式（原文/变体/正则）、作用字段（口播/字幕/标题/画面）、平台、行业、依据案例、安全替代、生效开始、生效结束、状态。词条多值用分号或换行分隔。
        </Notice>
        <input
          type="file"
          accept=".xlsx,.xlsm,.csv,text/csv"
          aria-label="选择规则表文件"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            setError('');
          }}
          className="text-xs text-ink"
        />
        {error && <p className="text-meta text-danger">{error}</p>}
        <div className="flex justify-end gap-1.5">
          <Button size="sm" variant="ghost" onClick={close}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={importRules.isPending}
            disabled={!file}
            onClick={() => void submit()}
          >
            开始导入
          </Button>
        </div>
      </div>
    </Modal>
  );
}
