import type { MixcutDedupe } from '@/shared/api/schema';
import { Segmented, type SegmentedOption } from '@/shared/ui';
import { visualLevelOf } from '../model/defaults';
import { type VoiceoverMode } from '../model/voiceover';

type VisualLevel = NonNullable<MixcutDedupe['visualLevel']>;

const LEVELS: SegmentedOption<VisualLevel>[] = [
  { value: 'none', label: '无' },
  { value: 'weakest', label: '最弱' },
  { value: 'weak', label: '弱' },
  { value: 'mid', label: '中' },
  { value: 'strong', label: '强' },
  { value: 'strongest', label: '最强' },
];

const LEVEL_HINTS: Record<VisualLevel, string> = {
  none: '无：不放大、不旋转、不调色、不改变速度。',
  weakest: '最弱：按最强档的 20% 幅度随机，效果更轻微。',
  weak: '弱：按最强档的 40% 幅度随机。',
  mid: '中：按最强档的 60% 幅度随机。',
  strong: '强：按最强档的 80% 幅度随机。',
  strongest: '最强：放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%；重试不换参数。',
};

const VOICEOVER_OPTIONS: SegmentedOption<VoiceoverMode>[] = [
  { value: 'off', label: '关闭' },
  { value: 'standard', label: '标准' },
  { value: 'strict', label: '严格' },
];

/**
 * 素材去重：视觉扰动六档 + 组合唯一/次数提示 + 口播去重。
 *
 * 六档是**强度**（对最强档幅度按 20/40/60/80/100% 缩放），不是“允许重复的百分比”。
 * `none` 时后端不生成 effects、也不加倍速。旧订单只有 `visual` 布尔：true→最强、
 * false/缺省→无（`visualLevelOf`）；新保存写 `visualLevel` 并把旧 `visual`/`overlap`
 * 清零，避免旧后端按“缺省 + visual=true”误读成全强度。
 * 工单/草稿/框架三个入口共用本组件；提示区高度常驻，切档不推动下方表单。
 */
export function MixcutDedupeFields({
  dedupe,
  assetMaxUsesPerOrder,
  context,
  onChange,
}: {
  dedupe?: MixcutDedupe;
  assetMaxUsesPerOrder: number;
  context: 'order' | 'framework';
  onChange: (next: MixcutDedupe) => void;
}) {
  const level = visualLevelOf(dedupe);
  const voiceover = dedupe?.voiceover ?? 'off';
  const prefix = context === 'framework' ? '这份配方：' : '';
  const capHint =
    assetMaxUsesPerOrder <= 0
      ? '同一素材使用次数：不限（默认按段轮换，优先用没用过的素材）。'
      : context === 'framework'
        ? `同一素材最多用 ${assetMaxUsesPerOrder} 次。`
        : `同一素材全单最多用 ${assetMaxUsesPerOrder} 次。`;
  const comboHint = `${prefix}同一工单内两条成片的素材集合不能相同；${capHint}`;
  const voiceoverPrefix = context === 'framework' ? '这份配方：' : '';
  const voiceoverHint =
    voiceover === 'standard'
      ? `${voiceoverPrefix}标准：单句或相邻 2 句相似度 ≥0.85、至少 6 字；提交只使用已转写素材，首次使用会自动转写语音。`
      : voiceover === 'strict'
        ? `${voiceoverPrefix}严格：相似度 ≥0.80、至少 5 字；更容易判重，短句误报可能增加；提交只使用已转写素材。`
        : '';

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-16 shrink-0 text-ink-soft">素材去重</span>
        <div
          data-testid="visual-level-segmented-scroll"
          className="min-w-0 max-w-full overflow-x-auto"
        >
          <Segmented<VisualLevel>
            aria-label="视觉扰动档位"
            options={LEVELS}
            value={level}
            onChange={(next) =>
              onChange({
                ...dedupe,
                visualLevel: next,
                visual: false,
                overlap: 'none',
              })
            }
          />
        </div>
      </div>
      {/* 高度常驻：切档只改这一行说明，不推动下方表单。 */}
      <p
        role="status"
        className="h-10 min-h-10 overflow-auto text-meta leading-5 text-ink-mute"
      >
        {`${prefix}${LEVEL_HINTS[level]}`}
      </p>
      {/* 组合唯一是硬规则（同单两条成片不能同一组素材）；次数说明随上限变化。 */}
      <p className="h-10 min-h-10 overflow-auto text-meta leading-5 text-ink-mute">
        {comboHint}
      </p>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-16 shrink-0 text-ink-soft">口播去重</span>
        <Segmented<VoiceoverMode>
          aria-label="口播去重档位"
          options={VOICEOVER_OPTIONS}
          value={voiceover}
          onChange={(next) => onChange({ ...dedupe, voiceover: next })}
        />
      </div>
      {/* 提示区同样常驻高度：切换档位不推动下方表单。 */}
      <p className="h-10 min-h-10 overflow-auto text-meta leading-5 text-ink-mute">
        {voiceoverHint}
      </p>
    </div>
  );
}
