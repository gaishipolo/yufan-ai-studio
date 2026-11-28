import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { Tabs } from './Tabs';

const ITEMS = [
  { value: 'providers', label: '供应商配置', count: 2 },
  { value: 'chain', label: '默认模型与降级顺序' },
] as const;

function Harness() {
  const [value, setValue] = useState<'providers' | 'chain'>('providers');
  return <Tabs items={[...ITEMS]} value={value} onChange={setValue} />;
}

describe('Tabs', () => {
  it('把选中态暴露给读屏（aria-pressed），不是只靠下划线', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const providers = screen.getByRole('button', { name: /供应商配置/ });
    const chain = screen.getByRole('button', { name: /默认模型与降级顺序/ });
    expect(providers).toHaveAttribute('aria-pressed', 'true');
    expect(chain).toHaveAttribute('aria-pressed', 'false');

    await user.click(chain);
    expect(chain).toHaveAttribute('aria-pressed', 'true');
    expect(providers).toHaveAttribute('aria-pressed', 'false');
  });

  it('选中页签的计数用墨色，不能是白字压纸面', () => {
    render(<Harness />);
    const count = screen.getByText('2');
    expect(count.className).toContain('text-ink-soft');
    expect(count.className).not.toContain('text-white');
  });
});