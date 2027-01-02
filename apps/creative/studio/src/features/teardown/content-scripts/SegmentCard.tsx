import type { ContentScriptBenchmarkIn } from '@/shared/api/schema';
import { Button, Select, TextInput } from '@/shared/ui';
import {
  ASSIGN_OPTIONS,
  MAX_BENCHMARKS_PER_SEGMENT,
  SEGMENT_KEYS,
  SEGMENT_META,
  assignLabel,
  formatRange,
  type AssignMode,
  type EditableSegment,
  type SegmentKey,
} from './meta';

export interface SegmentCardProps {
  segment: EditableSegment;
  index: number;
  readOnly?: boolean;
  /** 已被其它段占用的段位 key（不允许改名撞车） */
  unavailableKeys?: SegmentKey[];
  onChange?: (patch: Partial<EditableSegment>) => void;
  onRemove?: () => void;
  onPickBenchmark?: () => void;
  onRemoveBenchmark?: (benchmarkIndex: number) => void;
}

function benchmarkKey(bench: ContentScriptBenchmarkIn, index: number): string {
  return `${bench.reportId ?? ''}|${bench.segmentIndex ?? 0}|${bench.shotId ?? ''}|${index}`;
}

export function SegmentCard({
  segment,
  index,
  readOnly = false,
  unavailableKeys = [],
  onChange,
  onRemove,
  onPickBenchmark,
  onRemoveBenchmark,
}: SegmentCardProps) {
  const meta = SEGMENT_META[segment.key];
  return (
    <article
      className="overflow-hidden rounded-card border border-line bg-panel"
      aria-label={`第 ${index + 1} 段 ${meta.label}`}
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-line-soft bg-panel-soft/40 px-3.5 py-2.5">
        <span className="font-mono text-meta tabular-nums text-ink-mute">
          {String(index + 1).padStart(2, '0')}
        </span>
        {readOnly ? (
          <span className="text-xs font-medium text-ink">{meta.label}</span>
        ) : (
          <Select
            aria-label={`第 ${index + 1} 段段位`}
            value={segment.key}
            options={SEGMENT_KEYS.filter(
              (key) => key === segment.key || !unavailableKeys.includes(key),
            ).map((key) => ({ value: key, label: SEGMENT_META[key].label }))}
            onChange={(e) => onChange?.({ key: e.target.value as SegmentKey })}
            className="w-40"
          />
        )}
        <span className="text-meta text-ink-mute">对标 {segment.benchmark.length}</span>
        {!readOnly && (
          <div className="ml-auto flex items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              disabled={segment.benchmark.length >= MAX_BENCHMARKS_PER_SEGMENT}
              title={
                segment.benchmark.length >= MAX_BENCHMARKS_PER_SEGMENT
                  ? `每段最多 ${MAX_BENCHMARKS_PER_SEGMENT} 条对标`
                  : undefined
              }
              onClick={onPickBenchmark}
            >
              选对标
            </Button>
            <Button size="sm" variant="ghost" onClick={onRemove} aria-label={`删除第 ${index + 1} 段`}>
              删除
            </Button>
          </div>
        )}
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <section
          className="border-b border-line-soft px-3.5 py-3 lg:border-b-0 lg:border-r"
          aria-label="对标同段话术"
        >
          <p className="text-meta text-ink-mute">对标原片 · 同段话术</p>
          {segment.benchmark.length === 0 ? (
            <p className="mt-2 text-meta text-ink-mute">未选对标</p>
          ) : (
            <ul className="mt-2 flex flex-col gap-2">
              {segment.benchmark.map((bench, benchIndex) => (
                <li
                  key={benchmarkKey(bench, benchIndex)}
                  className="rounded-md border border-line-soft bg-panel-soft/50 px-2.5 py-2 text-meta"
                >
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <p className="flex flex-wrap items-center gap-x-1.5 text-ink-soft">
                        <span className="font-medium text-ink">
                          {bench.label || '未命名段落'}
                        </span>
                        <span className="font-mono tabular-nums text-ink-mute">
                          {formatRange(bench.startSec, bench.endSec)}
                        </span>
                      </p>
                      {bench.itemTitle && (
                        <p className="mt-0.5 line-clamp-1 text-ink-mute">{bench.itemTitle}</p>
                      )}
                      {bench.excerpt && (
                        <p className="mt-1 line-clamp-3 leading-relaxed text-ink-soft">
                          {bench.excerpt}
                        </p>
                      )}
                    </div>
                    {!readOnly && (
                      <button
                        type="button"
                        aria-label={`移除对标 ${benchIndex + 1}`}
                        className="shrink-0 text-meta text-ink-mute transition-colors hover:text-danger"
                        onClick={() => onRemoveBenchmark?.(benchIndex)}
                      >
                        移除
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="px-3.5 py-3">
          <p className="text-meta text-ink-mute">我们的脚本（口播）</p>
          {readOnly ? (
            <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-ink">
              {segment.content || <span className="text-ink-mute">—</span>}
            </p>
          ) : (
            <textarea
              aria-label={`第 ${index + 1} 段口播`}
              value={segment.content}
              onChange={(e) => onChange?.({ content: e.target.value })}
              rows={4}
              maxLength={4000}
              placeholder="这一段怎么说…"
              className="mt-1 w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
            />
          )}
          <div className="mt-2.5 grid gap-2 sm:grid-cols-2">
            <div>
              <p className="text-meta text-ink-mute">画面</p>
              {readOnly ? (
                <p className="mt-1 whitespace-pre-wrap text-xs text-ink-soft">
                  {segment.visual || '—'}
                </p>
              ) : (
                <TextInput
                  aria-label={`第 ${index + 1} 段画面`}
                  value={segment.visual}
                  onChange={(e) => onChange?.({ visual: e.target.value })}
                  maxLength={2000}
                  placeholder="画面怎么拍"
                  className="mt-1"
                />
              )}
            </div>
            <div>
              <p className="text-meta text-ink-mute">字幕</p>
              {readOnly ? (
                <p className="mt-1 whitespace-pre-wrap text-xs text-ink-soft">
                  {segment.subtitle || '—'}
                </p>
              ) : (
                <TextInput
                  aria-label={`第 ${index + 1} 段字幕`}
                  value={segment.subtitle}
                  onChange={(e) => onChange?.({ subtitle: e.target.value })}
                  maxLength={2000}
                  placeholder="屏幕字幕"
                  className="mt-1"
                />
              )}
            </div>
          </div>
          <div className="mt-2.5 max-w-44">
            <p className="text-meta text-ink-mute">派给谁</p>
            {readOnly ? (
              <p className="mt-1 text-xs text-ink-soft">{assignLabel(segment.assignMode)}</p>
            ) : (
              <Select
                aria-label={`第 ${index + 1} 段派给谁`}
                value={segment.assignMode}
                options={ASSIGN_OPTIONS}
                onChange={(e) => onChange?.({ assignMode: e.target.value as AssignMode })}
                className="mt-1"
              />
            )}
          </div>
        </section>
      </div>
    </article>
  );
}
