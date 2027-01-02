import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, FormField, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useCreateDeliverable,
  useUploadDeliverableFile,
  useWorkOrders,
} from '@app/entities/teardown/api/teardown.queries';
import { ACTUAL_METHOD_OPTIONS } from './meta';

export function CreateDeliverableModal({
  fixedWorkOrderId,
  onClose,
}: {
  fixedWorkOrderId?: string;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const create = useCreateDeliverable();
  const upload = useUploadDeliverableFile();
  const [workKeyword, setWorkKeyword] = useState('');
  const keyword = workKeyword.trim();
  const worksQ = useWorkOrders(
    { status: 'all', q: keyword, page: 1, pageSize: 100 },
    !fixedWorkOrderId,
  );
  const workOptions = (worksQ.data?.items ?? []).filter(
    (item) => item.status !== 'cancelled',
  );
  const [workOrderId, setWorkOrderId] = useState(fixedWorkOrderId ?? '');
  const [linkUrl, setLinkUrl] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [actualMethod, setActualMethod] = useState('mixcut');
  const [durationText, setDurationText] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!workOrderId) {
      setError('请选择制作单');
      return;
    }
    const link = linkUrl.trim();
    if (!link && !file) {
      setError('成片链接和上传文件至少填一个');
      return;
    }
    let duration: number | null = null;
    if (durationText.trim()) {
      const value = Number(durationText);
      if (!Number.isFinite(value) || value < 0) {
        setError('时长应为不小于 0 的数字');
        return;
      }
      duration = value;
    }
    setError('');
    setBusy(true);
    try {
      let storageKey = '';
      let fileName = '';
      if (file) {
        const uploaded = await upload.mutateAsync(file);
        storageKey = uploaded.storageKey;
        fileName = uploaded.fileName ?? file.name;
      }
      const created = await create.mutateAsync({
        workOrderId,
        linkUrl: link,
        storageKey,
        fileName,
        actualMethod: actualMethod as 'mixcut' | 'live' | 'aigc' | 'other',
        durationSec: duration,
        note: note.trim(),
      });
      toast(`已回填成片 ${created.code}`, 'success');
      onClose();
      navigate(`/teardown/deliverables/${encodeURIComponent(created.id)}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : '回填成片失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open onClose={onClose} title="回填成片" width={540}>
      <div className="flex max-h-[72vh] flex-col gap-3 overflow-y-auto p-4.5">
        {!fixedWorkOrderId && (
          <FormField label="所属制作单" htmlFor="deliverable-work-order" required>
            <TextInput
              aria-label="搜索制作单"
              value={workKeyword}
              onChange={(e) => setWorkKeyword(e.target.value)}
              maxLength={80}
              placeholder="按制作单号或脚本标题搜索"
              className="mb-1.5"
            />
            <Select
              id="deliverable-work-order"
              value={workOrderId}
              options={[
                {
                  value: '',
                  label: worksQ.isLoading
                    ? '制作单加载中…'
                    : worksQ.isError
                      ? '制作单加载失败'
                      : workOptions.length
                        ? keyword
                          ? '选择匹配制作单'
                          : '选择制作单'
                        : keyword
                          ? '没有匹配的制作单'
                          : '暂无可回填的制作单',
                },
                ...workOptions.map((item) => ({
                  value: item.id,
                  label: `${item.code} · ${item.scriptTitle || '未命名脚本'} · v${item.versionNo ?? 0}`,
                })),
              ]}
              onChange={(e) => setWorkOrderId(e.target.value)}
            />
            {worksQ.isError && (
              <div className="mt-1 flex items-center justify-between gap-2 text-meta text-danger">
                <span>制作单加载失败</span>
                <Button size="sm" variant="ghost" onClick={() => void worksQ.refetch()}>
                  重试
                </Button>
              </div>
            )}
          </FormField>
        )}
        <FormField label="成片链接" htmlFor="deliverable-link">
          <TextInput
            id="deliverable-link"
            value={linkUrl}
            onChange={(e) => setLinkUrl(e.target.value)}
            maxLength={1000}
            placeholder="https://…（与上传文件至少填一个）"
          />
        </FormField>
        <div>
          <p className="mb-1.5 text-meta text-ink-soft">上传成片文件</p>
          <input
            type="file"
            aria-label="上传成片文件"
            accept="video/*,.mp4,.mov,.m4v"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-xs text-ink"
          />
          {file && <p className="mt-1 text-meta text-ink-mute">已选：{file.name}</p>}
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <FormField label="实际做法" htmlFor="deliverable-method" required>
            <Select
              id="deliverable-method"
              value={actualMethod}
              options={ACTUAL_METHOD_OPTIONS}
              onChange={(e) => setActualMethod(e.target.value)}
            />
          </FormField>
          <FormField label="成片时长（秒）" htmlFor="deliverable-duration">
            <TextInput
              id="deliverable-duration"
              type="number"
              min={0}
              step={0.1}
              value={durationText}
              onChange={(e) => setDurationText(e.target.value)}
              placeholder="选填，如 31.5"
            />
          </FormField>
        </div>
        <FormField label="成片备注" htmlFor="deliverable-note">
          <TextInput
            id="deliverable-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={500}
            placeholder="实际交付说明（选填）"
          />
        </FormField>
        <Notice tone="info">同一制作单可回填多条成片；第一条成片会自动把制作单置为「已交片」。</Notice>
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
            loading={busy}
            onClick={() => void submit()}
          >
            回填成片
          </Button>
        </div>
      </div>
    </Modal>
  );
}

