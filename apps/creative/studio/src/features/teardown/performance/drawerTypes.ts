import type {
  TeardownPerformanceGroupOut,
  TeardownPerformanceItemOut,
  TeardownPerformanceOutlookOut,
  TeardownPerformancePivotCellOut,
  TeardownPerformanceReuseOut,
} from '@/shared/api/schema';
import type { ReviewContext } from './ReviewEditorModal';

//: 只有支付口径：净成交金额没有数据来源（快照里恒为 null），后端已拒绝该口径。
export type Basis = 'pay';

export interface ReviewTarget {
  reportId: string;
  shotIndex: number;
  version: string;
  initialValues: unknown[];
  baseValues: unknown[];
  context?: ReviewContext;
}

export interface PivotViewParams {
  params: Record<string, unknown>;
  rowDim: number;
  colDim: number;
  rowName: string;
  colName: string;
  basis: Basis;
  basisLabel: string;
  threshold: number;
}

export type DrawerView =
  | {
      type: 'group';
      title: string;
      key: string;
      frame: string[];
      params: Record<string, unknown>;
      basis: Basis;
      basisLabel: string;
      threshold: number;
    }
  | {
      type: 'clip';
      itemId: string;
      n?: number;
      initialItem?: TeardownPerformanceItemOut;
      startSec?: number;
      basis: Basis;
      basisLabel: string;
      threshold: number;
    }
  | ({ type: 'element'; cell: { r: string; c: string } } & PivotViewParams)
  | { type: 'editor'; target: ReviewTarget }
  | ({ type: 'contrast'; a: TeardownPerformancePivotCellOut; b: TeardownPerformancePivotCellOut } & PivotViewParams)
  | {
      type: 'compare';
      groups: TeardownPerformanceGroupOut[];
      params: Record<string, unknown>;
      basis: Basis;
      basisLabel: string;
      threshold: number;
    }
  | {
      type: 'loss';
      outlook: TeardownPerformanceOutlookOut;
      threshold: number;
      basis: Basis;
      basisLabel: string;
      onApply: (value: number) => void;
    }
  | { type: 'method'; context?: string }
  | { type: 'pivotHelp' }
  | { type: 'reuse'; pair: TeardownPerformanceReuseOut; basis: Basis; basisLabel: string };
