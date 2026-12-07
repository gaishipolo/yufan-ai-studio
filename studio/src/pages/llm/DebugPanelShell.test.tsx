import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DebugPanelShell } from './DebugPanelShell';

describe('DebugPanelShell', () => {
  it('统一渲染标题、生产配置摘要和恢复操作', async () => {
    const user = userEvent.setup();
    const onRestore = vi.fn();
    render(
      <DebugPanelShell
        ariaLabel="测试调试台"
        title="测试调试台"
        status="已自定义 · model-x · temperature 0.2"
        onRestore={onRestore}
      >
        <p>业务表单</p>
      </DebugPanelShell>,
    );

    expect(screen.getByRole('region', { name: '测试调试台' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '测试调试台' })).toBeInTheDocument();
    expect(screen.getByText(/已自定义 · model-x/)).toBeInTheDocument();
    expect(screen.getByText('业务表单')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /恢复已保存/ }));
    expect(onRestore).toHaveBeenCalledTimes(1);
  });

  it('恢复按钮可以被禁用', () => {
    render(
      <DebugPanelShell
        ariaLabel="测试调试台"
        title="测试调试台"
        onRestore={vi.fn()}
        restoreDisabled
      >
        <p>业务表单</p>
      </DebugPanelShell>,
    );
    expect(screen.getByRole('button', { name: /恢复已保存/ })).toBeDisabled();
  });
});