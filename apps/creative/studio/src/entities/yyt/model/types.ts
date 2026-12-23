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

export interface YytOrgOption {
  id: string;
  name: string;
}

export interface YytOrgOptions {
  teams: YytOrgOption[];
  groups: YytOrgOption[];
  users: YytOrgOption[];
}

export interface YytTagOption {
  id: string;
  name: string;
}

export interface YytTagGroup {
  id: string;
  name: string;
  tags: YytTagOption[];
}

export interface YytMaterialRow {
  videoId: string;
  fileName: string;
  coverPath: string;
  videoPath: string;
  linkUrl: string | null;
  category: string;
  tags: string[];
  teamName: string;
  groupName: string;
  authorName: string;
  materialIds: string[];
  statCost: number;
  payOrderAmount: number;
  payOrderCount: number;
  roi: number | null;
  showCount: number;
  clickCount: number;
  clickRate: number | null;
  convertCount: number;
  convertRate: number | null;
  convertCost: number | null;
  payOrderCost: number | null;
  totalPlay: number;
  playOverRate: number | null;
  likeCount: number;
  commentCount: number;
  launchStatus: number | null;
  launchStatusText: string;
  auditReason: string;
  createTime: string;
}

export interface YytMaterialsPage {
  startDate: string;
  endDate: string;
  authorType: number;
  authorId: string;
  sort: string;
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
  rows: YytMaterialRow[];
  hasData: boolean;
}
