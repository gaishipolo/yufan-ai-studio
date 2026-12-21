import { describe, expect, it } from 'vitest';
import type { MixcutOrderConfig } from '@/shared/api/schema';
import { voiceoverPoolSignature } from './voiceover';

const BASE: Pick<MixcutOrderConfig, 'segments' | 'subtitle'> = {
  segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [], folderIds: [] }],
};

describe('voiceoverPoolSignature', () => {
  it('subtitle.mode 在 auto 与缺省之间变化时签名不同', () => {
    const none = voiceoverPoolSignature('prod_1', null, BASE);
    const auto = voiceoverPoolSignature('prod_1', null, {
      ...BASE,
      subtitle: { mode: 'auto' },
    });

    expect(auto).not.toBe(none);
  });

  it('manual 与缺省（旧人工字幕不开自动字幕）签名相同', () => {
    const none = voiceoverPoolSignature('prod_1', null, BASE);
    const manual = voiceoverPoolSignature('prod_1', null, {
      ...BASE,
      subtitle: { mode: 'manual', format: 'text', content: '第一行', name: 'a.txt' },
    });

    expect(manual).toBe(none);
  });
});
