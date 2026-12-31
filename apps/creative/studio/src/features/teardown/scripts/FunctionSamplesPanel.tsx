import { Button, Skeleton } from '@/shared/ui';
import { useScriptReferencePatterns } from '@app/entities/teardown/api/teardown.queries';
import type { ScriptReferenceSentenceOut } from '@/shared/api/schema';
import { referenceSourceFromSample, writeReferenceDrag } from './shotReference';

export default function FunctionSamplesPanel({
  onInsert,
}: {
  onInsert: (sample: ScriptReferenceSentenceOut) => void;
}) {
  const q = useScriptReferencePatterns();
  const groups = q.data?.groups ?? [];
  return (
    <section
      aria-label="句式样本"
      className="flex flex-col gap-3 rounded-xl border border-line bg-panel p-3"
    >
      <h2 className="text-sm font-medium text-ink">句式样本</h2>
      {q.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        groups.map((g) => (
          <div key={g.function} className="flex flex-col gap-1.5">
            <div className="flex items-center gap-1.5">
              <span className="text-meta font-medium text-ink">{g.label}</span>
              <span className="text-meta text-ink-mute">{g.total ?? 0}</span>
            </div>
            {(g.samples ?? []).length === 0 ? (
              <p className="text-meta text-ink-mute">暂无样本</p>
            ) : (
              (g.samples ?? []).map((s, i) => (
                <div
                  key={(s.reportId ?? '') + '-' + (s.sentenceIndex ?? i)}
                  draggable
                  onDragStart={(e) => {
                    const ref = referenceSourceFromSample(s);
                    if (ref) writeReferenceDrag(e.dataTransfer, ref);
                  }}
                  className="rounded-lg border border-line-soft bg-panel-soft/40 p-2"
                >
                  <p className="text-meta text-ink">{s.text}</p>
                  <div className="mt-1 flex items-center justify-between gap-2 text-meta text-ink-mute">
                    <span className="truncate">{s.itemTitle || '—'}</span>
                    <Button size="sm" variant="ghost" onClick={() => onInsert(s)}>
                      插入
                    </Button>
                  </div>
                </div>
              ))
            )}
          </div>
        ))
      )}
    </section>
  );
}
