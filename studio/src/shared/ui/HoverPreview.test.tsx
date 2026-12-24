import { act, render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { HoverPreview } from './HoverPreview';

const POINTER = { x: 120, y: 120 };

describe('HoverPreview', () => {
  const play = vi.fn();
  const pause = vi.fn();

  beforeEach(() => {
    play.mockReset().mockResolvedValue(undefined);
    pause.mockReset();
    Object.defineProperty(window.HTMLMediaElement.prototype, 'play', {
      configurable: true,
      writable: true,
      value: play,
    });
    Object.defineProperty(window.HTMLMediaElement.prototype, 'pause', {
      configurable: true,
      writable: true,
      value: pause,
    });
  });

  it('没有 src 或 pointer 时不渲染浮层', () => {
    render(<HoverPreview src="" pointer={POINTER} />);
    expect(document.querySelector('img')).not.toBeInTheDocument();
    const { unmount } = render(<HoverPreview src="poster.jpg" pointer={null} />);
    unmount();
    expect(document.querySelector('img')).not.toBeInTheDocument();
  });

  it('默认只显示大图', () => {
    render(<HoverPreview src="poster.jpg" name="镜头 1" pointer={POINTER} />);
    const img = document.querySelector('img');
    expect(img).toBeInTheDocument();
    expect(img?.getAttribute('src')).toBe('poster.jpg');
    expect(document.querySelector('video')).not.toBeInTheDocument();
  });

  it('传入 video 时静音自动播放镜头，并在结束点回到起点循环', () => {
    render(
      <HoverPreview
        src="poster.jpg"
        name="镜头 2"
        pointer={POINTER}
        width={720}
        height={1280}
        boxWidth={360}
        video={{ src: 'https://example.test/v.mp4', startSec: 2.5, endSec: 5 }}
      />,
    );
    const video = document.querySelector('video');
    expect(video).toBeInTheDocument();
    expect(video?.getAttribute('poster')).toBe('poster.jpg');
    expect(video?.muted).toBe(true);
    expect(video?.autoplay).toBe(true);
    expect(document.querySelector('img')).not.toBeInTheDocument();

    let current = 0;
    Object.defineProperty(video!, 'currentTime', {
      configurable: true,
      get: () => current,
      set: (value: number) => {
        current = value;
      },
    });
    Object.defineProperty(video!, 'readyState', { configurable: true, value: 1 });
    act(() => {
      video!.dispatchEvent(new Event('loadedmetadata'));
    });
    expect(current).toBe(2.5);
    expect(play).toHaveBeenCalledTimes(1);

    current = 4.99;
    act(() => {
      video!.dispatchEvent(new Event('timeupdate'));
    });
    expect(current).toBe(2.5);
    expect(play).toHaveBeenCalledTimes(2);

    current = 3.2;
    act(() => {
      video!.dispatchEvent(new Event('timeupdate'));
    });
    expect(current).toBe(3.2);
    expect(play).toHaveBeenCalledTimes(2);
  });
});
