import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ReportShot } from '@app/entities/teardown/model/types';
import { ShotTranscriptLines } from './ShotTranscriptLines';

function sampleShot(): ReportShot {
  return {
    index: 1,
    startSec: 0,
    endSec: 5,
    segmentIndex: 0,
    transcriptOriginal: '你好 亲爱的',
    transcriptZh: '你好 亲爱的',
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
        original: '亲爱的',
        zh: '亲爱的',
        speaker: 'S2',
        voice: '女声',
        speakerLabel: '女声B',
      },
    ],
    onScreenText: [],
    provenSellingPoints: '',
    functionTags: [],
    fields: {},
    keyframeSeed: 's1',
  };
}

describe('ShotTranscriptLines', () => {
  it('逐句显示说话人，点击标签可直接修改并回车保存', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <ShotTranscriptLines
        shot={sampleShot()}
        canManage
        onSaveSpeaker={onSave}
        originalSpeakers={{ '1': 'S2·女声' }}
      />,
    );
    expect(screen.getByText('女声A')).toBeInTheDocument();
    expect(screen.getByText('女声B')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /第 2 句说话人：女声B/ }));
    const input = screen.getByLabelText('镜 1 第 2 句说话人');
    fireEvent.change(input, { target: { value: ' 年轻女子 ' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(1, '年轻女子'));
  });

  it('无管理权限时只读，不展示修改输入框', () => {
    render(<ShotTranscriptLines shot={sampleShot()} />);
    expect(screen.getByText('女声A')).toBeInTheDocument();
    const buttons = screen.getAllByRole('button');
    expect(buttons.every((b) => b.hasAttribute('disabled'))).toBe(true);
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('没有逐句台词时回退显示整段台词', () => {
    const shot = sampleShot();
    shot.transcriptLines = [];
    shot.transcriptOriginal = '原文';
    shot.transcriptZh = '中文';
    render(<ShotTranscriptLines shot={shot} />);
    expect(screen.getByText('原文')).toBeInTheDocument();
    expect(screen.getByText('中文')).toBeInTheDocument();
  });
});
