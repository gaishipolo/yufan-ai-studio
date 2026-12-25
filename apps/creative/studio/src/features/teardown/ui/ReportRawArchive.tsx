import { useState } from 'react';
import { ChevronRight, Copy } from 'lucide-react';
import { Button, Notice, Panel, Skeleton } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useReportRaw } from '@app/entities/teardown/api/teardown.queries';

/** 报告页底部「原始档案」：默认折叠，首次展开才请求（脱敏只读），可复制 JSON。 */
export function ReportRawArchive({ reportId }: { reportId: string }) {
  const [opened, setOpened] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const rawQ = useReportRaw(reportId, loaded);
  const raw = rawQ.data;
  const text = raw ? JSON.stringify(raw, null, 2) : '';

  const toggle = () => {
    if (!opened) setLoaded(true);
    setOpened((v) => !v);
  };

  const copy = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast('原始档案已复制', 'success');
    } catch {
      toast('复制失败，请手动选择文本复制', 'error');
    }
  };

  return (
    <Panel className="p-0">
      <button
        type="button"
        aria-expanded={opened}
        onClick={toggle}
        className="flex w-full items-center gap-1.5 px-4.5 py-3 text-left text-xs font-medium text-ink"
      >
        <ChevronRight
          size={13}
          className={
            'text-ink-mute transition-transform ' + (opened ? 'rotate-90' : '')
          }
        />
        原始档案
        <span className="min-w-0 truncate font-normal text-meta text-ink-mute">
          来源快照、原表记录、本次拆片规则
        </span>
      </button>
      {opened && (
        <div className="border-t border-line-soft p-4">
          {rawQ.isLoading ? (
            <Skeleton className="h-32 w-full" />
          ) : rawQ.isError ? (
            <div className="flex flex-wrap items-center gap-2">
              <Notice tone="error">原始档案加载失败</Notice>
              <Button size="sm" onClick={() => void rawQ.refetch()}>
                重试
              </Button>
            </div>
          ) : raw ? (
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Button size="sm" icon={<Copy size={12} />} onClick={() => void copy()}>
                  复制
                </Button>
                {raw.truncated && (
                  <span className="text-meta text-warn-deep">部分内容过长，已截断</span>
                )}
              </div>
              <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-line-soft bg-panel-soft/50 p-3 font-mono text-meta leading-relaxed text-ink-soft">
                {text}
              </pre>
            </div>
          ) : null}
        </div>
      )}
    </Panel>
  );
}
