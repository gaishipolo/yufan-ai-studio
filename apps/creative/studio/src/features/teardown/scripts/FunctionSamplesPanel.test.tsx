import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptReferencePatternsOut } from '@/shared/api/schema';
import FunctionSamplesPanel from './FunctionSamplesPanel';

const spies = vi.hoisted(() => ({
  data: null as ScriptReferencePatternsOut | null,
  onInsert: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useScriptReferencePatterns: () => ({ data: spies.data, isLoading: false }),
}));

beforeEach(() => {
  spies.onInsert.mockReset();
  spies.data = {
    groups: [
      {
        function: 'pain',
        label: '痛点',
        total: 2,
        samples: [
          {
            reportId: 'r-1',
            itemId: 'i-1',
            sentenceIndex: 0,
            text: '喂完奶胸型回不去？',
            itemTitle: '痛点口播',
            segmentLabel: '痛点共情',
          },
        ],
      },
      { function: 'selling', label: '卖点', total: 0, samples: [] },
    ],
  };
});

describe('句式样本面板', () => {
  it('按功能分组展示样本，空组给出占位', () => {
    render(<FunctionSamplesPanel onInsert={spies.onInsert} />);
    expect(screen.getByText('痛点')).toBeInTheDocument();
    expect(screen.getByText('卖点')).toBeInTheDocument();
    expect(screen.getByText('喂完奶胸型回不去？')).toBeInTheDocument();
    expect(screen.getByText('暂无样本')).toBeInTheDocument();
  });

  it('点插入把整条样本交给父组件', () => {
    render(<FunctionSamplesPanel onInsert={spies.onInsert} />);
    fireEvent.click(screen.getByRole('button', { name: '插入' }));
    expect(spies.onInsert).toHaveBeenCalledTimes(1);
    expect(spies.onInsert.mock.calls[0][0]).toMatchObject({
      text: '喂完奶胸型回不去？',
      segmentLabel: '痛点共情',
    });
  });
});
