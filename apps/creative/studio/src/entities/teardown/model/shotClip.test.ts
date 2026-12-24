import { describe, expect, it } from 'vitest';
import {
  isConsecutiveShotSelection,
  normalizeShotSelection,
  shotClipFileName,
} from './shotClip';

describe('逐镜头下载辅助', () => {
  it('归并重复并升序', () => {
    expect(normalizeShotSelection([3, 1, 2, 1])).toEqual([1, 2, 3]);
  });

  it('只有连续两个以上镜头才能合并', () => {
    expect(isConsecutiveShotSelection([2, 3])).toBe(true);
    expect(isConsecutiveShotSelection([3, 1, 2])).toBe(true);
    expect(isConsecutiveShotSelection([2, 4])).toBe(false);
    expect(isConsecutiveShotSelection([2])).toBe(false);
    expect(isConsecutiveShotSelection([])).toBe(false);
  });

  it('文件名带标题与镜头编号，并去掉非法字符', () => {
    expect(shotClipFileName('测试/视频: 01', [2])).toBe('测试视频 01-镜头2.mp4');
    expect(shotClipFileName('测试视频', [3, 1, 2])).toBe('测试视频-镜头1-3.mp4');
    expect(shotClipFileName('   ', [1])).toBe('拆解视频-镜头1.mp4');
  });
});
