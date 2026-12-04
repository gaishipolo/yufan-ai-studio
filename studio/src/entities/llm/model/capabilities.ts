/**
 * 模型能力（text / image / video）的前端**唯一**口径：默认值、规范顺序、
 * 勾选切换与「最后一种不能取消」的锁定判据。
 *
 * 网关的 `/models` 只给 id、不给能力字段，所以能力只能由人手工勾选；
 * 服务端 `CAPABILITIES` 是同一组值，顺序即落盘/出参的规范顺序 ——
 * 改动时两边一起改。
 *
 * 页面（LLM 配置页）与将来的分类测试页共用这里，避免各自再抄一份顺序与默认值。
 */

/** 页面已知的能力：顺序即提交/出参的规范顺序 */
export const CAPABILITY_OPTIONS = [
  { value: 'text', label: '文本' },
  { value: 'image', label: '图片' },
  { value: 'video', label: '视频' },
] as const;

/** 页面已知能力值，按规范顺序 */
export const CAPABILITY_VALUES: readonly string[] = CAPABILITY_OPTIONS.map(
  (option) => option.value as string,
);

const CAPABILITY_LABELS = new Map<string, string>(
  CAPABILITY_OPTIONS.map((option) => [option.value as string, option.label]),
);

/** 页面是否认识这个能力值；不认识的（如后端未来新增的 `audio`）要原样保留 */
export function isKnownCapability(cap: string): boolean {
  return CAPABILITY_LABELS.has(cap);
}

/** 能力的中文标签；不认识的直接显示原值，不吞成「未知」 */
export function capabilityLabel(cap: string): string {
  return CAPABILITY_LABELS.get(cap) ?? cap;
}

/**
 * 旧配置没有 `capabilities`（或缺省成空数组 / 全是空白值）：按「只有文本」读，
 * 与服务端默认一致。
 */
export function capabilitiesOf(model: { capabilities?: string[] }): string[] {
  const caps = (model.capabilities ?? []).filter(
    (cap) => typeof cap === 'string' && cap.trim() !== '',
  );
  return caps.length > 0 ? caps : ['text'];
}

/**
 * 收敛成能提交的形状：去重、已知能力按规范顺序排在前面，页面不认识的值原样留在
 * 后面（不认识的标记看得见、能取消，不会被悄悄写回一条服务端必然拒绝的配置）。
 * 空数组回落 `text`：服务端拒绝空能力，这里兜最后一道。
 */
export function normalizeCapabilities(caps: string[]): string[] {
  const unique = [...new Set(caps)];
  const known = CAPABILITY_VALUES.filter((value) => unique.includes(value));
  const unknown = unique.filter((value) => !CAPABILITY_LABELS.has(value));
  return known.length + unknown.length > 0 ? [...known, ...unknown] : ['text'];
}

/** 勾上/取消一种能力，结果始终是规范形状（取消最后一种会回落到 `text`） */
export function toggleCapability(caps: string[], value: string): string[] {
  return normalizeCapabilities(
    caps.includes(value) ? caps.filter((cap) => cap !== value) : [...caps, value],
  );
}

/**
 * 这种能力能不能取消。
 *
 * 只有「仅剩的、页面认识的能力」才锁：服务端拒绝空能力，与其让用户取消完再吃一个
 * 400，不如当场挡住。**页面不认识的能力永远不锁** —— 它本身提交就会被服务端拒，
 * 用户唯一能做的就是取消它；把它锁死等于把用户困在一条无法修正的配置里。
 */
export function isCapabilityLocked(caps: string[], value: string): boolean {
  return caps.length === 1 && caps[0] === value && isKnownCapability(value);
}
