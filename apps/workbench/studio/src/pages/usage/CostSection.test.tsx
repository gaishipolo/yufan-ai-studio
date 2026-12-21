import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { UsageCostOut } from '@app/entities/usage/model/types';
import CostSection from './CostSection';

function costOut(overrides: Partial<UsageCostOut> = {}): UsageCostOut {
  return {
    summary: { totalFen: 0, actualFen: 0, convertedFen: 0, coveredTasks: 0, uncoveredTasks: 0 },
    trend: [],
    byUser: [],
    byTemplate: [],
    ...overrides,
  };
}

describe('CostSection', () => {
  it('样本不足时不显示金额', () => {
    render(
      <CostSection
        data={{
          summary: { totalFen: 0, actualFen: 0, convertedFen: 0, coveredTasks: 0, uncoveredTasks: 0 },
          trend: [],
          byUser: [],
          byTemplate: [],
        }}
        isPending={false}
        error={null}
      />,
    );
    expect(screen.getByText(/暂无花费数据/)).toBeInTheDocument();
  });

  it('有数据时显示实付、折算与未覆盖', () => {
    render(
      <CostSection
        data={{
          summary: { totalFen: 1234, actualFen: 1000, convertedFen: 234, coveredTasks: 3, uncoveredTasks: 1 },
          trend: [{ bucket: '2026-12-04', amountFen: 1234, actualFen: 1000, convertedFen: 234 }],
          byUser: [{ key: 'u1', label: '张三', amountFen: 1234, actualFen: 1000, convertedFen: 234, tasks: 3 }],
          byTemplate: [],
        }}
        isPending={false}
        error={null}
      />,
    );
    expect(screen.getByText('¥12.34')).toBeInTheDocument();
    expect(screen.getByText(/未覆盖 1/)).toBeInTheDocument();
  });

  it('按用户与按模板两张表都列金额与任务数', () => {
    render(
      <CostSection
        data={costOut({
          summary: { totalFen: 500, actualFen: 500, convertedFen: 0, coveredTasks: 2, uncoveredTasks: 0 },
          trend: [{ bucket: '2026-12-04', amountFen: 500, actualFen: 500, convertedFen: 0 }],
          byUser: [{ key: 'u1', label: '张三', amountFen: 500, actualFen: 500, convertedFen: 0, tasks: 2 }],
          byTemplate: [
            { key: 'tpl-a', label: '模板 A', amountFen: 0, actualFen: 0, convertedFen: 0, tasks: 1 },
          ],
        })}
        isPending={false}
        error={null}
      />,
    );

    expect(screen.getByText('按用户')).toBeInTheDocument();
    expect(screen.getByText('按模板')).toBeInTheDocument();
    expect(screen.getByText('张三')).toBeInTheDocument();
    expect(screen.getByText('模板 A')).toBeInTheDocument();
    /* 0 是有效金额：有数据却记成 0 的任务要显示 ¥0.00，不能退化成「—」。 */
    expect(screen.getAllByText('¥0.00').length).toBeGreaterThan(0);
  });

  it('加载中先占住与结果等高的位置', () => {
    const { container } = render(<CostSection data={undefined} isPending error={null} />);
    const skeleton = container.querySelector('[data-testid="cost-skeleton"]');
    expect(skeleton).not.toBeNull();
    /* 每块占位都有自己的固定高度：靠内容撑高的骨架在数据回来时会让页面跳一下。 */
    const blocks = skeleton!.querySelectorAll('[data-skeleton-block]');
    expect(blocks.length).toBeGreaterThan(0);
    blocks.forEach((block) => expect(block.className).toMatch(/h-\[\d+px\]/));
  });

  it('接口失败时给错误态而不是空白', () => {
    render(<CostSection data={undefined} isPending={false} error={new Error('boom')} />);
    expect(screen.getByText('花费加载失败')).toBeInTheDocument();
  });

  it('区间补零、但一分钱没花时说明「没有花费」，不画一排空柱', () => {
    render(
      <CostSection
        data={costOut({
          /* 后端把区间内的每一天都补成一个 0 桶：趋势非空，但峰值是 0。 */
          trend: [
            { bucket: '2026-12-01', amountFen: 0, actualFen: 0, convertedFen: 0 },
            { bucket: '2026-12-02', amountFen: 0, actualFen: 0, convertedFen: 0 },
          ],
        })}
        isPending={false}
        error={null}
      />,
    );

    expect(screen.getByText('该区间没有花费')).toBeInTheDocument();
    /* 汇总卡留着：0 是有效金额，不能因为没花钱就把「实付 ¥0.00」也藏起来。 */
    expect(screen.getByText('实付')).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: /花费趋势图/ })).toBeNull();
  });
});
