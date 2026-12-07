import type { ConfigItemOut } from '@/shared/api/schema';

/**
 * 密钥的「原值」视为空：掩码在 placeholder 里，不是输入框的值，输入才算改。
 */
export function baselineValue(item: ConfigItemOut): string {
  return item.secret ? '' : (item.value ?? '');
}

/**
 * 哪些字段算「有改动」。
 *
 * 只有**回填过**的字段才算改动：回填发生在 effect 里（晚一帧），那之前 drafts
 * 里还没有这些键。把「还没回填」当成「用户清空了」有两个后果：
 *
 * 1. 保存按钮提前亮起，用户以为有东西要存；
 * 2. 此刻点保存会把整批非密钥项按空串提交 —— 其中只要有当前有值的必填白名单，
 *    后端校验就过不了，整笔保存被拒（400），一行都不会写；只有在必填白名单
 *    本就未配置时，非必填项的空串才会走「删行回落默认」。
 *
 * 两种后果都不是「保存用户改的东西」，所以要把「还没回填」排除在改动之外。
 *
 * 密钥项的原值本就为空串，用户输入即改动，所以照样算。
 */
export function changedFields(
  drafts: Record<string, string>,
  items: ConfigItemOut[],
): ConfigItemOut[] {
  return items.filter(
    (item) =>
      Object.hasOwn(drafts, item.key) && drafts[item.key] !== baselineValue(item),
  );
}
