import { describe, expect, it } from 'vitest';
import type { ContentScriptSegmentOut, ContentScriptVersionOut } from '@/shared/api/schema';
import { diffScriptVersions } from './scriptDiff';

function version(segments: ContentScriptSegmentOut[]): ContentScriptVersionOut {
  return {
    id: 'v',
    scriptId: 's',
    versionNo: 1,
    segments,
    createdAt: '2027-01-01T00:00:00Z',
  };
}

const baseSeg: ContentScriptSegmentOut = {
  key: 'A',
  benchmark: [
    { reportId: 'rep-1', segmentIndex: 0, label: '场景钩子', startSec: 0, endSec: 4, excerpt: '一坐下就皱' },
  ],
  content: '旧开头',
  visual: '起皱特写',
  subtitle: '一坐就皱？',
  assign: { mode: 'live', assigneeId: null },
};

describe('diffScriptVersions', () => {
  it('两个版本一致时没有差异', () => {
    expect(diffScriptVersions(version([baseSeg]), version([baseSeg]))).toEqual([]);
  });

  it('识别段落内容 / 派给谁 / 对标改动', () => {
    const next: ContentScriptSegmentOut = {
      ...baseSeg,
      content: '新开头',
      assign: { mode: 'aigc', assigneeId: null },
      benchmark: [{ ...baseSeg.benchmark![0], label: '痛点共情' }],
    };
    const rows = diffScriptVersions(version([baseSeg]), version([next]));
    expect(rows).toHaveLength(1);
    expect(rows[0].kind).toBe('changed');
    expect(rows[0].changes.map((c) => c.field)).toEqual(['benchmark', 'content', 'assign']);
    expect(rows[0].changes.find((c) => c.field === 'content')).toMatchObject({
      before: '旧开头',
      after: '新开头',
    });
  });

  it('识别新增段与删除段', () => {
    const added = diffScriptVersions(
      version([baseSeg]),
      version([baseSeg, { key: 'D', content: '点开看清单', assign: { mode: 'existing' } }]),
    );
    expect(added[0]).toMatchObject({ index: 1, key: 'D', kind: 'added' });
    expect(added[0].changes[0].after).toContain('点开看清单');

    const removed = diffScriptVersions(version([baseSeg]), version([]));
    expect(removed[0]).toMatchObject({ index: 0, key: 'A', kind: 'removed' });
    expect(removed[0].changes[0].before).toContain('旧开头');
  });
});
