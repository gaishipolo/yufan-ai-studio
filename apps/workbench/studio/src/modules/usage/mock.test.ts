import '@app/mocks-register';
import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { describe, expect, it } from 'vitest';
import { mockAdapter } from '@/mocks/adapter';
import type { ApiResponse } from '@/shared/api/types';
import type { Page, UsageRecordOut } from '@/shared/api/schema';

/**
 * 用量看板 mock 的记录花费。
 *
 * 断言的是**演示数据里必须存在什么**，不是某一条种子的金额：明细的「金额」列
 * 有两种特殊写法（有退款要标注、免费队列不摆金额），mock 里一条都不出现的话，
 * 这两条路径在 mock 模式下永远看不到，回归只能靠人肉编数据。
 *
 * 用宽区间 + 大页取数：种子日期是「距今几分钟」，不写死 today 才能稳定取全。
 */
async function fetchRecords(): Promise<UsageRecordOut[]> {
  const config = {
    url: '/usage/records',
    method: 'GET',
    params: { start: '2019-01-01', end: '2030-12-31', page: 1, pageSize: 100 },
    headers: new AxiosHeaders(),
  } as unknown as InternalAxiosRequestConfig;

  const response = await mockAdapter(config);
  const body = response.data as ApiResponse<Page<UsageRecordOut>> & {
    data: Page<UsageRecordOut>;
  };
  return body.data.items;
}

describe('用量看板 mock · 记录花费', () => {
  it('有已结算且带退款的记录，净额与退款额都给出', async () => {
    const items = await fetchRecords();
    const refunded = items.filter((item) => (item.cost.refundedFen ?? 0) > 0);

    expect(refunded.length).toBeGreaterThan(0);
    for (const item of refunded) {
      /* 退款只发生在已结算的账上，而且净额是正数（毛额 − 退款）——
         净额为 null / 0 却带着退款额，读者没法把两行数字对上。 */
      expect(item.cost.state).toBe('settled');
      expect(item.cost.amountFen ?? 0).toBeGreaterThan(0);
    }
  });

  it('有免费队列的记录：金额 0、没有退款', async () => {
    const items = await fetchRecords();
    const free = items.filter((item) => item.cost.state === 'free');

    expect(free.length).toBeGreaterThan(0);
    for (const item of free) {
      expect(item.cost.amountFen).toBe(0);
      expect(item.cost.refundedFen ?? 0).toBe(0);
    }
  });
});
