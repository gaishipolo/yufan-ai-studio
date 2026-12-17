import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { TagChipPicker } from './TagChipPicker';

const TAGS = [
  { id: 't1', categoryId: 'c1', name: 'AI 开头', sortOrder: 1, assetCount: 0 },
  { id: 't2', categoryId: 'c1', name: '口播', sortOrder: 2, assetCount: 0 },
];

describe('TagChipPicker · 选中态', () => {
  it('选中为实心主色 + 勾选图标，未选为浅底描边', () => {
    render(<TagChipPicker tags={TAGS} value={['t1']} onChange={vi.fn()} />);
    const selected = screen.getByRole('button', { name: 'AI 开头' });
    const idle = screen.getByRole('button', { name: '口播' });
    expect(selected).toHaveAttribute('aria-pressed', 'true');
    expect(idle).toHaveAttribute('aria-pressed', 'false');
    expect(selected.className).toContain('bg-primary');
    expect(selected.className).toContain('text-canvas');
    expect(selected.className).not.toContain('text-white');
    expect(selected.querySelector('svg')).not.toBeNull();
    expect(idle.className).toContain('bg-panel-soft');
    expect(idle.className).not.toContain('text-canvas');
    expect(idle.querySelector('svg')).toBeNull();
  });

  it('点击切换并回调新的 tagIds', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<TagChipPicker tags={TAGS} value={['t1']} onChange={onChange} />);
    await user.click(screen.getByRole('button', { name: '口播' }));
    expect(onChange).toHaveBeenCalledWith(['t1', 't2']);
    await user.click(screen.getByRole('button', { name: 'AI 开头' }));
    expect(onChange).toHaveBeenLastCalledWith([]);
  });

  it('禁用时不可点击', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<TagChipPicker tags={TAGS} value={[]} onChange={onChange} disabled />);
    const button = screen.getByRole('button', { name: '口播' });
    expect(button).toBeDisabled();
    await user.click(button);
    expect(onChange).not.toHaveBeenCalled();
  });
});
