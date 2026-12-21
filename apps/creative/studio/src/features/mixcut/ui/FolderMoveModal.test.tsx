import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { FolderMoveModal } from './FolderMoveModal';

const FOLDERS: MixcutFolderOut[] = [
  { id: 'f_root', productId: 'p1', parentId: '', name: '根', sortOrder: 1, assetCount: 0 },
  { id: 'f_child', productId: 'p1', parentId: 'f_root', name: '子', sortOrder: 1, assetCount: 0 },
];

describe('目录移动 · 默认落点与打开重置', () => {
  it('默认选中当前父级，根目录不是可误点的默认目标', () => {
    render(
      <FolderMoveModal folder={FOLDERS[1]} folders={FOLDERS} onClose={vi.fn()} onMove={vi.fn()} />,
    );

    // 当前父级行会带“当前位置”标记，用前缀匹配避开这段附加文案。
    expect(screen.getByRole('button', { name: /^根/ })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /产品根目录/ })).toHaveAttribute(
      'aria-pressed',
      'false',
    );
    expect(screen.getByRole('button', { name: '移动到此处' })).toBeDisabled();
  });

  it('换一个目录打开时重置目标，不沿用上一轮选择', () => {
    const { rerender } = render(
      <FolderMoveModal folder={FOLDERS[1]} folders={FOLDERS} onClose={vi.fn()} onMove={vi.fn()} />,
    );

    rerender(
      <FolderMoveModal
        folder={{ ...FOLDERS[1], id: 'f_other', parentId: '' }}
        folders={FOLDERS}
        onClose={vi.fn()}
        onMove={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: /产品根目录/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });
});