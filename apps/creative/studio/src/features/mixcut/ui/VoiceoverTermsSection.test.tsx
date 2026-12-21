import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/shared/api/types';
import VoiceoverTermsSection from './VoiceoverTermsSection';

const h = vi.hoisted(() => ({
  state: { current: {} as Record<string, unknown> },
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutVoiceoverTerms: () => h.state.current,
}));

const ROWS = [
  { wrong: '双截大醋', correct: '双节大促', note: '促销词；来自 C0d 指定纠正表。' },
  { wrong: '重粉', correct: '宠粉（待确认）', note: '不要自动替换；待确认。' },
  { wrong: '充粉', correct: '待确认', note: '' },
];

beforeEach(() => {
  h.state.current = {
    data: ROWS,
    isLoading: false,
    isError: false,
    error: null,
  };
});

function renderSection() {
  return render(<VoiceoverTermsSection />);
}

describe('口播词表（只读）', () => {
  it('渲染三列表格与行内容，空备注显示 —', () => {
    renderSection();

    expect(screen.getByRole('region', { name: '口播词表' })).toBeInTheDocument();
    expect(
      screen.getByRole('columnheader', { name: '错误形式' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('columnheader', { name: '正确形式' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: '备注' })).toBeInTheDocument();
    expect(screen.getByText('双截大醋')).toBeInTheDocument();
    expect(screen.getByText('双节大促')).toBeInTheDocument();
    expect(screen.getByText('宠粉（待确认）')).toBeInTheDocument();
    expect(screen.getByText('—')).toBeInTheDocument();
  });

  it('没有编辑/保存入口（词表只展示）', () => {
    renderSection();

    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('加载态显示提示', () => {
    h.state.current = {
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
    };
    renderSection();

    expect(screen.getByText('加载词表中…')).toBeInTheDocument();
  });

  it('错误态显示 ApiError.message 且不崩页', () => {
    h.state.current = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new ApiError('读取词表时后端报错', 500),
    };
    renderSection();

    expect(screen.getByText('词表读取失败')).toBeInTheDocument();
    expect(screen.getByText('读取词表时后端报错')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('空态显示中性说明', () => {
    h.state.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderSection();

    expect(screen.getByText(/暂无词表/)).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});