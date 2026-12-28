import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReportShot, TeardownReportView } from '@app/entities/teardown/model/types';
import { ShotEditModal } from './ShotEditModal';

const spies = vi.hoisted(() => ({
  reviseMutateAsync: vi.fn(),
  restoreMutateAsync: vi.fn(),
  resplitMutateAsync: vi.fn(),
  originalsState: { value: null as unknown },
  toast: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useReviseReport: () => ({ mutateAsync: spies.reviseMutateAsync, isPending: false }),
  useRestoreReport: () => ({ mutateAsync: spies.restoreMutateAsync, isPending: false }),
  useResplitReport: () => ({ mutateAsync: spies.resplitMutateAsync, isPending: false }),
  useReportOriginals: () => ({ data: spies.originalsState.value }),
}));

function sampleShot(): ReportShot {
  return {
    index: 1,
    shotId: 's1',
    startSec: 0,
    endSec: 10,
    segmentIndex: 0,
    transcriptOriginal: '',
    transcriptZh: '',
    transcriptLines: [
      {
        startSec: 0,
        endSec: 1.5,
        original: '你好',
        zh: '你好',
        speaker: 'S1',
        voice: '女声',
        speakerLabel: '女声A',
      },
      {
        startSec: 1.6,
        endSec: 3.5,
        original: '再见',
        zh: '再见',
        speaker: 'S2',
        voice: '女声',
        speakerLabel: '女声B',
      },
    ],
    onScreenText: ['旧字幕'],
    provenSellingPoints: '旧卖点',
    functionTags: [],
    fields: { visual: '旧画面' },
    keyframeSeed: 's1',
  };
}

function sampleReport(shot = sampleShot()): TeardownReportView {
  return {
    id: 'rep-1',
    itemId: 'item-1',
    templateId: 'builtin',
    templateRevision: 1,
    templateName: '参考图式创意拆解',
    templateSnapshot: {
      name: '参考图式创意拆解',
      description: '',
      analysisGuidance: '',
      structureInstruction: '',
      shotFields: [{ key: 'visual', label: '画面', type: 'text', instruction: '' }],
      videoFields: [],
      videoTagGroupIds: [],
      shotTagGroupId: '',
    },
    status: 'succeeded',
    stage: 'done',
    errorMessage: '',
    createdAt: '2026-12-15T10:00:00Z',
    finishedAt: '2026-12-15T10:01:00Z',
    models: 'fake/model',
    usage: null,
    progressPct: 100,
    shotsDone: 1,
    shotsTotal: 1,
    result: {
      transcriptLanguage: 'zh',
      translated: false,
      transcriptSegments: [],
      shots: [shot],
      structureSegments: [],
      videoFields: [],
      videoTags: [],
      warnings: [],
    },
    warnings: [],
  };
}

function renderModal(overrides?: {
  shot?: ReportShot;
  onSaved?: (v: TeardownReportView) => void;
  onResplitStarted?: (v: TeardownReportView) => void;
  onClose?: () => void;
}) {
  const shot = overrides?.shot ?? sampleShot();
  const report = sampleReport(shot);
  const onSaved = overrides?.onSaved ?? vi.fn();
  const onResplitStarted = overrides?.onResplitStarted ?? vi.fn();
  const onClose = overrides?.onClose ?? vi.fn();
  render(
    <ShotEditModal
      open
      onClose={onClose}
      report={report}
      shot={shot}
      onSaved={onSaved}
      onResplitStarted={onResplitStarted}
    />,
  );
  return { report, shot, onSaved, onResplitStarted, onClose };
}

describe('单镜头编辑弹窗', () => {
  beforeEach(() => {
    spies.reviseMutateAsync.mockReset();
    spies.restoreMutateAsync.mockReset();
    spies.resplitMutateAsync.mockReset();
    spies.toast.mockReset();
    spies.originalsState.value = null;
  });

  it('只提交改动过的镜头字段、卖点、画面文字与逐句说话人', async () => {
    const updated = sampleReport();
    spies.reviseMutateAsync.mockResolvedValue(updated);
    const { onSaved, onClose } = renderModal();

    fireEvent.change(screen.getByLabelText('镜 1 画面'), { target: { value: ' 手持特写 ' } });
    fireEvent.change(screen.getByLabelText('镜 1 卖点举证'), { target: { value: ' 亮度高 ' } });
    fireEvent.change(screen.getByLabelText('镜 1 画面文字'), {
      target: { value: ' 一开就亮 \n\n第二行 ' },
    });
    fireEvent.change(screen.getByLabelText('镜 1 第 2 句说话人'), {
      target: { value: ' 年轻女子 ' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存修订' }));

    await waitFor(() => expect(spies.reviseMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.reviseMutateAsync).toHaveBeenCalledWith({
      reportId: 'rep-1',
      revision: {
        shots: [
          {
            shotIndex: 1,
            fields: { visual: '手持特写' },
            provenSellingPoints: '亮度高',
            onScreenText: ['一开就亮', '第二行'],
            transcriptSpeakers: [{ lineIndex: 1, speaker: '年轻女子' }],
          },
        ],
      },
    });
    expect(spies.toast).toHaveBeenCalledWith('镜头修订已保存', 'success');
    expect(onSaved).toHaveBeenCalledWith(updated);
    expect(onClose).toHaveBeenCalled();
  });

  it('没有修改内容时提示且不调用接口', () => {
    renderModal();
    fireEvent.click(screen.getByRole('button', { name: '保存修订' }));
    expect(screen.getByText('没有修改内容')).toBeInTheDocument();
    expect(spies.reviseMutateAsync).not.toHaveBeenCalled();
  });

  it('展示 AI 原值并支持恢复单个镜头字段', async () => {
    spies.originalsState.value = {
      videoFields: {},
      shots: {
        '1': {
          fields: { visual: 'AI 旧画面' },
          provenSellingPoints: 'AI 旧卖点',
          onScreenText: ['AI 旧字幕'],
        },
      },
      videoTags: {},
      shotFunctionTags: {},
      segments: {},
    };
    const updated = sampleReport();
    spies.restoreMutateAsync.mockResolvedValue(updated);
    const { onSaved } = renderModal();
    expect(screen.getByText('AI 原值：AI 旧画面')).toBeInTheDocument();
    expect(screen.getByText('AI 原值：AI 旧卖点')).toBeInTheDocument();
    expect(screen.getByText('AI 原值：AI 旧字幕')).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: '恢复' })[0]);
    await waitFor(() =>
      expect(spies.restoreMutateAsync).toHaveBeenCalledWith({
        reportId: 'rep-1',
        restore: { shots: [{ shotIndex: 1, fields: ['visual'] }] },
      }),
    );
    expect(onSaved).toHaveBeenCalledWith(updated);
  });

  it('在当前帧添加断点并一分为多重新拆解镜头', async () => {
    const queued = sampleReport();
    queued.status = 'queued';
    queued.stage = 'resplit';
    spies.resplitMutateAsync.mockResolvedValue(queued);
    const { onResplitStarted, onClose } = renderModal();

    expect(screen.getByRole('button', { name: '重新拆解该镜头' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('镜头预览位置'), { target: { value: '7.5' } });
    expect(screen.getByText('当前帧 7.5s')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '添加断点' }));
    expect(screen.getByText('拆成 2 个镜头')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重新拆解该镜头（拆成 2 个）' }));
    expect(screen.getByText(/该镜头的人工修订不会保留/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '确认重新拆解（拆成 2 个）' }));

    await waitFor(() =>
      expect(spies.resplitMutateAsync).toHaveBeenCalledWith({
        reportId: 'rep-1',
        shotId: 's1',
        breakpoints: [7.5],
      }),
    );
    expect(spies.toast).toHaveBeenCalledWith('已开始重新拆解该镜头', 'success');
    expect(onResplitStarted).toHaveBeenCalledWith(queued);
    expect(onClose).toHaveBeenCalled();
  });

  it('最多设置 4 个断点（最多拆成 5 个镜头）', () => {
    renderModal();
    for (const value of ['2', '4', '6', '8']) {
      fireEvent.change(screen.getByLabelText('镜头预览位置'), { target: { value } });
      fireEvent.click(screen.getByRole('button', { name: '添加断点' }));
    }
    expect(screen.getByText('拆成 5 个镜头')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '添加断点' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '添加断点' })).toHaveAttribute(
      'title',
      '最多设置 4 个断点',
    );
    expect(screen.getByRole('button', { name: '重新拆解该镜头（拆成 5 个）' })).toBeEnabled();
  });
});
