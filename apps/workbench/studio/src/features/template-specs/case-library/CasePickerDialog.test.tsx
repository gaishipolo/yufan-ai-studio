import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TemplateCaseOut } from '@/shared/api/schema';
import { CasePickerDialog } from './CasePickerDialog';

const { useTemplateCasesMock } = vi.hoisted(() => ({ useTemplateCasesMock: vi.fn() }));

vi.mock('@app/entities/template-case/api/case.queries', () => ({
  useTemplateCases: useTemplateCasesMock,
}));

function caseOf(id: string, name: string): TemplateCaseOut {
  return {
    id,
    name,
    description: '',
    category: '',
    status: 'published',
    specId: 's-' + id,
    specKey: 'spec-' + id,
    specName: '模板-' + id,
    specVersion: 1,
    config: {},
    ownerId: 'u-1',
    ownerName: '作者',
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
  } as TemplateCaseOut;
}

beforeEach(() => {
  useTemplateCasesMock.mockReset();
});

describe('CasePickerDialog', () => {
  it('加载失败时显示错误，而不是「没有可复用的案例」', () => {
    useTemplateCasesMock.mockReturnValue({
      isLoading: false,
      isError: true,
      error: new Error('案例库加载失败'),
      data: undefined,
    });
    render(<CasePickerDialog open onClose={vi.fn()} onPick={vi.fn()} />);
    expect(screen.getByText(/案例库加载失败/)).toBeInTheDocument();
    expect(screen.queryByText('没有可复用的案例')).not.toBeInTheDocument();
  });

  it('超过一页时给出翻页入口，并带上页码请求', async () => {
    const user = userEvent.setup();
    useTemplateCasesMock.mockImplementation((params: {page?: number; pageSize?: number}) => {
      const page = params.page ?? 1;
      return {
        isLoading: false,
        isError: false,
        error: null,
        data: {
          items: [caseOf('c-' + page, '案例-' + page)],
          total: 120,
          page,
          pageSize: params.pageSize ?? 50,
          categories: [],
        },
      };
    });
    render(<CasePickerDialog open onClose={vi.fn()} onPick={vi.fn()} />);
    expect(screen.getByText('案例-1')).toBeInTheDocument();
    expect(screen.getByText(/第 1 \/ 3 页/)).toBeInTheDocument();
    expect(useTemplateCasesMock.mock.calls.at(-1)?.[0]).toMatchObject({page: 1, pageSize: 50});

    await user.click(screen.getByRole('button', {name: '下一页'}));
    expect(screen.getByText('案例-2')).toBeInTheDocument();
    expect(useTemplateCasesMock.mock.calls.at(-1)?.[0]).toMatchObject({page: 2, pageSize: 50});
    expect(screen.getByText(/第 2 \/ 3 页/)).toBeInTheDocument();
  });
});
