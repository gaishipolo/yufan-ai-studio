import type { MixcutFrameworkLimits } from '@/shared/api/schema';
import { clampWholeNumber } from '../model/number';

/**
 * 工单的两个上限输入：成片时长上限、同一素材最多用。
 *
 * 成片上限的输入上界只接受预估响应的**运维全局**值 `globalCutMaxDurationSec`：
 * 预估同时回传生效值 `cutMaxDurationSec = min(本单 override, 全局)`，拿生效值
 * 当上界会形成单向棘轮（先填 60 后上界变 60，再也填不到 80）。预估失败或全局
 * 值缺失时传 `null`，只夹下界并显示中性文案。
 */
export function MixcutLimitFields({
  limits,
  globalCutMaxDurationSec,
  context = 'order',
  onChange,
}: {
  limits?: MixcutFrameworkLimits;
  /** 只接受预估响应的运维全局值；预估失败/缺失时传 null */
  globalCutMaxDurationSec: number | null;
  /** 只切换提示名词：工单「这一单」/ 框架配方「这份配方」；数值与夹紧不变 */
  context?: 'order' | 'framework';
  onChange: (next: MixcutFrameworkLimits) => void;
}) {
  const cutMaxInputMax =
    globalCutMaxDurationSec === null
      ? null
      : Math.max(1, Math.floor(globalCutMaxDurationSec));
  const orderCutMaxDurationSec = limits?.cutMaxDurationSec ?? null;
  const owner = context === 'framework' ? '这份配方' : '这一单';

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs">
        <label className="flex items-center gap-2 text-ink-soft">
          <span className="w-16 shrink-0">成片上限</span>
          <input
            type="number"
            min={1}
            max={cutMaxInputMax ?? undefined}
            placeholder={cutMaxInputMax ? String(cutMaxInputMax) : ''}
            aria-label="单条成片时长上限（秒）"
            value={orderCutMaxDurationSec ?? ''}
            onChange={(event) => {
              const raw = event.target.value;
              onChange({
                ...limits,
                // 留空 = 继承运维全局；填了就是这一单的上限（不超过生效的全局上限）
                cutMaxDurationSec:
                  raw === '' ? undefined : clampWholeNumber(raw, 1, cutMaxInputMax),
              });
            }}
            className="focus-ring h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs"
          />
          {/* 窄屏预留最高一档提示高度（3 行），避免预估状态切换时换行数变化推动下方内容 */}
          <span className="flex min-h-14 items-center text-ink-mute min-[800px]:min-h-0">
            {orderCutMaxDurationSec === null
              ? cutMaxInputMax
                ? `秒（留空继承全局 ${cutMaxInputMax} 秒；本次不超过该值）`
                : '秒（暂时拿不到全局上限；留空继承，预估成功后再核对）'
              : cutMaxInputMax
                ? `秒（${owner}的上限；当前全局上限 ${cutMaxInputMax} 秒）`
                : `秒（${owner}的上限；暂时拿不到全局上限）`}
          </span>
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-[5.5rem] shrink-0 whitespace-nowrap text-ink-soft">同一素材最多用</span>
        <input
          type="number"
          min={0}
          max={50}
          aria-label="同一素材全单最多使用次数"
          value={limits?.assetMaxUsesPerOrder ?? 0}
          onChange={(event) =>
            onChange({
              ...limits,
              assetMaxUsesPerOrder: clampWholeNumber(event.target.value, 0, 50),
            })
          }
          className="focus-ring h-8 w-16 rounded-md border border-line bg-panel px-2 text-xs"
        />
        <span className="text-ink-mute">
          {(limits?.assetMaxUsesPerOrder ?? 0) <= 0 ? '次（0 = 不限）' : '次（整张工单）'}
        </span>
      </div>
    </>
  );
}