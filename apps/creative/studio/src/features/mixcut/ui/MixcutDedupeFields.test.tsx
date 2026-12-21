import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutDedupe } from '@/shared/api/schema';
import { MixcutDedupeFields } from './MixcutDedupeFields';

function renderFields({
  dedupe,
  assetMaxUsesPerOrder = 0,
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

describe('视觉扰动六档', () => {
  it('旧配置缺 dedupe 时按「无」渲染，顺序与值固定；不再有画面扰动开关', () => {
    renderFields();

    const group = screen.getByRole('radiogroup', { name: '视觉扰动档位' });
    expect(
      within(group)
        .getAllByRole('radio')
        .map((radio) => radio.textContent),
    ).toEqual(['无', '最弱', '弱', '中', '强', '最强']);
    expect(within(group).getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByText(/画面扰动/)).not.toBeInTheDocument();
  });

  it('六档控件放在可横向滚动的容器里，不撑破窄屏文档', () => {
    renderFields();
    const scroll = screen.getByTestId('visual-level-segmented-scroll');
    expect(scroll.className).toContain('overflow-x-auto');
    expect(scroll.className).toContain('max-w-full');
    expect(scroll).toContainElement(
      screen.getByRole('radiogroup', { name: '视觉扰动档位' }),
    );
  });

  it('点击每个档位都回传 visualLevel，并清掉旧 visual/overlap', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderFields({ onChange });

    const cases = [
      ['最弱', 'weakest'],
      ['弱', 'weak'],
      ['中', 'mid'],
      ['强', 'strong'],
      ['最强', 'strongest'],
      ['无', 'none'],
    ] as const;
    for (const [label, value] of cases) {
      await user.click(screen.getByRole('radio', { name: label }));
      expect(onChange).toHaveBeenLastCalledWith({
        visualLevel: value,
        visual: false,
        overlap: 'none',
      });
    }
  });

  it('旧订单 visual=true 映射为最强；visual=false 映射为无', () => {
    const view = renderFields({ dedupe: { visual: true } });
    expect(screen.getByRole('radio', { name: '最强' })).toHaveAttribute(
      'aria-checked',
      'true',
    );

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ visual: false }}
        assetMaxUsesPerOrder={0}
        context="order"
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
  });

  it('显式 visualLevel（含无）优先于旧 visual=true', () => {
    renderFields({ dedupe: { visual: true, visualLevel: 'none' } });
    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
  });

  it('最强档文案严格包含四个参数与「重试不换参数」，提示区预留高度', () => {
    renderFields({ dedupe: { visualLevel: 'strongest' } });

    const hint = screen.getByText(/放大 7–10%/);
    expect(hint.textContent).toContain('旋转 0.3–0.6°');
    expect(hint.textContent).toContain('调色');
    expect(hint.textContent).toContain('提速 2–3%');
    expect(hint.textContent).toContain('重试不换参数');
    expect(hint.className).toContain('min-h-10');
  });

  it('低档按强度比例减弱：最弱 20%、弱 40%、中 60%、强 80%', () => {
    const view = renderFields({ dedupe: { visualLevel: 'weakest' } });
    expect(screen.getByText(/最强档的 20%/)).toBeInTheDocument();

    for (const [level, percent] of [
      ['weak', '40%'],
      ['mid', '60%'],
      ['strong', '80%'],
    ] as const) {
      view.rerender(
        <MixcutDedupeFields
          dedupe={{ visualLevel: level }}
          assetMaxUsesPerOrder={0}
          context="order"
          onChange={vi.fn()}
        />,
      );
      expect(screen.getByText(new RegExp(`最强档的 ${percent}`))).toBeInTheDocument();
    }
  });

  it('无档说明不放大、不旋转、不调色、不改速', () => {
    renderFields({ dedupe: { visualLevel: 'none' } });
    const hint = screen.getByText(/不放大、不旋转、不调色、不改变速度/);
    expect(hint.className).toContain('min-h-10');
  });

  it('框架上下文提示带「这份配方」', () => {
    renderFields({
      dedupe: { visualLevel: 'strongest' },
      context: 'framework',
    });
    expect(screen.getByText(/这份配方：最强：放大 7–10%/)).toBeInTheDocument();
  });
});

describe('组合唯一与素材次数提示', () => {
  it('始终提示「同一工单内两条成片的素材集合不能相同」', () => {
    renderFields();
    expect(
      screen.getByText(/同一工单内两条成片的素材集合不能相同/),
    ).toBeInTheDocument();
  });

  it('cap=0 显示不限；cap=3 显示全单最多 3 次', () => {
    const view = renderFields({ assetMaxUsesPerOrder: 0 });
    expect(screen.getByText(/同一素材使用次数：不限/)).toBeInTheDocument();

    view.rerender(
      <MixcutDedupeFields
        dedupe={undefined}
        assetMaxUsesPerOrder={3}
        context="order"
        onChange={vi.fn()}
      />,
    );
    expect(
      screen.getByText(/同一素材全单最多用 3 次/),
    ).toBeInTheDocument();
  });

  it('框架上下文用「这份配方」与配方口径', () => {
    renderFields({ assetMaxUsesPerOrder: 2, context: 'framework' });
    const line = screen.getByText(/同一工单内两条成片的素材集合不能相同/);
    expect(line.textContent).toContain('这份配方：');
    expect(line.textContent).toContain('同一素材最多用 2 次');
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

  it('切换标准/严格/关闭都回传 enum，并保留视觉档位', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const view = renderFields({
      dedupe: { visualLevel: 'strong' },
      onChange,
    });

    await user.click(
      within(voiceoverGroup()).getByRole('radio', { name: '标准' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({
      visualLevel: 'strong',
      voiceover: 'standard',
    });

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ visualLevel: 'strong', voiceover: 'standard' }}
        assetMaxUsesPerOrder={0}
        context="order"
        onChange={onChange}
      />,
    );
    onChange.mockClear();
    await user.click(
      within(voiceoverGroup()).getByRole('radio', { name: '严格' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({
      visualLevel: 'strong',
      voiceover: 'strict',
    });

    view.rerender(
      <MixcutDedupeFields
        dedupe={{ visualLevel: 'strong', voiceover: 'strict' }}
        assetMaxUsesPerOrder={0}
        context="order"
        onChange={onChange}
      />,
    );
    onChange.mockClear();
    await user.click(
      within(voiceoverGroup()).getByRole('radio', { name: '关闭' }),
    );
    expect(onChange).toHaveBeenLastCalledWith({
      visualLevel: 'strong',
      voiceover: 'off',
    });
  });

  it('标准档提示 0.85/6 字，提示区固定高度', () => {
    renderFields({ dedupe: { visualLevel: 'none', voiceover: 'standard' } });

    const hint = screen.getByText(/标准：.*0\.85/);
    expect(hint.textContent).toContain('至少 6 字');
    expect(hint.textContent).toContain('提交只使用已转写素材');
    expect(hint.className).toContain('min-h-10');
  });

  it('严格档提示 0.80/5 字与短句误报说明', () => {
    renderFields({ dedupe: { visualLevel: 'none', voiceover: 'strict' } });

    const hint = screen.getByText(/严格：.*0\.80/);
    expect(hint.textContent).toContain('至少 5 字');
    expect(hint.textContent).toContain('短句误报可能增加');
    expect(hint.className).toContain('min-h-10');
  });

  it('关闭时不显示口播说明', () => {
    renderFields({ dedupe: { visualLevel: 'none', voiceover: 'off' } });

    expect(screen.queryByText(/提交只使用已转写素材/)).not.toBeInTheDocument();
  });

  it('框架上下文提示带「这份配方」', () => {
    renderFields({
      dedupe: { visualLevel: 'none', voiceover: 'strict' },
      context: 'framework',
    });
    expect(screen.getByText(/这份配方：.*0\.80/)).toBeInTheDocument();
  });
});
