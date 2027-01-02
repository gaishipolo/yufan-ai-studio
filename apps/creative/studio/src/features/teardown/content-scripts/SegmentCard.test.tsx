import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ContentScriptBenchmarkIn } from '@/shared/api/schema';
import { SegmentCard } from './SegmentCard';
import { MAX_BENCHMARKS_PER_SEGMENT, newSegment } from './meta';

function bench(index: number): ContentScriptBenchmarkIn {
  return { reportId: 'r-1', segmentIndex: 0, label: `对标${index}`, startSec: 0, endSec: 1 };
}

describe('SegmentCard 边界', () => {
  it('每段对标满 10 条时禁用「选对标」', () => {
    const segment = {
      ...newSegment('A'),
      benchmark: Array.from({ length: MAX_BENCHMARKS_PER_SEGMENT }, (_, i) => bench(i)),
    };
    render(<SegmentCard segment={segment} index={0} onChange={vi.fn()} onPickBenchmark={vi.fn()} />);
    expect(screen.getByRole('button', { name: '选对标' })).toBeDisabled();

    render(
      <SegmentCard
        segment={{ ...segment, benchmark: segment.benchmark.slice(0, 9) }}
        index={1}
        onChange={vi.fn()}
        onPickBenchmark={vi.fn()}
      />,
    );
    expect(screen.getAllByRole('button', { name: '选对标' })[1]).not.toBeDisabled();
  });

  it('已被其它段占用的段位 key 不在下拉选项中', () => {
    render(
      <SegmentCard
        segment={newSegment('A')}
        index={0}
        unavailableKeys={['C', 'D']}
        onChange={vi.fn()}
      />,
    );
    const select = screen.getByLabelText('第 1 段段位');
    const labels = within(select)
      .getAllByRole('option')
      .map((option) => option.textContent);
    expect(labels).toEqual(['A 开头钩子', 'B 开头补充']);
  });
});
