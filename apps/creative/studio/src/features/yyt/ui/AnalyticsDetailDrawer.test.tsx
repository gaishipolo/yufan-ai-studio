import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { YytAnalyticsDetailRow } from '@app/entities/yyt/model/types';
import { AnalyticsDetailDrawer } from './AnalyticsDetailDrawer';

const apiSpies = vi.hoisted(() => ({
  analyticsVideo: vi.fn(),
  analyticsCover: vi.fn(),
  analyticsVideoTrend: vi.fn(),
}));

vi.mock('@app/entities/yyt/api/yyt.api', () => ({
  yytApi: {
    analyticsVideo: apiSpies.analyticsVideo,
    analyticsCover: apiSpies.analyticsCover,
    analyticsVideoTrend: apiSpies.analyticsVideoTrend,
  },
}));

const TREND = {
  videoId: '1001',
  startDate: '2026-12-19',
  endDate: '2026-12-20',
  points: [
    {
      statDate: '2026-12-19',
      metrics: { stat_cost: 100, pay_order_amount: 500, pay_order_count: 5, roi: 5 },
    },
    {
      statDate: '2026-12-20',
      metrics: { stat_cost: 200, pay_order_amount: 400, pay_order_count: 4, roi: 2 },
    },
  ],
};

const ITEM: YytAnalyticsDetailRow = {
  statDate: '2026-12-20',
  videoId: '1001',
  videoName: 'A视频',
  coverPath: 'public/2026/12/12/a.jpg',
  videoPath: 'public/2026/12/12/a.mp4',
  linkUrl: 'https://yufan.douyoyo.com/videoDetails?key=1001',
  teamName: '内容团队',
  groupName: 'F 女子组',
  authorName: '温诗咛',
  cate1: '成片',
  cate2: '官方号',
  cate3: '新品',
  tags: [{ id: '2142', name: '新品', groupId: '1496', groupName: '展款' }],
  launchStatusText: '投放中',
  materialIds: ['7718442352977559590'],
  metrics: {
    stat_cost: 200,
    pay_order_count: 4,
    pay_order_amount: 400,
    roi: 2,
    ctr: 5,
    play_duration_3s_rate: 57,
    total_refund_order_gmv_for_roi2_1h_all: 1210,
    total_refund_order_gmv_for_roi2_1h_rate: 17.62,
    add_delivery_show_cnt_for_roi2_assist: 14017,
  },
};

describe('AnalyticsDetailDrawer', () => {
  beforeEach(() => {
    apiSpies.analyticsVideo.mockReset();
    apiSpies.analyticsCover.mockReset();
    apiSpies.analyticsVideoTrend.mockReset();
    apiSpies.analyticsVideoTrend.mockResolvedValue(TREND);
    let seq = 0;
    Object.assign(URL, {
      createObjectURL: vi.fn(() => 'blob:url-' + String(++seq)),
      revokeObjectURL: vi.fn(),
    });
    Object.defineProperty(window.HTMLMediaElement.prototype, 'play', {
      configurable: true,
      value: vi.fn().mockResolvedValue(undefined),
    });
  });

  it('opens as a side drawer without fetching video until asked, then shows cover and plays', async () => {
    const onClose = vi.fn();
    apiSpies.analyticsVideo.mockResolvedValue(new Blob(['video'], { type: 'video/mp4' }));
    apiSpies.analyticsCover.mockResolvedValue(new Blob(['jpeg'], { type: 'image/jpeg' }));
    render(
      <AnalyticsDetailDrawer
        item={ITEM}
        startDate="2026-12-19"
        endDate="2026-12-20"
        onClose={onClose}
      />,
    );

    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.getByText('A视频')).toBeTruthy();
    expect(screen.getByText('内容团队 / F 女子组 / 温诗咛')).toBeTruthy();
    expect(screen.getByText('1h 退款金额')).toBeTruthy();
    expect(screen.getByText('17.62%')).toBeTruthy();
    expect(screen.getByText('14,017')).toBeTruthy();
    // 默认不拉取视频和封面
    expect(apiSpies.analyticsVideo).not.toHaveBeenCalled();
    expect(apiSpies.analyticsCover).not.toHaveBeenCalled();
    expect(screen.queryByLabelText('成片视频')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '拉取视频' }));
    await waitFor(() => {
      expect(apiSpies.analyticsVideo).toHaveBeenCalledWith('1001');
      expect(apiSpies.analyticsCover).toHaveBeenCalledWith('1001');
    });
    const cover = await screen.findByRole('img', { name: 'A视频 封面' });
    expect(cover.getAttribute('src')).toBe('blob:url-2');
    // 已拉取只显示封面 + 播放按钮，还没开始播放
    expect(screen.queryByLabelText('成片视频')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '播放视频' }));
    const video = await screen.findByLabelText('成片视频');
    expect(video.getAttribute('src')).toBe('blob:url-1');
    expect(video.getAttribute('poster')).toBe('blob:url-2');
    await waitFor(() =>
      expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled(),
    );
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('shows cover immediately for cached videos and plays from cache without the pull button', async () => {
    const onClose = vi.fn();
    apiSpies.analyticsCover.mockResolvedValue(new Blob(['jpeg'], { type: 'image/jpeg' }));
    apiSpies.analyticsVideo.mockResolvedValue(new Blob(['video'], { type: 'video/mp4' }));
    render(
      <AnalyticsDetailDrawer
        item={{ ...ITEM, videoCached: true, coverCached: true }}
        startDate="2026-12-19"
        endDate="2026-12-20"
        onClose={onClose}
      />,
    );

    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '拉取视频' })).toBeNull();
    const cover = await screen.findByRole('img', { name: 'A视频 封面' });
    expect(cover.getAttribute('src')).toBe('blob:url-1');
    expect(apiSpies.analyticsCover).toHaveBeenCalledWith('1001');
    // 只取封面，视频字节等点播放再取
    expect(apiSpies.analyticsVideo).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '播放视频' }));
    await waitFor(() => expect(apiSpies.analyticsVideo).toHaveBeenCalledWith('1001'));
    const video = await screen.findByLabelText('成片视频');
    expect(video.getAttribute('src')).toBe('blob:url-2');
    await waitFor(() => expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled());
  });

  it('links to the matched teardown report or item', () => {
    const { unmount } = render(
      <AnalyticsDetailDrawer
        item={{ ...ITEM, teardownItemId: 'it-1', teardownReportId: 'r-1', teardownReportStatus: 'succeeded' }}
        startDate="2026-12-19"
        endDate="2026-12-20"
        onClose={vi.fn()}
      />,
    );
    const reportLink = screen.getByRole('link', { name: /查看拆解报告/ });
    expect(reportLink.getAttribute('href')).toBe('/teardown/items/it-1?report=r-1');
    unmount();

    render(
      <AnalyticsDetailDrawer
        item={{ ...ITEM, teardownItemId: 'it-2', teardownReportId: 'r-2', teardownReportStatus: 'running' }}
        startDate="2026-12-19"
        endDate="2026-12-20"
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByRole('link', { name: /查看拆解报告/ }).getAttribute('href')).toBe(
      '/teardown/items/it-2?report=r-2',
    );
    expect(screen.getByText('拆解中')).toBeTruthy();
  });

  it('shows one trend chart with metric dropdown, date range and hover value', async () => {
    render(
      <AnalyticsDetailDrawer
        item={ITEM}
        startDate="2026-12-19"
        endDate="2026-12-20"
        onClose={vi.fn()}
      />,
    );
    await waitFor(() =>
      expect(apiSpies.analyticsVideoTrend).toHaveBeenCalledWith('1001', {
        startDate: '2026-12-19',
        endDate: '2026-12-20',
      }),
    );
    const metricSelect = screen.getByLabelText('趋势指标');
    expect(metricSelect).toHaveValue('stat_cost');
    expect(screen.getByLabelText('趋势开始日期')).toHaveValue('2026-12-19');
    expect(screen.getByLabelText('趋势结束日期')).toHaveValue('2026-12-20');
    expect(screen.queryByRole('group', { name: '趋势指标' })).toBeNull();

    const chart = await screen.findByRole('img', { name: '趋势图：消耗' });
    expect(chart.tagName.toLowerCase()).toBe('svg');
    expect(screen.getAllByRole('img', { name: /趋势图：/ })).toHaveLength(1);

    // 下拉切换指标，仍是同一个图表
    fireEvent.change(metricSelect, { target: { value: 'pay_order_amount' } });
    expect(screen.getByRole('img', { name: '趋势图：成交金额' })).toBeTruthy();
    expect(screen.getAllByRole('img', { name: /趋势图：/ })).toHaveLength(1);

    // 鼠标移动到点上显示具体日期与数值
    const point = document.body.querySelector('[data-trend-point="2026-12-19"]');
    expect(point).toBeTruthy();
    fireEvent.mouseEnter(point as Element);
    expect(screen.getByText('2026-12-19')).toBeTruthy();
    expect(screen.getByText('成交金额：500')).toBeTruthy();
    fireEvent.mouseLeave(point as Element);
    expect(screen.queryByText('成交金额：500')).toBeNull();

    // 改趋势日期范围后重新拉取
    fireEvent.change(screen.getByLabelText('趋势开始日期'), {
      target: { value: '2026-12-18' },
    });
    await waitFor(() =>
      expect(apiSpies.analyticsVideoTrend).toHaveBeenLastCalledWith('1001', {
        startDate: '2026-12-18',
        endDate: '2026-12-20',
      }),
    );
  });

  it('closes on Escape and shows a retry state when video fetch fails', async () => {
    const onClose = vi.fn();
    apiSpies.analyticsVideo.mockRejectedValue(new Error('boom'));
    apiSpies.analyticsCover.mockResolvedValue(new Blob(['jpeg']));
    render(
      <AnalyticsDetailDrawer
        item={ITEM}
        startDate="2026-12-19"
        endDate="2026-12-20"
        onClose={onClose}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '拉取视频' }));
    expect(await screen.findByText('视频拉取失败')).toBeTruthy();
    expect(screen.getByRole('button', { name: '重试' })).toBeTruthy();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });
});
