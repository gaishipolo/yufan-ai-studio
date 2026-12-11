import type { MixcutDedupe } from '@/shared/api/schema';
import { Segmented, Switch, type SegmentedOption } from '@/shared/ui';
import { type VoiceoverMode } from '../model/voiceover';

type Overlap = NonNullable<MixcutDedupe['overlap']>;

const OPTIONS: SegmentedOption<Overlap>[] = [
  { value: 'none', label: '不去重' },
  { value: 'weakest', label: '最弱 50%' },
  { value: 'weak', label: '弱 40%' },
  { value: 'mid', label: '中 30%' },
  { value: 'strong', label: '强 20%' },
  { value: 'strongest', label: '最强 10%' },
];

const VOICEOVER_OPTIONS: SegmentedOption<VoiceoverMode>[] = [
  { value: 'off', label: '关闭' },
  { value: 'standard', label: '标准' },
  { value: 'strict', label: '严格' },
];

/**
 * 素材去重（A/B/C）：重合率档位、画面扰动开关与口播去重三档。
 *
 * A 是**策略**输入，不是数值上限，所以不塞进 `MixcutLimitFields`。档位文案
 * 直接写出允许的百分比；`none` 时后端不检查，旧配置缺字段也按 `none` 渲染。
 * 口播去重三档（ADR-0010）默认 `off`；工单/草稿/框架三个入口共用本组件。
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
  const overlap = dedupe?.overlap ?? 'none';
  const visual = dedupe?.visual ?? false;
  const voiceover = dedupe?.voiceover ?? 'off';
  const showCapHint = overlap !== 'none' && assetMaxUsesPerOrder <= 1;
  const capHint =
    context === 'framework'
      ? '这份配方里同一素材最多用 1 次，重合率限制不会生效；调到 2 次以上才会生效'
      : '同一素材全单最多用 1 次，重合率限制不会生效；调到 2 次以上才会生效';
  const visualHint =
    context === 'framework'
      ? '这份配方：放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%；重试不换参数。'
      : '放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%；重试不换参数。';
  const voiceoverPrefix = context === 'framework' ? '这份配方：' : '';
  const voiceoverHint =
    voiceover === 'standard'
      ? `${voiceoverPrefix}标准：单句或相邻 2 句相似度 ≥0.85、至少 6 字；提交只使用已转写素材，首次使用需先准备口播转写。`
      : voiceover === 'strict'
        ? `${voiceoverPrefix}严格：相似度 ≥0.80、至少 5 字；更容易判重，短句误报可能增加；提交只使用已转写素材。`
        : '';

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-16 shrink-0 text-ink-soft">素材去重</span>
        <div
          data-testid="overlap-segmented-scroll"
          className="min-w-0 max-w-full overflow-x-auto"
        >
          <Segmented<Overlap>
            aria-label="素材重合率档位"
            options={OPTIONS}
            value={overlap}
            onChange={(next) => onChange({ ...dedupe, overlap: next })}
          />
        </div>
      </div>
      {/* 高度常驻：档位/次数切换只改这一行文字，不推动下方表单。 */}
      <p role="status" className="h-10 min-h-10 overflow-auto text-meta leading-5 text-ink-mute">
        {showCapHint ? capHint : ''}
      </p>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Switch
          checked={visual}
          onChange={(checked) => onChange({ ...dedupe, visual: checked })}
        >
          画面扰动（每条随机）
        </Switch>
      </div>
      {/* 关闭时同样预留高度：开关切换不推动下方表单。 */}
      <p className="h-10 min-h-10 overflow-auto text-meta leading-5 text-ink-mute">
        {visual ? visualHint : ''}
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