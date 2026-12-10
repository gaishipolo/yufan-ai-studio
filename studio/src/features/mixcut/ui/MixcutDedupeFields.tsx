import type { MixcutDedupe } from '@/shared/api/schema';
import { Segmented, Switch, type SegmentedOption } from '@/shared/ui';

type Overlap = NonNullable<MixcutDedupe['overlap']>;

const OPTIONS: SegmentedOption<Overlap>[] = [
  { value: 'none', label: '不去重' },
  { value: 'weakest', label: '最弱 50%' },
  { value: 'weak', label: '弱 40%' },
  { value: 'mid', label: '中 30%' },
  { value: 'strong', label: '强 20%' },
  { value: 'strongest', label: '最强 10%' },
];

/**
 * 素材重合率（A）：同一工单里新成片与已生成成片的源区间重合上限。
 *
 * 这是**策略**输入，不是数值上限，所以不塞进 `MixcutLimitFields`。档位文案
 * 直接写出允许的百分比；`none` 时后端不检查，旧配置缺字段也按 `none` 渲染。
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
  const voiceover = dedupe?.voiceover ?? false;
  const showCapHint = overlap !== 'none' && assetMaxUsesPerOrder <= 1;
  const capHint =
    context === 'framework'
      ? '这份配方里同一素材最多用 1 次，重合率限制不会生效；调到 2 次以上才会生效'
      : '同一素材全单最多用 1 次，重合率限制不会生效；调到 2 次以上才会生效';
  const visualHint =
    context === 'framework'
      ? '这份配方：放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%；重试不换参数。'
      : '放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%；重试不换参数。';
  const voiceoverHint =
    context === 'framework'
      ? '这份配方：提交只使用已转写素材；首次使用需先准备口播转写。'
      : '提交只使用已转写素材；首次使用需先准备口播转写。';

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-16 shrink-0 text-ink-soft">素材去重</span>
        <Segmented<Overlap>
          aria-label="素材重合率档位"
          options={OPTIONS}
          value={overlap}
          onChange={(next) => onChange({ ...dedupe, overlap: next })}
        />
      </div>
      {/* 高度常驻：档位/次数切换只改这一行文字，不推动下方表单。 */}
      <p role="status" className="min-h-10 text-meta leading-5 text-ink-mute">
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
      <p className="min-h-10 text-meta leading-5 text-ink-mute">
        {visual ? visualHint : ''}
      </p>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Switch
          checked={voiceover}
          onChange={(checked) => onChange({ ...dedupe, voiceover: checked })}
        >
          口播去重（同一句只说一次）
        </Switch>
      </div>
      <p className="min-h-10 text-meta leading-5 text-ink-mute">
        {voiceover ? voiceoverHint : ''}
      </p>
    </div>
  );
}