import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { YytMaterialRow } from '@app/entities/yyt/model/types';

vi.mock('@app/entities/yyt/api/yyt.api', () => ({
  yytApi: { materialVideo: vi.fn() },
}));
vi.mock('@app/entities/yyt/api/yyt.queries', () => ({
  useYytMaterials: () => ({ data: null, isLoading: false, isError: false, refetch: vi.fn() }),
  useYytOrgOptions: () => ({ data: null }),
  useYytTags: () => ({ data: [] }),
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useYytBatchTeardown: () => ({ mutate: vi.fn(), isPending: false }),
}));

import { MaterialDetail } from './MaterialsPanel';

function row(over: Partial<YytMaterialRow> = {}): YytMaterialRow {
  return {
    videoId: '10800586',
    fileName: '测试素材.mp4',
    coverPath: '',
    videoPath: '',
    linkUrl: null,
    category: '',
    tags: [],
    teamName: '',
    groupName: '',
    authorName: '',
    materialIds: [],
    statCost: 43.02,
    payOrderAmount: 98,
    payOrderCount: 1,
    roi: 2.28,
    showCount: 266,
    clickCount: 16,
    clickRate: 6.02,
    convertCount: 1,
    convertRate: 6.25,
    convertCost: 43.02,
    payOrderCost: 98,
    totalPlay: 272,
    playOverRate: 5.15,
    likeCount: 0,
    commentCount: 0,
    launchStatus: 1,
    launchStatusText: '投放中',
    auditReason: '',
    createTime: '2026-02-11 08:11:34',
    ...over,
  };
}

const originalExecCommand = document.execCommand;

afterEach(() => {
  document.execCommand = originalExecCommand;
  Object.defineProperty(window, 'isSecureContext', { configurable: true, value: undefined });
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
});

describe('素材详情 · 复制成片 ID', () => {
  it('没有千川素材 ID 时也展示系统视频 ID 并提供复制按钮', () => {
    render(<MaterialDetail row={row({ materialIds: [] })} />);
    expect(screen.getByText(/系统视频 ID：10800586/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '复制成片 ID' })).toBeInTheDocument();
  });

  it('复制成功按钮变为已复制', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    render(<MaterialDetail row={row()} />);
    fireEvent.click(screen.getByRole('button', { name: '复制成片 ID' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '已复制' })).toBeInTheDocument());
    expect(writeText).toHaveBeenCalledWith('10800586');
  });

  it('复制失败时给出提示，不假装成功', async () => {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: false });
    document.execCommand = vi.fn(() => false);
    render(<MaterialDetail row={row()} />);
    fireEvent.click(screen.getByRole('button', { name: '复制成片 ID' }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '复制失败，请手动复制' })).toBeInTheDocument(),
    );
    expect(screen.queryByRole('button', { name: '已复制' })).toBeNull();
  });
});
