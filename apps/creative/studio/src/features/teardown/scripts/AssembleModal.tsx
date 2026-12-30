import { useState } from 'react';
import { Button, Chip, Notice, TextInput } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useAssembleCreativeScript } from '@app/entities/teardown/api/teardown.queries';
import type { ScriptSegmentModuleOut } from '@/shared/api/schema';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

export default function AssembleModal({
  modules,
  onClose,
  onDone,
}: {
  modules: ScriptSegmentModuleOut[];
  onClose: () => void;
  onDone: (scriptId: string) => void;
}) {
  const assemble = useAssembleCreativeScript();
  const [productName, setProductName] = useState('');
  const [sellingPoints, setSellingPoints] = useState('');
  const [audience, setAudience] = useState('');
  const [durationSec, setDurationSec] = useState('');
  const [extra, setExtra] = useState('');
  const [error, setError] = useState('');

  const submit = async () => {
    if (!productName.trim()) return;
    setError('');
    try {
      const res = await assemble.mutateAsync({
        moduleIds: modules.map((m) => m.id),
        brief: {
          productName: productName.trim(),
          sellingPoints: sellingPoints.trim(),
          audience: audience.trim(),
          extra: extra.trim(),
          durationSec: Number(durationSec) > 0 ? Number(durationSec) : 0,
        },
      });
      toast('已生成草稿', 'success');
      onDone(res.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : '生成失败');
    }
  };

  return (
    <div
      role="dialog"
      aria-label="拼装生成"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
    >
      <div className="flex max-h-[90vh] w-full max-w-lg flex-col gap-3 overflow-y-auto rounded-xl border border-line bg-panel p-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-ink">拼装生成</h2>
          <Button size="sm" variant="ghost" onClick={onClose}>
            关闭
          </Button>
        </div>
        <div className="flex flex-wrap gap-1">
          {modules.map((m) => (
            <Chip key={m.id}>{m.label || '未标段落'}</Chip>
          ))}
        </div>
        <div className="flex flex-col gap-1 text-meta text-ink-mute">
          产品名
          <TextInput
            aria-label="产品名"
            value={productName}
            onChange={(e) => setProductName(e.target.value)}
            maxLength={80}
            placeholder="要写的产品"
          />
        </div>
        <div className="flex flex-col gap-1 text-meta text-ink-mute">
          卖点（一行一条）
          <textarea
            aria-label="卖点"
            rows={3}
            value={sellingPoints}
            onChange={(e) => setSellingPoints(e.target.value)}
            maxLength={1000}
            className={inputCls}
          />
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            人群
            <TextInput
              aria-label="人群"
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
              maxLength={120}
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            目标时长（秒，0 = 自动）
            <TextInput
              aria-label="目标时长"
              type="number"
              min={0}
              max={600}
              value={durationSec}
              onChange={(e) => setDurationSec(e.target.value)}
            />
          </div>
        </div>
        <div className="flex flex-col gap-1 text-meta text-ink-mute">
          补充要求
          <textarea
            aria-label="补充要求"
            rows={2}
            value={extra}
            onChange={(e) => setExtra(e.target.value)}
            maxLength={1000}
            className={inputCls}
          />
        </div>
        {error && (
          <div className="flex flex-col gap-1">
            <Notice tone="error">{error}</Notice>
            {error.includes('语速校验') && (
              <p className="text-meta text-ink-mute">
                通常直接再点一次「生成草稿」就能通过；也可以把目标时长拉长或减少卖点后再试。
              </p>
            )}
          </div>
        )}
        <div className="flex items-center justify-end gap-2">
          <Button size="sm" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={assemble.isPending}
            disabled={!productName.trim()}
            onClick={() => void submit()}
          >
            生成草稿
          </Button>
        </div>
      </div>
    </div>
  );
}
