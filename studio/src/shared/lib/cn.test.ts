import { describe, expect, it } from 'vitest';
import { cn } from './cn';

describe('cn', () => {
  /* 自定义字号必须登记进 tailwind-merge：认不出来时 `text-num` 会被当成颜色类，
     后面的颜色把字号吃掉（CODE_STYLE 3.5.1 末尾那条约定）。 */
  it('自定义字号与颜色并存时，两边都留着', () => {
    expect(cn('text-num text-ink')).toBe('text-num text-ink');
    expect(cn('text-section text-ink')).toBe('text-section text-ink');
    expect(cn('text-body text-ink')).toBe('text-body text-ink');
  });

  it('同组里后写的覆盖先写的', () => {
    expect(cn('text-num text-body')).toBe('text-body');
    expect(cn('text-ink text-brand')).toBe('text-brand');
  });
});
