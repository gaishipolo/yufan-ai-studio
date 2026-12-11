import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutDedupe } from '@/shared/api/schema';
import { MixcutDedupeFields } from './MixcutDedupeFields';

function renderFields({
  dedupe,
  assetMaxUsesPerOrder = 1,
  context = 'order',
  onChange = vi.fn(),
}: {
  dedupe?: MixcutDedupe;
  assetMaxUsesPerOrder?: number;
  context?: 'order' | 'framework';
  onChange?: (next: MixcutDedupe) => void;
} = {}) {
  return render(
    <MixcutDedupeFields
      dedupe={dedupe}
      assetMaxUsesPerOrder={assetMaxUsesPerOrder}
      context={context}
      onChange={onChange}
    />,
  );
}

describe('素材重合率档位', () => {
  it('旧配置缺 dedupe 时按「不去重」渲染，顺序与值固定', () => {
    renderFields();

    expect(
      within(screen.getByRole('radiogroup', { name: '素材重合率档位' }))
        .getAllByRole('radio')
        .map((radio) => radio.textContent),
    ).toEqual(['不去重', '最弱 50%', '弱 40%', '中 30%', '强 20%', '最强 10%']);
    expect(screen.getByRole('radio', { name: '不去重' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.getByRole('radiogroup', { name: '素材重合率档位' })).toBeInTheDocument();
  });

  it('重合率档位放在可横向滚动的容器里，不撑破窄屏文档', () => {
    renderFields();
    const scroll = screen.getByTestId('overlap-segmented-scroll');
    expect(scroll.className).toContain('overflow-x-auto');
    expect(scroll.className).toContain('max-w-full');
    expect(scroll).toContainElement(
      screen.getByRole('radiogroup', { name: '素材重合率档位' }),
    );
  });

  it('点击每个档位都回传对应的 overlap 值', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderFields({ onChange });

    const cases = [
      ['最弱 50%', 'weakest'],
      ['弱 40%', 'weak'],
      ['中 30%', 'mid'],
      ['强 20%', 'strong'],
      ['最强 10%', 'strongest'],
      ['不去重', 'none'],
    ] as const;
    for (const [label, value] of cases) {
      await user.click(screen.getByRole('radio', { name: label }));
      expect(onChange).toHaveBeenLastCalledWith({ overlap: value });
    }
  });

  it('非 none 且 cap=1 时提示出现；cap=2 后消失，提示区始终预留高度', () => {
    const view = renderFields({ dedupe: { overlap: 'strong' }, assetMaxUsesPerOrder: 1 });

    expect(
      screen.getByText(/同一素材全单最多用 1 次，重合率限制不会生效/),
    ).toBeInTheDocument();
    const hint = screen.getByRole('status');
    expect(hint.className).toContain('min-h-10');

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ overlap: 'strong' }}
        assetMaxUsesPerOrder={2}
        context="order"
        onChange={vi.fn()}
      />,
    );
    expect(
      screen.queryByText(/重合率限制不会生效/),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('status').className).toContain('min-h-10');
  });

  it('none 档不显示 cap 提示', () => {
    renderFields({ dedupe: { overlap: 'none' }, assetMaxUsesPerOrder: 1 });

    expect(screen.queryByText(/重合率限制不会生效/)).not.toBeInTheDocument();
  });

  it('框架上下文用「这份配方」措辞', () => {
    renderFields({
      dedupe: { overlap: 'strongest' },
      assetMaxUsesPerOrder: 1,
      context: 'framework',
    });

    expect(
      screen.getByText(/这份配方里同一素材最多用 1 次/),
    ).toBeInTheDocument();
  });
});

describe('画面扰动开关', () => {
  it('旧配置缺 visual 时默认关闭', () => {
    renderFields({ dedupe: { overlap: 'none' } });

    expect(
      screen.getByRole('checkbox', { name: '画面扰动（每条随机）' }),
    ).not.toBeChecked();
    expect(screen.queryByText(/重试不换参数/)).not.toBeInTheDocument();
  });

  it('打开回传 visual=true、关闭回传 false，并保留 overlap', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const view = renderFields({ dedupe: { overlap: 'strong' }, onChange });

    await user.click(
      screen.getByRole('checkbox', { name: '画面扰动（每条随机）' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({ overlap: 'strong', visual: true });

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ overlap: 'strong', visual: true }}
        assetMaxUsesPerOrder={1}
        context="order"
        onChange={onChange}
      />,
    );
    onChange.mockClear();
    await user.click(
      screen.getByRole('checkbox', { name: '画面扰动（每条随机）' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({ overlap: 'strong', visual: false });
  });

  it('打开后显示参数范围与「重试不换」，提示区预留高度', () => {
    renderFields({ dedupe: { overlap: 'none', visual: true } });

    expect(screen.getByText(/放大 7–10%/)).toBeInTheDocument();
    expect(screen.getByText(/旋转 0.3–0.6°/)).toBeInTheDocument();
    expect(screen.getByText(/提速 2–3%/)).toBeInTheDocument();
    expect(screen.getByText(/重试不换参数/)).toBeInTheDocument();
    expect(screen.getByText(/重试不换参数/).className).toContain('min-h-10');
  });

  it('框架上下文提示带「这份配方」', () => {
    renderFields({
      dedupe: { overlap: 'none', visual: true },
      context: 'framework',
    });

    expect(screen.getByText(/这份配方：/)).toBeInTheDocument();
    expect(screen.getByText(/重试不换参数/)).toBeInTheDocument();
  });
});
describe('口播去重档位', () => {
  function voiceoverGroup() {
    return screen.getByRole('radiogroup', { name: '口播去重档位' });
  }

  it('旧配置缺 voiceover 时默认关闭，三个档位顺序固定', () => {
    renderFields();

    expect(
      within(voiceoverGroup())
        .getAllByRole('radio')
        .map((radio) => radio.textContent),
    ).toEqual(['关闭', '标准', '严格']);
    expect(
      within(voiceoverGroup()).getByRole('radio', { name: '关闭' }),
    ).toHaveAttribute('aria-checked', 'true');
  });

  it('切换标准/严格/关闭都回传 enum，并保留 A/B 设置', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const view = renderFields({
      dedupe: { overlap: 'strong', visual: true },
      onChange,
    });

    await user.click(
      within(voiceoverGroup()).getByRole('radio', { name: '标准' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({
      overlap: 'strong',
      visual: true,
      voiceover: 'standard',
    });

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ overlap: 'strong', visual: true, voiceover: 'standard' }}
        assetMaxUsesPerOrder={1}
        context="order"
        onChange={onChange}
      />,
    );
    onChange.mockClear();
    await user.click(
      within(voiceoverGroup()).getByRole('radio', { name: '严格' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({
      overlap: 'strong',
      visual: true,
      voiceover: 'strict',
    });

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ overlap: 'strong', visual: true, voiceover: 'strict' }}
        assetMaxUsesPerOrder={1}
        context="order"
        onChange={onChange}
      />,
    );
    onChange.mockClear();
    await user.click(
      within(voiceoverGroup()).getByRole('radio', { name: '关闭' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({
      overlap: 'strong',
      visual: true,
      voiceover: 'off',
    });
  });

  it('标准档提示 0.85/6 字，提示区固定高度', () => {
    renderFields({ dedupe: { overlap: 'none', voiceover: 'standard' } });

    const hint = screen.getByText(/标准：.*0\.85/);
    expect(hint.textContent).toContain('至少 6 字');
    expect(hint.textContent).toContain('提交只使用已转写素材');
    expect(hint.className).toContain('min-h-10');
  });

  it('严格档提示 0.80/5 字与短句误报说明', () => {
    renderFields({ dedupe: { overlap: 'none', voiceover: 'strict' } });

    const hint = screen.getByText(/严格：.*0\.80/);
    expect(hint.textContent).toContain('至少 5 字');
    expect(hint.textContent).toContain('短句误报可能增加');
    expect(hint.className).toContain('min-h-10');
  });

  it('关闭时不显示口播说明', () => {
    renderFields({ dedupe: { overlap: 'none', voiceover: 'off' } });

    expect(screen.queryByText(/提交只使用已转写素材/)).not.toBeInTheDocument();
  });

  it('框架上下文提示带「这份配方」', () => {
    renderFields({
      dedupe: { overlap: 'none', voiceover: 'strict' },
      context: 'framework',
    });
    expect(screen.getByText(/这份配方：.*0\.80/)).toBeInTheDocument();
  });
});
