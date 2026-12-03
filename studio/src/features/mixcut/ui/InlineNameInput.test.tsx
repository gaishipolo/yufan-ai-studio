import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { InlineNameInput } from './InlineNameInput';

describe('行内改名输入', () => {
  it('有可访问名称，挂载后自动聚焦并选中原名', () => {
    render(<InlineNameInput label="外套 名称" value="外套" onChange={vi.fn()} />);

    const input = screen.getByRole('textbox', { name: '外套 名称' });
    expect(input).toHaveFocus();
    expect(input).toHaveValue('外套');
    expect((input as HTMLInputElement).selectionStart).toBe(0);
    expect((input as HTMLInputElement).selectionEnd).toBe(2);
  });
});