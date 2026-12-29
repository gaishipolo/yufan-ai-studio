export type TrendMetricKind = 'money' | 'count' | 'percent' | 'ratio';

export interface TrendMetricOption {
  key: string;
  label: string;
  kind: TrendMetricKind;
}

/** 趋势图可切换的指标：与复盘分析透视指标保持一致，默认展示消耗。 */
export const TREND_METRICS: TrendMetricOption[] = [
  { key: 'stat_cost', label: '消耗', kind: 'money' },
  { key: 'pay_order_amount', label: '成交金额', kind: 'money' },
  { key: 'pay_order_count', label: '成交订单数', kind: 'count' },
  { key: 'roi', label: 'ROI', kind: 'ratio' },
  { key: 'show_cnt', label: '展示', kind: 'count' },
  { key: 'click_cnt', label: '点击', kind: 'count' },
  { key: 'ctr', label: '点击率', kind: 'percent' },
  { key: 'convert_cnt', label: '转化数', kind: 'count' },
  { key: 'cvr', label: '转化率', kind: 'percent' },
  { key: 'convert_cost', label: '转化成本', kind: 'money' },
  { key: 'total_play', label: '播放量', kind: 'count' },
  { key: 'play_over', label: '完播数', kind: 'count' },
  { key: 'play_over_rate', label: '完播率', kind: 'percent' },
  { key: 'dy_like', label: '点赞', kind: 'count' },
  { key: 'dy_comment', label: '评论', kind: 'count' },
  { key: 'video_follow_count_for_roi2', label: '新增关注', kind: 'count' },
];
