import { BookOpen, X } from 'lucide-react';
import { Button, ErrorState, Modal, Notice, Skeleton } from '@/shared/ui';
import { usePerformanceMethodology } from '@app/entities/teardown/api/teardown.queries';

export function MethodologyModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const q = usePerformanceMethodology(open);
  const data = q.data;
  return (
    <Modal open={open} onClose={onClose} title="数据口径" width={820}>
      <div className="flex max-h-[70vh] flex-col gap-4 overflow-y-auto p-4.5">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : q.isError ? (
          <ErrorState title="口径加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : !data ? (
          <Notice tone="warning">暂无口径说明</Notice>
        ) : (
          <>
            <p className="text-xs leading-relaxed text-ink-soft">
              <BookOpen size={13} className="mr-1 inline text-gold" />
              版本 {data.version}；{data.disclaimer}
            </p>
            <section className="flex flex-col gap-2">
              {(data.sections ?? []).map((s) => (
                <div key={s.key} className="rounded-lg border border-line-soft bg-panel-soft/50 p-3.5">
                  <h3 className="text-xs font-semibold text-ink">{s.title}</h3>
                  <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-ink-soft">
                    {s.body}
                  </p>
                </div>
              ))}
            </section>
            <section>
              <h3 className="mb-1.5 text-xs font-semibold text-ink">计算公式</h3>
              <div className="overflow-x-auto rounded-lg border border-line-soft">
                <table className="w-full min-w-[520px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                      <th className="px-3 py-2 font-medium">指标</th>
                      <th className="px-3 py-2 font-medium">算法</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(data.formulas ?? []).map((f) => (
                      <tr key={f.key} className="border-b border-line-soft last:border-b-0">
                        <td className="px-3 py-2 text-ink">{f.label}</td>
                        <td className="px-3 py-2 text-ink-soft">{f.formula}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            {(data.deferred ?? []).length > 0 && (
              <Notice tone="warning" title="暂缓口径">
                {(data.deferred ?? []).map((d) => (
                  <p key={d.key} className="mt-1 text-xs leading-relaxed">
                    {d.label}：{d.reason} 计划：{d.planned}
                  </p>
                ))}
              </Notice>
            )}
          </>
        )}
        <div className="flex justify-end border-t border-line-soft pt-3">
          <Button size="sm" icon={<X size={13} />} onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </Modal>
  );
}
