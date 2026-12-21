import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderSegment, MixcutTagOut } from '@/shared/api/schema';
import { SegmentPoolPreview } from './SegmentPoolPreview';

/**
 * 候选池明细由后端解析：这里喂一份典型结果 —— 范围内两条（一条被取消）、
 * 范围外一条（被手动补充进来）。
 */
const { previewMock, PREVIEW } = vi.hoisted(() => ({
  previewMock: vi.fn(),
  PREVIEW: {
    segmentKey: 's1',
    categoryId: 'cat_front',
    candidateCount: 2,
    eligibleCount: 3,
    scopeCount: 2,
    scopeTruncated: false,
    scopeAssets: [
      {
        libraryAssetId: 'lib_in',
        referenceId: 'ref_in',
        name: '范围内.mp4',
        durationSec: 12,
        folderId: 'f_root',
        folderName: '根目录',
        tagIds: ['tag_a'],
        inScope: true,
        inPool: true,
      },
      {
        libraryAssetId: 'lib_cut',
        referenceId: 'ref_cut',
        name: '已取消.mp4',
        durationSec: 8,
        folderId: 'f_root',
        folderName: '根目录',
        tagIds: [],
        inScope: true,
        inPool: false,
      },
    ],
    outsideCount: 1,
    outsideTruncated: false,
    outsideAssets: [
      {
        libraryAssetId: 'lib_out',
        referenceId: 'ref_out',
        name: '补充进来.mp4',
        durationSec: 5,
        folderId: '',
        folderName: '',
        tagIds: [],
        inScope: false,
        inPool: true,
      },
    ],
  },
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutPoolPreview: previewMock,
}));

const TAGS: MixcutTagOut[] = [
  { id: 'tag_a', categoryId: 'cat_front', name: '口播', sortOrder: 1, assetCount: 1, frameworkCount: 0 },
];

function segment(overrides: Partial<MixcutOrderSegment> = {}): MixcutOrderSegment {
  return {
    key: 's1',
    categoryId: 'cat_front',
    tagIds: [],
    folderIds: [],
    includeAssetIds: [],
    excludeAssetIds: [],
    ...overrides,
  };
}

describe('段候选预览 · 只读名单', () => {
  beforeEach(() => {
    previewMock.mockReset().mockReturnValue({
      data: PREVIEW,
      isLoading: false,
      isPending: false,
      isError: false,
    });
  });

  it('说清这一段会进池几条，并列出素材与时长、目录、标签', () => {
    render(
      <SegmentPoolPreview
        open
        index={2}
        productId="prod_1"
        segment={segment()}
        tags={TAGS}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText(/这一段会进池 2 条：范围内 1 条、补充进来 1 条/)).toBeInTheDocument();
    expect(screen.getByText('范围内.mp4')).toBeInTheDocument();
    expect(screen.getByText('时长 12s')).toBeInTheDocument();
    // 两条素材在同一个目录里，这段文字会出现多次
    expect(screen.getAllByText('目录：根目录').length).toBeGreaterThan(0);
    expect(screen.getByText('口播')).toBeInTheDocument();
  });

  it('被手动取消的素材标出来，但不计入进池条数', () => {
    render(
      <SegmentPoolPreview
        open
        index={1}
        productId="prod_1"
        segment={segment()}
        tags={TAGS}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('已取消.mp4')).toBeInTheDocument();
    expect(screen.getByText('已取消')).toBeInTheDocument();
    expect(screen.getByText(/另有 1 条范围内素材被手动取消/)).toBeInTheDocument();
  });

  it('手动补充进来的素材标出来', () => {
    render(
      <SegmentPoolPreview
        open
        index={1}
        productId="prod_1"
        segment={segment()}
        tags={TAGS}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('补充进来.mp4')).toBeInTheDocument();
    expect(screen.getByText('补充进来')).toBeInTheDocument();
  });

  it('这一段圈不到素材时说明原因，不摆一张空表', () => {
    previewMock.mockReturnValue({
      data: {
        ...PREVIEW,
        candidateCount: 0,
        eligibleCount: 0,
        scopeCount: 0,
        scopeAssets: [],
        outsideCount: 0,
        outsideAssets: [],
      },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(
      <SegmentPoolPreview
        open
        index={1}
        productId="prod_1"
        segment={segment()}
        tags={TAGS}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText(/这一段当前圈不到素材/)).toBeInTheDocument();
  });

  it('截断时说明只列了前几条', () => {
    previewMock.mockReturnValue({
      data: { ...PREVIEW, scopeCount: 900, scopeTruncated: true },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(
      <SegmentPoolPreview
        open
        index={1}
        productId="prod_1"
        segment={segment()}
        tags={TAGS}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText(/候选太多，这里只列前几条/)).toBeInTheDocument();
  });

  it('读取失败时给出原因，不假装没有素材', () => {
    previewMock.mockReturnValue({
      data: undefined,
      isLoading: false,
      isPending: false,
      isError: true,
      error: new Error('候选池读取失败'),
    });
    render(
      <SegmentPoolPreview
        open
        index={1}
        productId="prod_1"
        segment={segment()}
        tags={TAGS}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('读取候选池失败')).toBeInTheDocument();
  });
});
