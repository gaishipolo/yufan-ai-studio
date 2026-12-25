import { describe, expect, it } from 'vitest';
import { groupShotsBySegmentLabel, mergeAdjacentSegments } from './format';
import type { ReportShot, StructureSegment } from './types';

function shot(index: number, startSec: number, endSec: number, segmentIndex: number): ReportShot {
  return { index, startSec, endSec, segmentIndex } as ReportShot;
}

function seg(
  index: number,
  startSec: number,
  endSec: number,
  label: string,
  stage: StructureSegment['stage'],
): StructureSegment {
  return { index, startSec, endSec, tagId: null, label, stage };
}

describe('整条结构时间条：显示层分组', () => {
  it('连续同标签同阶段的镜头并成一组，组内仍保留每个镜头块与各自时长', () => {
    const segments = [seg(0, 0, 10, '卖点强化', 'middle'), seg(1, 10, 18, '价格福利', 'ending')];
    const shots = [shot(1, 0, 5, 0), shot(2, 5, 10, 0), shot(3, 10, 18, 1)];
    const groups = groupShotsBySegmentLabel(shots, segments);
    expect(groups).toHaveLength(2);
    expect(groups[0].label).toBe('卖点强化');
    expect(groups[0].blocks.map((b) => b.shot.index)).toEqual([1, 2]);
    expect(groups[0].blocks.map((b) => b.span)).toEqual([5, 5]);
    expect(groups[0].span).toBe(10);
    expect(groups[1].blocks.map((b) => b.shot.index)).toEqual([3]);
  });

  it('极短镜头保留 0.4s 宽度下限；找不到段落时归为未命名', () => {
    const shots = [shot(1, 0, 0.1, 9), shot(2, 0.1,2, 9)];
    const groups = groupShotsBySegmentLabel(shots, []);
    expect(groups).toHaveLength(1);
    expect(groups[0].label).toBe('未命名');
    expect(groups[0].stage).toBeNull();
    expect(groups[0].blocks[0].span).toBe(0.4);
    expect(groups[0].blocks[1].span).toBeCloseTo(1.9);
  });

  it('同段落同阶段但功能标签不同的相邻镜头不并组（段落 + 功能标签 合块）', () => {
    const segments = [seg(0, 0, 10, '卖点强化', 'middle')];
    const shots = [
      { ...shot(1, 0, 4, 0), functionTags: [{ tagId: 't-1', name: '产品展示' }] },
      { ...shot(2, 4, 7, 0), functionTags: [{ tagId: 't-2', name: '效果对比' }] },
      { ...shot(3, 7, 10, 0), functionTags: [{ tagId: 't-2', name: '效果对比' }] },
    ];
    const groups = groupShotsBySegmentLabel(shots, segments);
    expect(groups).toHaveLength(2);
    expect(groups[0].tag).toBe('产品展示');
    expect(groups[0].blocks.map((b) => b.shot.index)).toEqual([1]);
    expect(groups[1].tag).toBe('效果对比');
    expect(groups[1].blocks.map((b) => b.shot.index)).toEqual([2, 3]);
    expect(groups[1].span).toBe(6);
  });

  it('同名但阶段不同的相邻镜头不并组', () => {
    const segments = [seg(0, 0, 5, '卖点强化', 'opening'), seg(1, 5, 10, '卖点强化', 'middle')];
    const shots = [shot(1, 0, 5, 0), shot(2, 5, 10, 1)];
    expect(groupShotsBySegmentLabel(shots, segments)).toHaveLength(2);
  });

  it('公式行相邻同名同阶段段落合并，非相邻不合并', () => {
    const segments = [
      seg(0, 33.1, 54.7, '卖点强化', 'middle'),
      seg(1, 54.7, 72, '卖点强化', 'middle'),
      seg(2, 72, 80, '价格福利', 'ending'),
      seg(3, 80, 85, '卖点强化', 'middle'),
    ];
    const out = mergeAdjacentSegments(segments);
    expect(out).toHaveLength(3);
    expect(out[0]).toMatchObject({ label: '卖点强化', startSec: 33.1, endSec: 72 });
    expect(out[1]).toMatchObject({ label: '价格福利', startSec: 72, endSec: 80 });
    expect(out[2]).toMatchObject({ label: '卖点强化', startSec: 80, endSec: 85 });
  });

  it('同名不同阶段的相邻段落在公式行不合并', () => {
    const out = mergeAdjacentSegments([
      seg(0, 0, 5, '卖点强化', 'opening'),
      seg(1, 5, 10, '卖点强化', 'middle'),
    ]);
    expect(out).toHaveLength(2);
  });
});
