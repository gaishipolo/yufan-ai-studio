import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { FolderTreePanel } from './FolderTreePanel';

function renderPanel(value: string) {
  return render(
    <FolderTreePanel
      folders={[]}
      rootLabel="春装"
      value={value}
      onChange={vi.fn()}
      canManage={false}
      onManage={vi.fn()}
    />,
  );
}

describe('目录树 · 根行选中态', () => {
  it('未归档筛选不借用产品根目录的选中态', () => {
    renderPanel('unfiled');

    expect(screen.getByRole('button', { name: '春装' })).toHaveAttribute(
      'aria-pressed',
      'false',
    );
  });

  it('停在产品根目录时根行仍然高亮', () => {
    renderPanel('');

    expect(screen.getByRole('button', { name: '春装' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });
});