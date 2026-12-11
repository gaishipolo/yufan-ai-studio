import { formatCny } from '@/shared/lib/format';
import type { TaskCost } from './types';

/**
 * 花费的三种说法，共用一套判定：
 *
 * - 卡片一行（`costHeadline` / `costTitle`）：位置小，能省的字全省；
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

/**
 * 卡片上那一行的两段：**口径词**与**金额**。
 *
 * 为什么拆成两段而不是一个字符串：口径词是字（「花费」），金额是**数据**
 * （`¥12.34`）。等宽字只给数据用（CODE_STYLE 3.10），混在一段字符串里就
 * 没法只给金额上等宽体。
 *
 * 「花费」只在真有金额时出现：免费是「免费」，不知道是「—」，
 * 都套上「花费」会变成「花费 免费」「花费 —」。
 */
export interface CostHeadline {
  /** 口径词：「花费」/「免费」/空串 */
  label: string;
  /** 金额（含 ¥）或占位符「—」；空串 = 这一行没有可显示的量 */
  amount: string;
  /** 金额是不是真数字：占位符是「不知道」，不该跟真金额一样重 */
  isValue: boolean;
  /**
   * 金额的补充说明（「积分折算」）；由调用方决定是否展示。
   *
   * 任务中心卡片当前只摆金额、不展示这个后缀；未来其他调用方仍可按需展示。
   * 若展示，必须放在卡面上而不是只放进 `title`：整卡那块「查看任务」的按钮
   * （`z-media`）盖在文字块上面，悬停说明很难触发。
   */
  note: string;
}

export interface CostHeadlineOptions {
  /** 默认 true；任务中心传 false，只显示金额本身。 */
  showConversionNote?: boolean;
}

/** 卡片上那一行：`花费 ¥12.34` / `免费` / `—`；预估与无数据留空（高度仍占）。 */
export function costHeadline(
  cost?: TaskCost,
  { showConversionNote = true }: CostHeadlineOptions = {},
): CostHeadline {
  if (!cost) return { label: '', amount: '', isValue: false, note: '' };
  switch (cost.state) {
    case 'free':
      return { label: '免费', amount: '', isValue: false, note: '' };
    case 'settled':
      return cost.amountFen != null
        ? {
            label: '花费',
            amount: formatCny(cost.amountFen),
            isValue: true,
            /* 积分折算来的金额有误差；任务中心按产品要求隐藏后缀，只保留金额 */
            note: showConversionNote && cost.converted ? '积分折算' : '',
          }
        : { label: '', amount: '—', isValue: false, note: '' };
    case 'estimate':
      return { label: '', amount: '', isValue: false, note: '' };
    default:
      /* unknown，以及线上出现的没见过的状态：都按「不知道」显示，别猜 */
      return { label: '', amount: '—', isValue: false, note: '' };
  }
}

/** 卡片那一行的悬浮说明：先看「免费不摆金额」，再谈折算、退款与「为什么这行没数字」。 */
export function costTitle(cost?: TaskCost): string | undefined {
  if (!cost) return undefined;
  /* free 先于退款判断：「免费」是对这张卡的整体约束，退过的钱也不该从 title 漏出来 */
  if (cost.state === 'free') return undefined;
  /* 「积分折算」不进入 title；任务中心也不在卡面展示这个后缀。 */
  if ((cost.refundedFen ?? 0) > 0) return `已退款 ${formatCny(cost.refundedFen)}`;
  if (cost.state === 'estimate') return '预估（未结算）';
  const hasNumber = cost.state === 'settled' && cost.amountFen != null;
  return hasNumber ? undefined : '暂无花费数据';
}

export interface DetailCostLabelOptions {
  /** 默认 true；任务中心详情传 false，只输出金额。 */
  showConversionNote?: boolean;
}

/** 详情里的花费：`实付 ¥12.34` / `折算 ¥12.34` / `预估（未结算） ¥9.90` / `未知（—）` / `免费`。 */
export function detailCostLabel(
  cost?: TaskCost,
  { showConversionNote = true }: DetailCostLabelOptions = {},
): string {
  /* 没有数据不是「空」，是「不知道」：与 unknown 用同一个词，别让读者去猜破折号 */
  if (!cost) return '未知（—）';
  const amount = cost.amountFen != null ? formatCny(cost.amountFen) : null;
  let label: string;
  switch (cost.state) {
    case 'free':
      /* 免费队列到此为止：退款是「退已花的钱」，免费队列没有可退的账 */
      return '免费';
    case 'settled':
      if (!amount) label = '未知（—）';
      else if (!cost.converted) label = `实付 ${amount}`;
      else label = showConversionNote ? `折算 ${amount}` : amount;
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
