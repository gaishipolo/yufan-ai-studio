import { useState } from 'react';
import { ChevronDown, Link2 } from 'lucide-react';
import {
  Button,
  Chip,
  FormField,
  Modal,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import {
  useItemMetrics,
  useLinkItemMetric,
  useUnlinkItemMetric,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';

type MetricKind = 'money' | 'percent' | 'count' | 'ratio';

const METRIC_META: Record<string, { label: string; kind: MetricKind }> = {
  cost: { label: '消耗', kind: 'money' },
  pay: { label: '成交金额', kind: 'money' },
  orders: { label: '成交订单数', kind: 'count' },
  roi: { label: '支付 ROI', kind: 'ratio' },
  shows: { label: '展示次数', kind: 'count' },
  clicks: { label: '点击次数', kind: 'count' },
  click_rate: { label: '点击率', kind: 'percent' },
  converts: { label: '转化数', kind: 'count' },
  convert_rate: { label: '转化率', kind: 'percent' },
  convert_cost: { label: '转化成本', kind: 'money' },
  pay_order_cost: { label: '成交成本', kind: 'money' },
  play: { label: '播放量', kind: 'count' },
  play_over_rate: { label: '完播率', kind: 'percent' },
  likes: { label: '点赞', kind: 'count' },
  comments: { label: '评论', kind: 'count' },
};

/** 主指标优先顺序：消耗 → 支付 ROI → 点击率 → 播放量，其余按常用度补足前 4 个。 */
const PREFERRED_METRICS = [
  'cost',
  'roi',
  'click_rate',
  'play',
  'pay',
  'orders',
  'shows',
  'clicks',
  'likes',
  'comments',
  'converts',
  'convert_rate',
  'convert_cost',
  'pay_order_cost',
  'play_over_rate',
];

const SOURCE_LABELS: Record<string, string> = {
  yyt: '柚柚兔素材接口',
  excel: '柚柚兔报表 Excel',
  page: '页面快照',
};

const MATCH_LABELS: Record<string, string> = {
  matched: '已匹配',
  manual: '手动关联',
  unmatched: '未匹配',
};

function toNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) {
    return Number(value);
  }
  return null;
}

function formatMetric(metric: string, raw: unknown): string {
  if (raw === null || raw === undefined || raw === '') return '—';
  const n = toNumber(raw);
  if (n === null) return String(raw);
  const kind = METRIC_META[metric]?.kind ?? 'count';
  if (kind === 'money') return '¥' + n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
  if (kind === 'percent') return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) + '%';
  if (kind === 'ratio') return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

/** 报告页「投放数据」：单条条目的投放匹配结果 + 主指标 / 全部指标折叠 + 管理员手动关联 / 取消关联。 */
export function ReportMetricsPanel({
  itemId,
  itemPeriod,
  canManage,
}: {
  itemId: string;
  itemPeriod?: string;
  canManage: boolean;
}) {
  const metricsQ = useItemMetrics(itemId);
  const linkMetric = useLinkItemMetric();
  const unlinkMetric = useUnlinkItemMetric();
  const [allOpen, setAllOpen] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [videoId, setVideoId] = useState('');
  const [linkError, setLinkError] = useState('');
  const [saving, setSaving] = useState(false);
  const [unlinking, setUnlinking] = useState(false);

  const data = metricsQ.data;
  const snapshots = data?.snapshots ?? [];
  const latest = snapshots[0];
  const rawMetrics = latest?.metrics ?? {};
  const keys = [
    ...PREFERRED_METRICS,
    ...Object.keys(rawMetrics).filter((k) => !PREFERRED_METRICS.includes(k)),
  ];
  const entries = keys
    .filter((k) => Object.prototype.hasOwnProperty.call(rawMetrics, k))
    .map((k) => ({ key: k, label: METRIC_META[k]?.label ?? k, value: formatMetric(k, rawMetrics[k]) }))
    .filter((e) => e.value !== '—');
  const hasData = entries.length > 0;
  const matchStatus =
    data?.matchStatus === 'matched' || data?.matchStatus === 'manual'
      ? data.matchStatus
      : hasData
        ? 'matched'
        : 'unmatched';
  const derivedPeriod =
    latest && (latest.periodStart || latest.periodEnd)
      ? latest.periodStart && latest.periodEnd
        ? latest.periodStart + ' ~ ' + latest.periodEnd
        : latest.periodStart || latest.periodEnd
      : '';
  const periodText = data?.period || derivedPeriod || itemPeriod || '';

  const openLink = () => {
    setVideoId(data?.yytVideoId ?? '');
    setLinkError('');
    setLinkOpen(true);
  };

  const submitLink = async () => {
    const vid = videoId.trim();
    if (!vid) {
      setLinkError('请输入柚柚兔素材编号');
      return;
    }
    setLinkError('');
    setSaving(true);
    try {
      await linkMetric.mutateAsync({ itemId, videoId: vid });
      setLinkOpen(false);
      toast('已关联投放数据', 'success');
    } catch (e) {
      setLinkError(e instanceof Error && e.message ? e.message : '关联失败，请稍后重试');
    } finally {
      setSaving(false);
    }
  };

  const doUnlink = async () => {
    if (unlinking) return;
    setUnlinking(true);
    try {
      await unlinkMetric.mutateAsync(itemId);
      toast('已取消关联', 'success');
    } catch (e) {
      toast(e instanceof Error && e.message ? e.message : '取消关联失败，请稍后重试', 'error');
    } finally {
      setUnlinking(false);
    }
  };

  return (
    <>
      <Panel>
        <PanelHeader
          title="投放数据"
          meta={periodText || undefined}
          actions={
            canManage ? (
              <>
                {matchStatus === 'manual' && (
                  <Button
                    size="sm"
                    variant="ghost"
                    loading={unlinking}
                    onClick={() => void doUnlink()}
                  >
                    取消关联
                  </Button>
                )}
                <Button size="sm" icon={<Link2 size={12} />} onClick={openLink}>
                  {data?.yytVideoId ? '修改关联' : '手动关联'}
                </Button>
              </>
            ) : undefined
          }
        />
        {metricsQ.isLoading ? (
          <Skeleton className="h-20 w-full" />
        ) : metricsQ.isError ? (
          <div className="flex flex-wrap items-center gap-2">
            <Notice tone="error">投放数据加载失败</Notice>
            <Button size="sm" onClick={() => void metricsQ.refetch()}>
              重试
            </Button>
          </div>
        ) : !hasData ? (
          <div className="flex flex-wrap items-center gap-2">
            <Chip>{MATCH_LABELS[matchStatus] ?? '未匹配'}</Chip>
            <p className="text-meta text-ink-mute">这条没有带平台数据</p>
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-meta text-ink-mute">
              <Chip tone={matchStatus === 'matched' ? 'ok' : 'warn'}>
                {MATCH_LABELS[matchStatus] ?? matchStatus}
              </Chip>
              {data?.yytVideoId && (
                <span className="font-mono tabular-nums">编号 {data.yytVideoId}</span>
              )}
              {periodText && <span>统计区间 {periodText}</span>}
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {entries.slice(0, 4).map((m) => (
                <div
                  key={m.key}
                  className="rounded-lg border border-line-soft bg-panel-soft/40 px-2.5 py-2"
                >
                  <p className="text-meta text-ink-mute">{m.label}</p>
                  <p
                    className="mt-0.5 truncate font-mono text-lead font-semibold tabular-nums text-ink"
                    title={m.value}
                  >
                    {m.value}
                  </p>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-mute">
              <button
                type="button"
                aria-expanded={allOpen}
                onClick={() => setAllOpen((v) => !v)}
                className="inline-flex items-center gap-1 text-meta font-medium text-ink-soft hover:text-primary-deep"
              >
                <ChevronDown
                  size={12}
                  className={allOpen ? 'rotate-180 transition-transform' : 'transition-transform'}
                />
                全部指标 · {entries.length} 项
              </button>
              {latest && (
                <span>
                  来源 {SOURCE_LABELS[latest.source] ?? latest.source} · 更新{' '}
                  {formatDateTime(latest.fetchedAt)}
                </span>
              )}
            </div>
            {allOpen && (
              <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 rounded-lg border border-line-soft bg-panel-soft/30 p-2.5 sm:grid-cols-2">
                {entries.map((m) => (
                  <div
                    key={m.key}
                    className="flex items-baseline justify-between gap-2 text-meta"
                  >
                    <dt className="text-ink-mute">{m.label}</dt>
                    <dd className="font-mono tabular-nums text-ink-soft">{m.value}</dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        )}
      </Panel>

      <Modal
        open={linkOpen}
        onClose={() => {
          if (!saving) setLinkOpen(false);
        }}
        title="手动关联投放数据"
        width={440}
      >
        <div className="flex flex-col gap-3 p-4.5">
          <FormField
            label="柚柚兔素材编号"
            htmlFor="metric-link-video-id"
            hint="需与投放数据里的视频编号一致"
          >
            <TextInput
              id="metric-link-video-id"
              value={videoId}
              maxLength={100}
              placeholder="输入投放数据里的视频编号"
              disabled={saving}
              onChange={(e) => setVideoId(e.target.value)}
            />
          </FormField>
          {linkError && <Notice tone="error">{linkError}</Notice>}
          <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
            <Button
              size="sm"
              variant="ghost"
              disabled={saving}
              onClick={() => setLinkOpen(false)}
            >
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={saving}
              onClick={() => void submitLink()}
            >
              保存关联
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
