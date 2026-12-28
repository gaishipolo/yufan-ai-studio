import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TeardownReportView } from '@app/entities/teardown/model/types';
import { ReportReviseModal } from './ReportReviseModal';

const spies = vi.hoisted(() => ({
  mutateAsync: vi.fn(),
  restoreMutateAsync: vi.fn(),
  originalsState: { value: null as unknown },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useReviseReport: () => ({ mutateAsync: spies.mutateAsync, isPending: false }),
  useRestoreReport: () => ({ mutateAsync: spies.restoreMutateAsync, isPending: false }),
  useReportOriginals: () => ({ data: spies.originalsState.value }),
}));

function sampleReport(): TeardownReportView {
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
      shots: [
        {
          index: 1,
          startSec: 0,
          endSec: 5,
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
        },
      ],
      structureSegments: [],
      videoFields: [
        { key: 'scene', label: '场景', type: 'text', source: 'text', badge: 'ai_guess', value: '室内' },
        { key: 'points', label: '卖点', type: 'list', source: 'text', badge: 'ai_draft', value: ['旧卖点'] },
      ],
      videoTags: [],
      warnings: [],
    },
    warnings: [],
  };
}

function renderModal(overrides?: { onSaved?: (v: TeardownReportView) => void; onClose?: () => void }) {
  const report = sampleReport();
  const onSaved = overrides?.onSaved ?? vi.fn();
  const onClose = overrides?.onClose ?? vi.fn();
  render(<ReportReviseModal open onClose={onClose} report={report} onSaved={onSaved} />);
  return { report, onSaved, onClose };
}

describe('报告修订弹窗', () => {
  beforeEach(() => {
    spies.mutateAsync.mockReset();
    spies.restoreMutateAsync.mockReset();
    spies.originalsState.value = null;
  });

  it('只提交改动过的字段并包含列表/文本/逐镜头修订', async () => {
    const updated = { ...sampleReport(), id: 'rep-1' };
    spies.mutateAsync.mockResolvedValue(updated);
    const { onSaved, onClose } = renderModal();

    fireEvent.change(screen.getByLabelText('整条字段 场景'), { target: { value: ' 户外夜间 ' } });
    fireEvent.change(screen.getByLabelText('整条字段 卖点'), {
      target: { value: ' 轻便 \n亮度高\n' },
    });
    fireEvent.change(screen.getByLabelText('镜 1 画面'), { target: { value: ' 手持特写 ' } });
    fireEvent.change(screen.getByLabelText('镜 1 卖点举证'), { target: { value: ' 亮度高 ' } });
    fireEvent.change(screen.getByLabelText('镜 1 画面文字'), {
      target: { value: ' 一开就亮 \n\n第二行 ' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存修订' }));

    await waitFor(() => expect(spies.mutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.mutateAsync).toHaveBeenCalledWith({
      reportId: 'rep-1',
      revision: {
        videoFields: [
          { key: 'scene', value: '户外夜间' },
          { key: 'points', value: ['轻便', '亮度高'] },
        ],
        shots: [
          {
            shotIndex: 1,
            fields: { visual: '手持特写' },
            provenSellingPoints: '亮度高',
            onScreenText: ['一开就亮', '第二行'],
          },
        ],
      },
    });
    expect(onSaved).toHaveBeenCalledWith(updated);
    expect(onClose).toHaveBeenCalled();
  });

  it('可以修改逐句说话人并只提交有变化的行', async () => {
    const updated = sampleReport();
    spies.mutateAsync.mockResolvedValue(updated);
    renderModal();
    const speakerInput = screen.getByLabelText('镜 1 第 2 句说话人');
    expect(speakerInput).toHaveValue('女声B');
    fireEvent.change(speakerInput, { target: { value: ' 年轻女子 ' } });
    fireEvent.click(screen.getByRole('button', { name: '保存修订' }));
    await waitFor(() => expect(spies.mutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.mutateAsync).toHaveBeenCalledWith({
      reportId: 'rep-1',
      revision: {
        videoFields: [],
        shots: [
          {
            shotIndex: 1,
            transcriptSpeakers: [{ lineIndex: 1, speaker: '年轻女子' }],
          },
        ],
      },
    });
  });

  it('没有修改内容时提示且不调用接口', async () => {
    renderModal();
    fireEvent.click(screen.getByRole('button', { name: '保存修订' }));
    expect(await screen.findByText('没有修改内容')).toBeInTheDocument();
    expect(spies.mutateAsync).not.toHaveBeenCalled();
  });

  it('保存失败时展示接口错误', async () => {
    spies.mutateAsync.mockRejectedValue(new Error('报告锁住了'));
    renderModal();
    fireEvent.change(screen.getByLabelText('整条字段 场景'), { target: { value: '户外' } });
    fireEvent.click(screen.getByRole('button', { name: '保存修订' }));
    expect(await screen.findByText('报告锁住了')).toBeInTheDocument();
  });

  it('有 AI 原值时展示并提供恢复', async () => {
    spies.originalsState.value = {
      videoFields: { scene: { value: '室内', badge: 'ai_guess' } },
      shots: {
        '1': {
          fields: { visual: '旧画面' },
          provenSellingPoints: '旧卖点',
          onScreenText: ['旧字幕'],
        },
      },
      videoTags: {},
      shotFunctionTags: {},
      segments: {},
    };
    const updated = sampleReport();
    spies.restoreMutateAsync.mockResolvedValue(updated);
    const { onSaved } = renderModal();
    expect(screen.getByText('AI 原值：室内')).toBeInTheDocument();
    expect(screen.getByText('AI 原值：旧画面')).toBeInTheDocument();
    expect(screen.getByText('AI 原值：旧卖点')).toBeInTheDocument();
    expect(screen.getByText('AI 原值：旧字幕')).toBeInTheDocument();
    const restoreButtons = screen.getAllByRole('button', { name: '恢复' });
    fireEvent.click(restoreButtons[0]);
    await waitFor(() =>
      expect(spies.restoreMutateAsync).toHaveBeenCalledWith({
        reportId: 'rep-1',
        restore: { videoFields: ['scene'] },
      }),
    );
    expect(onSaved).toHaveBeenCalledWith(updated);
  });
});
