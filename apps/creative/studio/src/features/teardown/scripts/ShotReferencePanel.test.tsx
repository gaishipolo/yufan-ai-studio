import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  CreativeItemView,
  ReportShot,
  StructureSegment,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import ShotReferencePanel from './ShotReferencePanel';
import type { ShotReferenceSource } from './shotReference';

const spies = vi.hoisted(() => ({
  report: null as TeardownReportView | null,
  reportLoading: false,
  reportError: false,
  item: null as CreativeItemView | null,
  navigate: vi.fn(),
}));

vi.mock('react-router-dom', () => ({ useNavigate: () => spies.navigate }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useReport: () => ({
    data: spies.report,
    isLoading: spies.reportLoading,
    isError: spies.reportError,
  }),
  useCreativeItem: () => ({ data: spies.item, isLoading: false }),
}));

function reportFixture(
  over: { shots?: Partial<ReportShot>[]; segments?: Partial<StructureSegment>[] } = {},
): TeardownReportView {
  return {
    id: 'r-1',
    itemId: 'i-1',
    status: 'succeeded',
    templateSnapshot: {
      shotFields: [{ key: 'visual', label: '画面' }],
    },
    result: {
      shots: (over.shots ?? []).map((s, i) => ({
        index: i + 1,
        startSec: 0,
        endSec: 5,
        segmentIndex: 0,
        transcriptOriginal: '',
        transcriptZh: '',
        onScreenText: [],
        provenSellingPoints: '',
        functionTags: [],
        fields: {},
        keyframeSeed: '',
        ...s,
      })),
      structureSegments: (over.segments ?? []).map((s, i) => ({
        index: i,
        startSec: 0,
        endSec: 5,
        tagId: null,
        label: '',
        stage: null,
        ...s,
      })),
    },
  } as unknown as TeardownReportView;
}

function itemFixture(over: Partial<CreativeItemView> = {}): CreativeItemView {
  return {
    id: 'i-1',
    title: '来源片',
    videoUrl: 'https://v.test/ref.mp4',
    ...over,
  } as CreativeItemView;
}

function refSource(over: Partial<ShotReferenceSource> = {}): ShotReferenceSource {
  return {
    reportId: 'r-1',
    itemId: 'i-1',
    kind: 'shot',
    shotId: '',
    shotIndex: 0,
    segmentIndex: 0,
    label: '',
    excerpt: '',
    ...over,
  };
}

beforeEach(() => {
  spies.report = null;
  spies.reportLoading = false;
  spies.reportError = false;
  spies.item = null;
  spies.navigate.mockReset();
});

describe('分镜左侧参考面板', () => {
  it('没有参考时显示「暂无参考」占位，拖拽悬停时提示松开', () => {
    const { rerender } = render(<ShotReferencePanel shotIndex={1} reference={null} />);
    expect(screen.getByText('暂无参考')).toBeInTheDocument();
    expect(screen.getByText('从左侧「找参考」拖一条句子到这里')).toBeInTheDocument();
    rerender(<ShotReferencePanel shotIndex={1} reference={null} dragActive />);
    expect(screen.getByText('松开鼠标，设为这一镜的参考')).toBeInTheDocument();
  });

  it('单个镜头参考：展示来源标题、高亮插入句的口播原文、画面与播放器，可跳原报告', () => {
    spies.report = reportFixture({
      segments: [{ index: 0, startSec: 0, endSec: 9, label: '痛点共情' }],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 4,
          segmentIndex: 0,
          transcriptZh: '第一镜',
        },
        {
          index: 2,
          shotId: 'sh-2',
          startSec: 4,
          endSec: 9,
          segmentIndex: 0,
          transcriptZh: '前一句 重点句 后一句',
          fields: { visual: '转身展示产品' },
          keyframeUrl: 'https://img.test/k2.jpg',
        },
      ],
    });
    spies.item = itemFixture();
    render(
      <ShotReferencePanel
        shotIndex={2}
        reference={refSource({ kind: 'shot', shotId: 'sh-2', shotIndex: 2, excerpt: '重点句' })}
      />,
    );
    const panel = within(screen.getByLabelText('第 2 镜参考'));
    expect(panel.getByText('参考来源')).toBeInTheDocument();
    expect(panel.getByText('来源片')).toBeInTheDocument();
    expect(panel.getByText('4–9 秒')).toBeInTheDocument();
    expect(panel.getByText('重点句', { selector: 'mark' })).toBeInTheDocument();
    expect(panel.getByText('转身展示产品')).toBeInTheDocument();
    const video = panel.getByLabelText('参考镜头播放器') as HTMLVideoElement;
    expect(video.getAttribute('src')).toBe('https://v.test/ref.mp4');
    expect(video.getAttribute('poster')).toBe('https://img.test/k2.jpg');
    fireEvent.click(panel.getByRole('button', { name: '原报告' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-1?report=r-1');
  });

  it('段落参考：列出段内每个镜头的口播与画面，播放器按段落起止区间', () => {
    spies.report = reportFixture({
      segments: [
        { index: 0, startSec: 0, endSec: 4, label: '痛点共情' },
        { index: 1, startSec: 4, endSec: 10, label: '卖点强化' },
      ],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 4,
          segmentIndex: 0,
          transcriptZh: '第一段口播',
        },
        {
          index: 2,
          shotId: 'sh-2',
          startSec: 4,
          endSec: 6,
          segmentIndex: 1,
          transcriptZh: '第二段镜一口播',
          fields: { visual: '展示细节' },
          keyframeUrl: 'https://img.test/k2.jpg',
        },
        {
          index: 3,
          shotId: 'sh-3',
          startSec: 6,
          endSec: 10,
          segmentIndex: 1,
          transcriptZh: '第二段镜二口播',
          fields: { visual: '价格字幕' },
        },
      ],
    });
    spies.item = itemFixture();
    render(
      <ShotReferencePanel
        shotIndex={1}
        reference={refSource({ kind: 'segment', segmentIndex: 1, label: '卖点强化' })}
      />,
    );
    const panel = within(screen.getByLabelText('第 1 镜参考'));
    expect(panel.getByText('卖点强化')).toBeInTheDocument();
    expect(panel.getByText('4–10 秒')).toBeInTheDocument();
    expect(panel.getByText('第二段镜一口播')).toBeInTheDocument();
    expect(panel.getByText('展示细节')).toBeInTheDocument();
    expect(panel.getByText('第二段镜二口播')).toBeInTheDocument();
    expect(panel.getByText('价格字幕')).toBeInTheDocument();
    expect(panel.queryByText('第一段口播')).toBeNull();
    const video = panel.getByLabelText('参考镜头播放器') as HTMLVideoElement;
    expect(video.getAttribute('poster')).toBe('https://img.test/k2.jpg');
  });

  it('段落边界落在镜头中间（无 segmentIndex 匹配的镜头）时，按时间重叠取段内镜头的口播与画面', () => {
    spies.report = reportFixture({
      segments: [
        { index: 0, startSec: 0, endSec: 2.9, label: '引出产品' },
        { index: 1, startSec: 2.9, endSec: 8.6, label: '场景钩子' },
        { index: 2, startSec: 8.6, endSec: 15.1, label: '实测演示' },
      ],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 2.87,
          segmentIndex: 0,
          transcriptZh: '',
          fields: { visual: '处方笺背景图' },
        },
        {
          index: 2,
          shotId: 'sh-2',
          startSec: 2.87,
          endSec: 15.07,
          segmentIndex: 2,
          transcriptZh: '你没穿内衣吗 你才没穿内衣呢',
          fields: { visual: '阳台上的女子' },
          keyframeUrl: 'https://img.test/k2.jpg',
        },
      ],
    });
    spies.item = itemFixture();
    render(
      <ShotReferencePanel
        shotIndex={2}
        reference={refSource({ kind: 'segment', segmentIndex: 1, label: '场景钩子' })}
      />,
    );
    const panel = within(screen.getByLabelText('第 2 镜参考'));
    expect(panel.getByText('场景钩子')).toBeInTheDocument();
    expect(panel.getByText('2.9–8.6 秒')).toBeInTheDocument();
    expect(panel.getByText('你没穿内衣吗 你才没穿内衣呢')).toBeInTheDocument();
    expect(panel.getByText('阳台上的女子')).toBeInTheDocument();
    expect(panel.queryByText('处方笺背景图')).toBeNull();
    const video = panel.getByLabelText('参考镜头播放器') as HTMLVideoElement;
    expect(video.getAttribute('src')).toBe('https://v.test/ref.mp4');
    expect(video.getAttribute('poster')).toBe('https://img.test/k2.jpg');
  });

  it('报告里找不到对应镜头（或重拆后 shotId 变了）时提示参考已失效，不按序号误配', () => {
    spies.report = reportFixture({
      shots: [
        { index: 1, shotId: 'sh-1', transcriptZh: '别的镜头' },
        { index: 9, shotId: 'sh-other', transcriptZh: '重拆后的第九镜' },
      ],
    });
    spies.item = itemFixture();
    render(
      <ShotReferencePanel
        shotIndex={1}
        reference={refSource({ shotId: 'missing', shotIndex: 9 })}
      />,
    );
    expect(screen.getByText('参考已失效：原报告里找不到这个镜头')).toBeInTheDocument();
  });

  it('原报告未完成拆解 / 加载失败时给出明确提示', () => {
    spies.report = reportFixture();
    spies.report.status = 'running';
    const { rerender } = render(<ShotReferencePanel shotIndex={1} reference={refSource()} />);
    expect(screen.getByText('原报告还没完成拆解，暂时看不了参考')).toBeInTheDocument();
    spies.report = null;
    spies.reportError = true;
    rerender(<ShotReferencePanel shotIndex={1} reference={refSource()} />);
    expect(screen.getByText('参考加载失败，原报告可能已删除')).toBeInTheDocument();
  });

  it('口播与插入句只差空格 / 标点时仍高亮原文里的对应片段', () => {
    spies.report = reportFixture({
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          transcriptZh: '前一句 重点，句！ 后一句',
          fields: { visual: '近景' },
        },
      ],
    });
    spies.item = itemFixture();
    render(
      <ShotReferencePanel
        shotIndex={1}
        reference={refSource({ shotId: 'sh-1', shotIndex: 1, excerpt: '重点句' })}
      />,
    );
    const panel = within(screen.getByLabelText('第 1 镜参考'));
    expect(panel.getByText('重点，句', { selector: 'mark' })).toBeInTheDocument();
    expect(screen.getByLabelText('第 1 镜参考').textContent).toContain('前一句 重点，句！ 后一句');
  });

  it('原文里完全找不到插入句时，原文照常显示并把参考句单独标出来', () => {
    spies.report = reportFixture({
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          transcriptZh: '报告修订后的新口播',
          fields: { visual: '近景' },
        },
      ],
    });
    spies.item = itemFixture();
    render(
      <ShotReferencePanel
        shotIndex={1}
        reference={refSource({ shotId: 'sh-1', shotIndex: 1, excerpt: '旧索引里的参考句' })}
      />,
    );
    const panel = within(screen.getByLabelText('第 1 镜参考'));
    expect(panel.getByText('旧索引里的参考句', { selector: 'mark' })).toBeInTheDocument();
    expect(screen.getByLabelText('第 1 镜参考').textContent).toContain('报告修订后的新口播');
  });

  it('来源成片没有播放地址时退回关键帧并提示原视频不可播放', () => {
    spies.report = reportFixture({
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          transcriptZh: '口播',
          keyframeUrl: 'https://img.test/k1.jpg',
        },
      ],
    });
    spies.item = itemFixture({ videoUrl: '' });
    render(
      <ShotReferencePanel shotIndex={1} reference={refSource({ shotId: 'sh-1', shotIndex: 1 })} />,
    );
    expect(screen.getByAltText('参考镜头关键帧').getAttribute('src')).toBe(
      'https://img.test/k1.jpg',
    );
    expect(screen.getByText('原视频暂不可播放')).toBeInTheDocument();
  });
});
