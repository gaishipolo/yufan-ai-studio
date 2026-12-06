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
 * 2. 此刻点保存会把整批字段按空串提交 —— 后端对非必填的非密钥项按「删行回落
 *    默认」处理，等于把用户没动过的配置清掉。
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
