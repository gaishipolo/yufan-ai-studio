/** 资产库与混剪素材库共用的两级标签胶囊样式。 */
export const TAG_PILL =
  'inline-flex shrink-0 items-center gap-1 rounded-xs border px-2.5 py-[3px] text-body leading-4 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70';

export const TAG_IDLE =
  'border-line-soft bg-panel-soft text-ink-soft hover:border-primary-line hover:bg-primary-soft/60 hover:text-primary-deep';

// 选中态文字用 canvas 而不是白色：暗色主题下 primary 是浅米色，白字对比度不足；
// canvas 在亮色（奶油白）压在深石灰上、暗色（近黑）压在浅米上，两个主题都清晰。
export const TAG_ACTIVE = 'border-primary bg-primary text-canvas shadow-sm';

export const TAG_ROW_LABEL =
  'w-12 shrink-0 truncate text-body font-medium text-ink-mute';

export const TAG_SEARCH_INPUT =
  'h-[26px] w-[112px] shrink-0 rounded-md border border-line-soft bg-panel-soft px-2 text-body text-ink placeholder:text-ink-mute focus:border-primary-line focus:outline-none focus:ring-2 focus:ring-primary/70';