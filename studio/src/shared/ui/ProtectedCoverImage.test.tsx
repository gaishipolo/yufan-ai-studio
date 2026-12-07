import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/shared/api/http';
import { ProtectedCoverImage } from './ProtectedCoverImage';

vi.mock('@/shared/api/http', () => ({ api: { get: vi.fn() } }));

const getMock = vi.mocked(api.get);

describe('ProtectedCoverImage', () => {
  beforeEach(() => {
    getMock.mockReset();
    Object.assign(URL, {
      createObjectURL: vi.fn(() => 'blob:protected-cover'),
      revokeObjectURL: vi.fn(),
    });
  });

  it('接口封面先带鉴权取字节，再交给 img', async () => {
    getMock.mockResolvedValue(new Blob(['jpeg'], { type: 'image/jpeg' }));

    render(
      <ProtectedCoverImage
        src="/api/v1/library/assets/a1/thumbnail"
        seed="a1"
        alt="素材封面"
      />,
    );

    const img = await screen.findByRole('img', { name: '素材封面' });
    await waitFor(() => expect(img).toHaveAttribute('src', 'blob:protected-cover'));
    expect(getMock).toHaveBeenCalledWith(
      '/library/assets/a1/thumbnail',
      undefined,
      expect.objectContaining({ responseType: 'blob' }),
    );
  });

  it('预签名 / 外部地址直接使用，不发鉴权请求', () => {
    render(
      <ProtectedCoverImage
        src="https://cdn.example.com/cover.jpg"
        seed="a2"
        alt="外部封面"
      />,
    );

    expect(screen.getByRole('img', { name: '外部封面' })).toHaveAttribute(
      'src',
      'https://cdn.example.com/cover.jpg',
    );
    expect(getMock).not.toHaveBeenCalled();
  });
});