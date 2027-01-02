import { useEffect, useState } from 'react';
import { Button, FormField, Modal, Notice, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useCreateCardSubmission } from '@app/entities/teardown/api/teardown.queries';

export function SubmitCardModal({
  open,
  versionId,
  onClose,
}: {
  open: boolean;
  versionId: string;
  onClose: () => void;
}) {
  const create = useCreateCardSubmission();
  const [platform, setPlatform] = useState('');
  const [account, setAccount] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setPlatform('');
    setAccount('');
    setError('');
  }, [open]);

  const submit = async () => {
    const name = platform.trim();
    if (!name) {
      setError('请填写送审平台');
      return;
    }
    setError('');
    try {
      const created = await create.mutateAsync({
        versionId,
        platform: name,
        account: account.trim(),
      });
      toast(`已提交送审单 ${created.code}`, 'success');
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : '提交送审失败');
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="提交卡审" width={420}>
      <div className="flex flex-col gap-3 p-4.5">
        <Notice tone="info">
          提交时会对当前版本做正式预检；高风险和中风险清零才会生成送审单。
        </Notice>
        <FormField label="送审平台" htmlFor="submit-card-platform" required>
          <TextInput
            id="submit-card-platform"
            value={platform}
            onChange={(e) => setPlatform(e.target.value)}
            maxLength={60}
            placeholder="例如：抖音 / 小红书"
          />
        </FormField>
        <FormField label="账号" htmlFor="submit-card-account">
          <TextInput
            id="submit-card-account"
            value={account}
            onChange={(e) => setAccount(e.target.value)}
            maxLength={60}
            placeholder="可选，例如：小店账号"
          />
        </FormField>
        {error && (
          <p role="alert" className="text-meta text-danger">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-1.5">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={create.isPending}
            onClick={() => void submit()}
          >
            提交送审
          </Button>
        </div>
      </div>
    </Modal>
  );
}
