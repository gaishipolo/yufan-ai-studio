import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutOrderConfig } from '@/shared/api/schema';
import { OrderMediaFields } from './CustomOrderPanel';

vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));

function configWith(subtitle?: MixcutOrderConfig['subtitle']): MixcutOrderConfig {
  return {
    schemaVersion: 2,
    segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
    limits: { assetMaxUsesPerOrder: 1 },
    ...(subtitle === undefined ? {} : { subtitle }),
  };
}

function Harness({
  initial,
  onPatch,
}: {
  initial: MixcutOrderConfig;
  onPatch: (patch: Partial<MixcutOrderConfig>) => void;
}) {
  const [config, setConfig] = useState(initial);
  return (
    <OrderMediaFields
      config={config}
      onChange={(patch) => {
        onPatch(patch);
        setConfig((current) => ({ ...current, ...patch }));
      }}
    />
  );
}

describe('OrderMediaFields · 字幕开关', () => {
  it('开关默认关；打开写 {mode:"auto"}，关闭写 null', () => {
    const onPatch = vi.fn();
    render(<Harness initial={configWith()} onPatch={onPatch} />);

    const toggle = screen.getByRole('checkbox', { name: '自动字幕（语音识别）' });
    expect(toggle).not.toBeChecked();
    expect(
      screen.getByText('字幕默认关闭；打开后自动识别素材语音并烧录。'),
    ).toBeInTheDocument();
    expect(document.querySelector('input[type="file"]')).toBeNull();

    fireEvent.click(toggle);
    expect(onPatch).toHaveBeenLastCalledWith({ subtitle: { mode: 'auto' } });
    expect(toggle).toBeChecked();

    fireEvent.click(toggle);
    expect(onPatch).toHaveBeenLastCalledWith({ subtitle: null });
    expect(toggle).not.toBeChecked();
  });

  it('旧人工字幕显示为可移除项且没有上传入口', () => {
    const onPatch = vi.fn();
    const content = '1\n00:00:00,000 --> 00:00:01,000\nx';
    render(
      <Harness
        initial={configWith({ format: 'srt', content, name: 'a.srt' })}
        onPatch={onPatch}
      />,
    );

    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(
      screen.getByText(`已有人工字幕：a.srt（SRT，${content.length} 字符）`),
    ).toBeInTheDocument();
    expect(
      screen.getByText('旧工单的人工字幕保留原样烧录；移除后可改为自动字幕。'),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '移除字幕' }));
    expect(onPatch).toHaveBeenLastCalledWith({ subtitle: null });
  });

  it('自动字幕显示提示且不出现上传入口', () => {
    render(
      <Harness initial={configWith({ mode: 'auto' })} onPatch={vi.fn()} />,
    );

    expect(screen.getByRole('checkbox', { name: '自动字幕（语音识别）' })).toBeChecked();
    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(screen.queryByRole('button', { name: '移除字幕' })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        '从素材音频识别语音并烧录；系统会自动转写语音，只从已转写素材出片。无音轨/静音段不出字幕。',
      ),
    ).toBeInTheDocument();
  });
});
