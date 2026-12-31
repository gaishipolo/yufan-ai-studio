import { describe, expect, it } from 'vitest';
import {
  legacyReferenceSources,
  readReferenceDrag,
  REFERENCE_DRAG_MIME,
  referenceSourceFromSample,
  writeReferenceDrag,
} from './shotReference';

describe('分镜参考来源辅助', () => {
  it('句式样本转参考来源：保留镜头定位并截断超长句子', () => {
    const ref = referenceSourceFromSample({
      reportId: 'r-1',
      itemId: 'i-1',
      itemTitle: '参考片',
      shotId: 'sh-2',
      shotIndex: 2,
      sentenceIndex: 0,
      segmentLabel: '痛点共情',
      text: '长'.repeat(600),
    });
    expect(ref).toMatchObject({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'shot',
      shotId: 'sh-2',
      shotIndex: 2,
      label: '镜 2',
    });
    expect(ref?.excerpt).toHaveLength(500);
  });

  it('没有报告 / 素材出处的句子不生成参考来源', () => {
    expect(referenceSourceFromSample({ reportId: '', itemId: '', text: '无出处' })).toBeNull();
  });

  it('拖拽写入自定义 MIME 与纯文本兜底，读出还原来源；非参考数据返回 null', () => {
    const store = new Map<string, string>();
    const dataTransfer = {
      setData: (type: string, value: string) => store.set(type, value),
      getData: (type: string) => store.get(type) ?? '',
      effectAllowed: '',
    } as unknown as DataTransfer;
    writeReferenceDrag(dataTransfer, {
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'shot',
      shotId: 'sh-1',
      shotIndex: 1,
      segmentIndex: 0,
      label: '镜 1',
      excerpt: '原句',
    });
    expect(store.get(REFERENCE_DRAG_MIME)).toBeTruthy();
    expect(store.get('text/plain')).toBe('原句');
    expect(readReferenceDrag(dataTransfer)).toMatchObject({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'shot',
      shotId: 'sh-1',
      shotIndex: 1,
      excerpt: '原句',
    });
    expect(readReferenceDrag({ getData: () => '不是 JSON' } as unknown as DataTransfer)).toBeNull();
    expect(
      readReferenceDrag({ getData: () => '{"reportId":"","itemId":""}' } as unknown as DataTransfer),
    ).toBeNull();
    expect(readReferenceDrag(null)).toBeNull();
  });

  it('旧骨架回填：行数与段落引用数一致时按顺序对应，不覆盖已有 referenceSource', () => {
    const out = legacyReferenceSources({
      body: {
        shots: [
          { segment: '痛点共情' },
          {
            segment: '卖点强化',
            referenceSource: { reportId: 'r-9', itemId: 'i-9', kind: 'shot', shotIndex: 3 },
          },
        ],
      },
      references: [
        { reportId: 'r-1', itemId: 'i-1', kind: 'segment', segmentIndex: 0, label: '痛点共情' },
        { reportId: 'r-1', itemId: 'i-1', kind: 'segment', segmentIndex: 1, label: '卖点强化' },
      ],
    });
    expect(out[0]).toMatchObject({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'segment',
      segmentIndex: 0,
    });
    expect(out[1]).toMatchObject({ reportId: 'r-9', itemId: 'i-9', kind: 'shot', shotIndex: 3 });
  });

  it('旧骨架回填：加过行时按段落名顺序往后匹配；混有镜头级引用不猜测', () => {
    const out = legacyReferenceSources({
      body: {
        shots: [{ segment: '开场' }, { segment: '痛点共情' }, { segment: '卖点强化' }],
      },
      references: [
        { reportId: 'r-1', itemId: 'i-1', kind: 'segment', segmentIndex: 0, label: '痛点共情' },
        { reportId: 'r-1', itemId: 'i-1', kind: 'segment', segmentIndex: 1, label: '卖点强化' },
      ],
    });
    expect(out[0]).toBeNull();
    expect(out[1]).toMatchObject({ segmentIndex: 0 });
    expect(out[2]).toMatchObject({ segmentIndex: 1 });

    const mixed = legacyReferenceSources({
      body: { shots: [{ segment: '痛点共情' }] },
      references: [
        { reportId: 'r-1', itemId: 'i-1', kind: 'shot', shotId: 'sh-1', segmentIndex: 0, label: '镜 1' },
      ],
    });
    expect(mixed[0]).toBeNull();
  });
});
