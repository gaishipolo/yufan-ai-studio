import type {
  TeardownPerformanceItemOut,
  TeardownPerformanceOutlookItemOut,
} from '@/shared/api/schema';

export interface MovieRowData {
  id: string;
  reportId?: string;
  n: number;
  title?: string;
  vid?: string;
  product?: string;
  owner?: string;
  brand?: string;
  dur?: number;
  shotCount?: number;
  cost?: number | null;
  shows?: number | null;
  clicks?: number | null;
  roi?: number | null;
  status?: string;
  frame?: string[];
  images?: string[];
  duplicate?: boolean;
}

export function movieFromItem(item: TeardownPerformanceItemOut): MovieRowData {
  return {
    id: item.id,
    reportId: item.reportId,
    n: item.n,
    title: item.title,
    vid: item.vid,
    product: item.product,
    owner: item.owner,
    brand: item.brand,
    dur: item.dur,
    shotCount: (item.shots ?? []).length,
    cost: item.cost,
    shows: item.shows,
    clicks: item.clicks,
    roi: item.roi,
    status: item.status,
    frame: item.frame,
    images: item.images,
    duplicate: item.duplicate,
  };
}

export function movieFromOutlook(item: TeardownPerformanceOutlookItemOut): MovieRowData {
  return {
    id: item.itemId,
    reportId: item.reportId,
    n: item.n,
    title: item.title,
    vid: item.vid,
    product: item.product,
    owner: item.owner,
    brand: item.brand,
    dur: item.dur,
    shotCount: item.shotCount,
    cost: item.cost,
    shows: item.shows,
    clicks: item.clicks,
    roi: item.roi,
    status: item.status,
    frame: item.frame,
    images: item.images,
  };
}
