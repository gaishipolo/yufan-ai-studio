import { formatCny } from '@/shared/lib/format';
import type { TaskCost } from './types';

/**
 * 花费的三种说法，共用一套判定：
 *
 * - 卡片一行（`costLabel` / `costTitle`）：位置小，能省的字全省；
 * - 详情一栏（`detailCostLabel`）：一句话说得清状态与退款。
 *
 * 两个弹窗、两种卡片读同一份函数：以前这类「同一件事的两种写法」各写一份，
 * 改一处口径就得在两个文件里找（CODE_STYLE 3.4）。
 *
 * 五条判定对所有调用方都一样：
 *   - `free` 是「免费队列」，一个金额都不摆（即便 `amountFen` 是 0，退款额也不摆）；
 *     供应商上报 0 元是另一回事：`settled` + `¥0.00`，照常显示金额；
 *   - `settled` 有金额才说实付 / 折算，金额缺失退化成未知；
 *   - `estimate` 只是预估，卡片上不占文字，详情里写明「未结算」；
 *   - `unknown` 是「没有计费数据」，写占位符，不编造 ¥0；
 *   - 有退款时追加「已退款 ¥x」——退的是已花的钱，不是新的一笔账。
 */

/** 卡片上那一行：`实付 ¥12.34` / `折算 ¥12.34` / `免费` / `—`；预估与无数据留空（高度仍占）。 */
export function costLabel(cost?: TaskCost): string {
  if (!cost) return '';
  switch (cost.state) {
    case 'free':
      return '免费';
    case 'settled':
      return cost.amountFen != null
        ? `${cost.converted ? '折算' : '实付'} ${formatCny(cost.amountFen)}`
        : '—';
    case 'estimate':
      return '';
    default:
      /* unknown，以及线上出现的没见过的状态：都按「不知道」显示，别猜 */
      return '—';
  }
}

/** 卡片那一行的悬浮说明：先看「免费不摆金额」，再谈退款额与「为什么这行没数字」。 */
export function costTitle(cost?: TaskCost): string | undefined {
  if (!cost) return undefined;
  /* free 先于退款判断：「免费」是对这张卡的整体约束，退过的钱也不该从 title 漏出来 */
  if (cost.state === 'free') return undefined;
  if ((cost.refundedFen ?? 0) > 0) return `已退款 ${formatCny(cost.refundedFen)}`;
  if (cost.state === 'estimate') return '预估（未结算）';
  const hasNumber = cost.state === 'settled' && cost.amountFen != null;
  return hasNumber ? undefined : '暂无花费数据';
}

/** 详情里的花费：`实付 ¥12.34` / `折算 ¥12.34` / `预估（未结算） ¥9.90` / `未知（—）` / `免费`。 */
export function detailCostLabel(cost?: TaskCost): string {
  /* 没有数据不是「空」，是「不知道」：与 unknown 用同一个词，别让读者去猜破折号 */
  if (!cost) return '未知（—）';
  const amount = cost.amountFen != null ? formatCny(cost.amountFen) : null;
  let label: string;
  switch (cost.state) {
    case 'free':
      /* 免费队列到此为止：退款是「退已花的钱」，免费队列没有可退的账 */
      return '免费';
    case 'settled':
      label = amount ? `${cost.converted ? '折算' : '实付'} ${amount}` : '未知（—）';
      break;
    case 'estimate':
      label = amount ? `预估（未结算） ${amount}` : '预估（未结算）';
      break;
    default:
      label = '未知（—）';
  }
  return (cost.refundedFen ?? 0) > 0
    ? `${label} · 已退款 ${formatCny(cost.refundedFen)}`
    : label;
}
