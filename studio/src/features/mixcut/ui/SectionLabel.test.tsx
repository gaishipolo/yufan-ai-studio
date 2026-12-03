import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SectionLabel } from './SectionLabel';

describe('小节标题', () => {
  it('使用 token 字距，并支持行内标签', () => {
    const { container } = render(
      <>
        <SectionLabel>产品</SectionLabel>
        <SectionLabel as="span">类别</SectionLabel>
      </>,
    );

    const block = screen.getByText('产品');
    const inline = screen.getByText('类别');
    expect(block.tagName).toBe('P');
    expect(inline.tagName).toBe('SPAN');
    expect(block).toHaveClass('text-micro', 'tracking-widest', 'text-ink-mute');
    expect(inline).toHaveClass('tracking-widest');
    expect(container.querySelector('.tracking-\\[\\.1em\\]')).toBeNull();
  });
});