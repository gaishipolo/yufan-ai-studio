import { useMemo, useState } from 'react';
import { TrendChart } from '@app/entities/usage/ui/TrendChart';
import { BreakdownBars } from '@app/entities/usage/ui/BreakdownBars';
import { TemplateUserMatrix } from '@app/entities/usage/ui/TemplateUserMatrix';
import { hasMoreTemplateUsers } from '@app/entities/usage/model/matrix';
import type {
  UsageDimension,
  UsageGranularity,
  UsageOverviewOut,
} from '@app/entities/usage/model/types';
import { Button, EmptyState, Modal, Panel, PanelHeader, Segmented } from '@/shared/ui';
import { SummarySection } from './SummarySection';

const DIMENSION_OPTIONS: { value: UsageDimension; label: string }[] = [
  { value: 'model', label: '按模型' },
  { value: 'kind', label: '按方式' },
  { value: 'owner', label: '按使用人' },
  { value: 'template', label: '按模板' },
  { value: 'status', label: '按状态' },
];

/** 卡片里每个维度只露前 8 项；完整列表进「查看更多」弹窗。 */
const BREAKDOWN_LIMIT = 8;

export interface OverviewSectionProps {
  data: UsageOverviewOut;
  granularity: UsageGranularity;
}

/**
 * 概览：结论 + 趋势 + 构成。
 *
 * 三块的顺序是按「先结论、再过程、再拆解」排的：先回答「生成了多少」，再回答
 * 「什么时候生成的」，最后回答「是谁、用什么生成的」。
 *
 * 趋势单独占一整行：它是这一页最该被看的东西，压到半宽就只剩一根根细柱。
 */
export function OverviewSection({ data, granularity }: OverviewSectionProps) {
  const [dimension, setDimension] = useState<UsageDimension>('model');
  const [breakdownOpen, setBreakdownOpen] = useState(false);
  const [matrixOpen, setMatrixOpen] = useState(false);

  const fullBreakdown = useMemo(
    () => data.breakdown.filter((row) => row.dimension === dimension),
    [data.breakdown, dimension],
  );
  const breakdown = useMemo(() => fullBreakdown.slice(0, BREAKDOWN_LIMIT), [fullBreakdown]);
  const dimensionLabel =
    DIMENSION_OPTIONS.find((option) => option.value === dimension)?.label ?? '';
  const breakdownHasMore = fullBreakdown.length > BREAKDOWN_LIMIT;
  const matrixHasMore = useMemo(
    () => hasMoreTemplateUsers(data.templateUsers),
    [data.templateUsers],
  );

  return (
    <div className="space-y-3">
      <SummarySection data={data} />

      <Panel>
        <PanelHeader
          title="生成趋势"
          meta={`${data.trend.length} 个${granularity === 'week' ? '周' : '日'}桶`}
        />
        {data.trend.length > 0 ? (
          <TrendChart points={data.trend} granularity={granularity} />
        ) : (
          <EmptyState title="没有趋势数据" description="换一个区间试试" />
        )}
      </Panel>

      <Panel>
        <PanelHeader
          title="用量构成"
          meta={`${fullBreakdown.length} 项`}
          stackActions
          actions={
            <>
              <Segmented
                className="max-sm:w-full"
                options={DIMENSION_OPTIONS}
                value={dimension}
                onChange={setDimension}
                aria-label="构成维度"
              />
              {breakdownHasMore && (
                <Button variant="ghost" size="sm" onClick={() => setBreakdownOpen(true)}>
                  查看更多
                </Button>
              )}
            </>
          }
        />
        <BreakdownBars items={breakdown} />
      </Panel>

      <Panel>
        <PanelHeader
          title="模板 × 使用人"
          meta={`${data.templateUsers.length} 组`}
          actions={
            matrixHasMore && (
              <Button variant="ghost" size="sm" onClick={() => setMatrixOpen(true)}>
                查看更多
              </Button>
            )
          }
        />
        <TemplateUserMatrix items={data.templateUsers} />
      </Panel>

      <Modal
        open={breakdownOpen}
        onClose={() => setBreakdownOpen(false)}
        title={`用量构成 · ${dimensionLabel}`}
        width={720}
      >
        <div className="px-4.5 py-4">
          <BreakdownBars items={fullBreakdown} />
        </div>
      </Modal>

      <Modal
        open={matrixOpen}
        onClose={() => setMatrixOpen(false)}
        title="模板 × 使用人 · 全部"
        width={1040}
      >
        <div className="px-4.5 py-4">
          <TemplateUserMatrix items={data.templateUsers} full />
        </div>
      </Modal>
    </div>
  );
}
