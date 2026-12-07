import { describe, expect, it } from 'vitest';
import type { ConfigItemOut } from '@/shared/api/schema';
import { baselineValue, changedFields } from './draft';

const item = (over: Partial<ConfigItemOut> = {}): ConfigItemOut => ({
  key: 'K',
  label: '标签',
  group: '分组',
  secret: false,
  value: '原值',
  ...over,
});

describe('changedFields · 只有回填过的字段才算改动', () => {
  it('回填前（drafts 里没有这个键）不算改动', () => {
    // 回填发生在 effect 里，晚一帧；那之前 drafts 还是空的。
    // 把「还没回填」当成「用户清空了」会让保存按钮提前亮起，
    // 而点下去会把整批字段按空串提交 —— 后端按「删行回落默认」处理，
    // 等于把用户没动过的配置清掉。
    expect(changedFields({}, [item()])).toEqual([]);
    expect(changedFields({}, [item({ key: 'A' }), item({ key: 'B' })])).toEqual([]);
  });

  it('回填后、值与原值相同，不算改动', () => {
    expect(changedFields({ K: '原值' }, [item()])).toEqual([]);
  });

  it('回填后、值与原值不同，算改动', () => {
    const changed = changedFields({ K: '新值' }, [item()]);
    expect(changed.map((entry) => entry.key)).toEqual(['K']);
  });

  it('只挑出真正改了的那些字段，其余不动', () => {
    const items = [item({ key: 'A' }), item({ key: 'B' }), item({ key: 'C' })];
    const changed = changedFields({ A: '原值', B: '改过的', C: '原值' }, items);
    expect(changed.map((entry) => entry.key)).toEqual(['B']);
  });

  it('密钥的原值视为空串：输入即改动，留空不算', () => {
    const secret = item({ key: 'S', secret: true, value: '' });
    expect(baselineValue(secret)).toBe('');
    expect(changedFields({ S: '' }, [secret])).toEqual([]);
    expect(changedFields({ S: '新密钥' }, [secret]).map((entry) => entry.key)).toEqual(['S']);
  });
});
