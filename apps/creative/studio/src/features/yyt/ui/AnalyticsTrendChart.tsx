import { useEffect, useState } from 'react';
import { formatYytNumber } from '@app/entities/yyt/model/format';
import type { YytAnalyticsTrendPoint } from '@app/entities/yyt/model/types';
import type { TrendMetricKind } from './trendMetrics';

const WIDTH = 560;
const HEIGHT = 196;
const PAD = { left: 52, right: 14, top: 14, bottom: 26 };

function formatValue(value: number | null, kind: TrendMetricKind): string {
  if (value === null || Number.isNaN(value)) return '—';
  if (kind === 'percent') return formatYytNumber(value) + '%';
  return formatYytNumber(value);
}

function formatAxis(value: number, kind: TrendMetricKind): string {
  const abs = Math.abs(value);
  if (kind === 'percent') return formatYytNumber(value, 1) + '%';
  if (abs >= 100_000_000) return formatYytNumber(value / 100_000_000, 1) + '亿';
  if (abs >= 10_000) return formatYytNumber(value / 10_000, 1) + '万';
  return formatYytNumber(value, kind === 'ratio' ? 2 : abs < 10 ? 2 : 0);
}

function niceCeil(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 1;
  const exp = Math.floor(Math.log10(value));
  const base = 10 ** exp;
  const fraction = value / base;
  const nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
  return nice * base;
}

export function AnalyticsTrendChart({
  points,
  metricKey,
  kind,
  label,
}: {
  points: YytAnalyticsTrendPoint[];
  metricKey: string;
  kind: TrendMetricKind;
  label: string;
}) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  useEffect(() => {
    setHoverIndex(null);
  }, [points, metricKey]);

  const series = points.map((point) => {
    const value = point.metrics[metricKey];
    return {
      date: point.statDate,
      value: typeof value === 'number' && Number.isFinite(value) ? value : null,
    };
  });
  const values = series
    .map((point) => point.value)
    .filter((value): value is number => value !== null);
  if (series.length === 0 || values.length === 0) {
    return (
      <div className="flex h-[180px] items-center justify-center rounded-lg border border-line-soft bg-panel-soft text-meta text-ink-mute">
        所选区间暂无趋势数据
      </div>
    );
  }

  const rawMax = Math.max(...values, 0);
  const min = Math.min(...values, 0) < 0 ? -niceCeil(Math.max(...values.map((v) => -v), 0)) : 0;
  const max = Math.max(niceCeil(rawMax), min + 1);
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const n = series.length;
  const xAt = (index: number) =>
    n <= 1 ? PAD.left + plotW / 2 : PAD.left + (plotW * index) / (n - 1);
  const yAt = (value: number) => PAD.top + plotH * (1 - (value - min) / (max - min));

  let path = '';
  let penDown = false;
  series.forEach((point, index) => {
    if (point.value === null) {
      penDown = false;
      return;
    }
    const x = xAt(index).toFixed(1);
    const y = yAt(point.value).toFixed(1);
    path += (penDown ? ' L ' : ' M ') + x + ' ' + y;
    penDown = true;
  });

  const tickValues = [0, 1, 2, 3].map((i) => min + ((max - min) * i) / 3);
  const labelIndices =
    n <= 7
      ? series.map((_, index) => index)
      : [...new Set(Array.from({ length: 7 }, (_, i) => Math.round((i * (n - 1)) / 6)))];
  const hovered = hoverIndex === null ? null : series[hoverIndex] ?? null;

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`趋势图：${label}`}
        className="h-auto w-full text-ink-mute"
      >
        {tickValues.map((tick) => {
          const y = yAt(tick);
          return (
            <g key={tick}>
              <line
                x1={PAD.left}
                x2={WIDTH - PAD.right}
                y1={y}
                y2={y}
                stroke="currentColor"
                strokeOpacity={0.16}
                strokeWidth={1}
              />
              <text
                x={PAD.left - 6}
                y={y}
                textAnchor="end"
                dominantBaseline="middle"
                fill="currentColor"
                className="font-mono text-micro tabular-nums"
              >
                {formatAxis(tick, kind)}
              </text>
            </g>
          );
        })}
        {labelIndices.map((index) => {
          const anchor =
            n <= 1 ? 'middle' : index === 0 ? 'start' : index === n - 1 ? 'end' : 'middle';
          return (
            <text
              key={index}
              x={xAt(index)}
              y={HEIGHT - 8}
              textAnchor={anchor}
              fill="currentColor"
              className="font-mono text-micro tabular-nums"
            >
              {series[index].date.slice(5)}
            </text>
          );
        })}
        <g className="text-primary">
          <path
            d={path}
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {series.map((point, index) =>
            point.value === null ? null : (
              <g
                key={point.date + index}
                data-trend-point={point.date}
                onMouseEnter={() => setHoverIndex(index)}
                onMouseLeave={() => setHoverIndex(null)}
              >
                <circle
                  cx={xAt(index)}
                  cy={yAt(point.value)}
                  r={12}
                  fill="transparent"
                  pointerEvents="all"
                />
                {hoverIndex === index ? (
                  <circle
                    cx={xAt(index)}
                    cy={yAt(point.value)}
                    r={5}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  />
                ) : null}
                <circle
                  cx={xAt(index)}
                  cy={yAt(point.value)}
                  r={n <= 1 ? 4 : 2.8}
                  fill="currentColor"
                />
              </g>
            ),
          )}
        </g>
      </svg>
      {hovered && hovered.value !== null && hoverIndex !== null ? (
        <div
          data-trend-tooltip=""
          className="pointer-events-none absolute z-10 whitespace-nowrap rounded-lg border border-line bg-panel px-2 py-1 text-micro shadow-float"
          style={{
            left:
              Math.min(86, Math.max(14, (xAt(hoverIndex) / WIDTH) * 100)) + '%',
            top: Math.max(22, Math.min(88, (yAt(hovered.value) / HEIGHT) * 100)) + '%',
            transform: 'translate(-50%, calc(-100% - 8px))',
          }}
        >
          <div className="font-mono tabular-nums text-ink-mute">{hovered.date}</div>
          <div className="font-mono tabular-nums text-ink">
            {label}：{formatValue(hovered.value, kind)}
          </div>
        </div>
      ) : null}
    </div>
  );
}
