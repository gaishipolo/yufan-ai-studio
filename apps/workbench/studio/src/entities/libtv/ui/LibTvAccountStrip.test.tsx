import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { LibTvAccount, LibTvAccountItem } from '../model/types';
import { LibTvAccountStrips } from './LibTvAccountStrip';

function accountItem(account: string, usablePower: number, taskCanSubmit: number): LibTvAccountItem {
  return {
    account,
    asset: {
      usablePower,
      freeUsablePower: 0,
      usedPower: 0,
      totalPower: usablePower,
      taskCanSubmit,
      concurrent: 0,
      memberLevel: '至尊版VIP',
      expireDate: '',
    },
    freePower: 0,
    zeroPowerBenefits: [],
  };
}

describe('LibTvAccountStrips · 多账号额度条', () => {
  it('配置两个账号时逐个展示，并用地址区分是哪一号', () => {
    const free = accountItem('http://127.0.0.1:9411', 111220, 10);
    const credits = accountItem('http://127.0.0.1:9412', 500, 3);
    const data: LibTvAccount = { ...free, accounts: [free, credits] };
    const { container } = render(<LibTvAccountStrips account={data} />);

    const rows = container.querySelectorAll('[data-account]');
    expect(rows).toHaveLength(2);
    expect(screen.getByText('127.0.0.1:9411')).toBeInTheDocument();
    expect(screen.getByText('127.0.0.1:9412')).toBeInTheDocument();
    expect(rows[0].textContent).toContain('111,220');
    expect(rows[0].textContent).toContain('同时可提交上限 10 个');
    expect(rows[1].textContent).toContain('500');
    expect(rows[1].textContent).toContain('同时可提交上限 3 个');
  });

  it('旧接口只有单个账号（无 accounts）时保持一条', () => {
    const only = accountItem('http://127.0.0.1:9411', 111220, 10);
    const { container } = render(<LibTvAccountStrips account={only} />);
    const rows = container.querySelectorAll('[data-account]');
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain('LibTV · 至尊版VIP');
    expect(rows[0].textContent).toContain('111,220');
  });

  it('某个账号取不到额度时仍列出该账号并提示，不影响另一号', () => {
    const free = accountItem('http://127.0.0.1:9411', 111220, 10);
    const down: LibTvAccountItem = {
      account: 'http://127.0.0.1:9412',
      asset: null,
      freePower: 0,
      zeroPowerBenefits: [],
    };
    const data: LibTvAccount = { ...free, accounts: [free, down] };
    const { container } = render(<LibTvAccountStrips account={data} />);
    const rows = container.querySelectorAll('[data-account]');
    expect(rows).toHaveLength(2);
    expect(rows[1].textContent).toContain('127.0.0.1:9412');
    expect(rows[1].textContent).toContain('暂时取不到额度');
    expect(rows[0].textContent).toContain('111,220');
  });
});
