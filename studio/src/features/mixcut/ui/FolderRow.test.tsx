import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { FOLDER_INDENT_STEP, FolderRow } from './FolderRow';

describe('目录行', () => {
  it('三处共用同一缩进步长，并保留选中/禁用语义', () => {
    render(
      <FolderRow
        depth={2}
        label="F1"
        selected
        disabled
        onSelect={vi.fn()}
      />,
    );

    const button = screen.getByRole('button', { name: 'F1' });
    expect(button.parentElement?.style.paddingLeft).toBe(`${2 * FOLDER_INDENT_STEP}px`);
    expect(button).toHaveAttribute('aria-pressed', 'true');
    expect(button).toBeDisabled();
  });

  it('管理弹窗这种非选择行不会凭空多出一个按钮', () => {
    render(<FolderRow depth={0} label="目录 A" />);
    expect(screen.getByText('目录 A')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});