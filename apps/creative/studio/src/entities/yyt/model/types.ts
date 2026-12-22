export interface YytPlatform {
  id: string;
  label: string;
  accountCount: number;
  reportSupported: boolean;
  ok: boolean;
}

export interface YytAccount {
  id: string;
  name: string;
}

export interface YytAccountPage {
  items: YytAccount[];
  total: number;
  page: number;
  pageSize: number;
}

export interface YytMetric {
  key: string;
  label: string;
  unit: string;
  now: number | null;
  lastWeek: number | null;
  rate: number | null;
}

export interface YytTrendPoint {
  date: string;
  statCost: number;
  payOrderAmount: number;
  payOrderCount: number;
  roi: number | null;
}

export interface YytInvestmentOverview {
  platform: string;
  platformLabel: string;
  advertiserId: string | null;
  advertiserName: string | null;
  startDate: string;
  endDate: string;
  metrics: YytMetric[];
  trend: YytTrendPoint[];
  latestTime: string | null;
  hasData: boolean;
}

export interface YytTaskRow {
  id: string;
  name: string;
  taskNum: number;
  orderNum: number;
  outNum: number;
  pendingNum: number;
  finishNum: number;
}

export interface YytTaskTotals {
  taskNum: number;
  orderNum: number;
  outNum: number;
  pendingNum: number;
  finishNum: number;
  dimensionCount: number;
}

export interface YytTaskTrendPoint {
  date: string;
  taskNum: number;
  orderNum: number;
  outNum: number;
  pendingNum: number;
  finishNum: number;
}

export interface YytTaskReport {
  reqType: number;
  type: number;
  dateType: number;
  startDate: string;
  endDate: string;
  totals: YytTaskTotals;
  rows: YytTaskRow[];
  trend: YytTaskTrendPoint[];
  hasData: boolean;
}

export interface YytTaskState {
  stateTitle: string;
  videoNum: number;
  percentage: number | null;
  backgroundColor: string | null;
  fontColor: string | null;
}

export interface YytTaskStates {
  items: YytTaskState[];
}
