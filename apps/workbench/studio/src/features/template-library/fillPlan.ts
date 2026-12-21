/**
 * 模板库右栏的「填写计划」。
 *
 * 页面只做三件事：取数据、把交互写回 state、按 plan 渲染。**所有**
 * 「哪些槽位要出现 / 每格最少几张 / 这一格说的是素材还是文案 /
 * 还缺什么 / 真正提交什么 / 确认框写哪几行」都在这里算一次。
 *
 * 以前这些派生值散在 `SpecLibrary` 的 14 个 state 之间，各自 `useMemo`
 * 或直接重算；同一个判据在不同位置各写一遍，改一处就会漂移（例如
 * 「改成文案的格子不提交素材」在缺料判定和提交 payload 里各有一份）。
 *
 * 纯函数：不碰 React、不发请求、不弹 toast。动作（点包、挑素材）只回传
 * 结果，由页面决定怎么落 state。
 */
import type {
  SpecCompileIn,
  SpecSlotIn,
  SpecSlotOut,
  SpecVersionOut,
} from '@/shared/api/schema';
import type { RefChip } from '@app/features/template-specs/specDraft';
import {
  effectiveModelIds,
  hasSingleSlotRef,
  referenceChipsOf,
} from '@app/features/template-specs/specDraft';
import { groupLabels } from '@app/entities/template-spec/model/slotGroups';
import type { ConfirmSlotLine } from './generateConfirm';
import {
  DEFAULT_RANDOMNESS,
  hasRewritableSlots,
  isOptionalSlot,
  mergeSlotValues,
  resolveRandomness,
  suppressedSlotKeys,
  visibleSlots,
  type ManualSlotValues,
  type RandomnessMode,
  type SlotFillMode,
} from './randomness';
import { hasFallbackSlotRef, requiredSlotCount } from './slotIndexRefs';

export interface FillPlanInput {
  version: SpecVersionOut | null | undefined;
  /** 使用者选的档位（state）；`plan.mode` 是实际生效的档位。 */
  mode: RandomnessMode;
  values: ManualSlotValues;
  slotModes: Record<string, SlotFillMode>;
  slotTexts: Record<string, string>;
  /** 帧槽 key → 选中的候选帧 id（模板库帧替换面板回填/选择）。 */
  frameSelections?: Record<string, string>;
}

export interface FillPlan {
  version: SpecVersionOut | undefined;
  /** 实际生效的档位：随机档在无可改写槽位时退回均衡，自定义档在无可选槽位时退回均衡。 */
  mode: RandomnessMode;
  randomAvailable: boolean;
  customAvailable: boolean;
  prompt: string;
  /** 版本里的全部槽位（含固定槽位）。 */
  slots: SpecSlotOut[];
  /** 这一档下右栏要显示的槽位，顺序与版本一致。 */
  fillSlots: SpecSlotOut[];
  /** 这一档下不该传素材的槽位（随机/均衡档让给文案；被提示词钉住的除外）。 */
  suppressedKeys: string[];
  /** 真的在改文案的格子（state 是 text 且这一格当前确实能改）。 */
  textModeKeys: string[];
  /** 每个槽位实际最少要几张：作者 `minCount` 与提示词引用写法取更严的一边。 */
  requiredCounts: Record<string, number>;
  /** 作者写的「未选时文案」，按 key 索引；改写框初值就是它。 */
  authorTexts: Record<string, string>;
  /** 这一格当前显示/提交的文案：使用者改过的优先，否则作者原文。 */
  textOf: (key: string) => string;
  canEditText: (slot: SpecSlotOut) => boolean;
  /** 真正提交给后端的素材：剔除抑制槽位与文案格。 */
  submitValues: Record<string, string[]>;
  /** 还缺料的槽位（必填不足，或文案格还空着）。 */
  missing: SpecSlotOut[];
  /** 缺项里有没有「改成文案但还空着」的格子（按钮文案据此不说「素材」）。 */
  missingHasText: boolean;
  filledCount: number;
  progress: number;
  /** 作者固定死的槽位：不显示，但确认框要算进素材数。 */
  fixedSlots: SpecSlotOut[];
  /** 帧槽（`slot.frame != null`）：候选由帧替换批次生成，不走素材库选择。 */
  frameSlots: SpecSlotOut[];
  /** 是否存在含帧插槽的模板（含帧模板不支持随机档）。 */
  frameTemplate: boolean;
  /** 当前帧选择（帧槽 key → 候选帧 id）。 */
  frameSelections: Record<string, string>;
  /** 还没选候选帧的帧槽（逐个列出，用于提示/进度/按钮禁用）。 */
  missingFrames: SpecSlotOut[];
  /** 有帧槽没选候选帧（提交前必须补齐）。 */
  frameSelectionMissing: boolean;
  /** 确认框里的帧行（帧替换 · 帧 N → 已选候选/未选择）。 */
  frameConfirmLines: {label: string; value: string}[];
  /** 确认框里的槽位行（不含帧槽/参数/计费）。 */
  confirmSlots: ConfirmSlotLine[];
  /** @ 菜单/胶囊的槽位清单。 */
  referenceChips: RefChip[];
  /** 容器 key → 显示名（声明名优先，否则按段序回退）。 */
  groupNames: Map<string, string>;
  /** 这份模板能跑的全部模型：固定模型 + 作者允许清单。 */
  allowedModels: string[];
}

/** 作者没写 `emptyText` 时，改写框的初值就是空串。 */
function authorTextsOf(slots: SpecSlotOut[]): Record<string, string> {
  const map: Record<string, string> = {};
  for (const slot of slots) map[slot.key] = slot.emptyText ?? '';
  return map;
}

/**
 * 一版已发布规格 + 使用者的填写状态 → 右栏的完整计划。
 *
 * 档位解析也在这里：页面 state 里可能残留 `random`/`custom`，而新模板
 * 没有对应槽位；`plan.mode` 是界面显示、提交标记、缺料判定共用的那个值。
 */
export function buildFillPlan(input: FillPlanInput): FillPlan {
  const version = input.version ?? undefined;
  const slots = version?.slots ?? [];
  const prompt = version?.prompt ?? '';
  const frameSelections = input.frameSelections ?? {};
  const frameSlots = slots.filter(slot => !!slot.frame);
  const frameTemplate = frameSlots.length > 0;
  const frameKeys = new Set(frameSlots.map(slot => slot.key));

  /* 含帧插槽的模板不支持随机档（后端 `_check_random_request` 直接 400）。 */
  const randomAvailable = !frameTemplate && hasRewritableSlots(version);
  const customAvailable = visibleSlots(slots, 'custom').some(isOptionalSlot);
  const resolved =
    frameTemplate && input.mode === 'random'
      ? DEFAULT_RANDOMNESS
      : resolveRandomness(input.mode, version);
  const mode: RandomnessMode =
    resolved === 'custom' && !customAvailable ? DEFAULT_RANDOMNESS : resolved;

  const fillSlots = visibleSlots(slots, mode, prompt);
  const suppressedKeys = suppressedSlotKeys(slots, mode, prompt);

  const requiredCounts: Record<string, number> = {};
  for (const slot of slots) {
    requiredCounts[slot.key] = requiredSlotCount(slot, prompt, slots);
  }

  const canEditText = (slot: SpecSlotOut): boolean =>
    isOptionalSlot(slot) &&
    (requiredCounts[slot.key] ?? 0) === 0 &&
    hasFallbackSlotRef(prompt, slot.key, slots);

  const textModeKeys = fillSlots
    .filter(slot => input.slotModes[slot.key] === 'text' && canEditText(slot))
    .map(slot => slot.key);

  const authorTexts = authorTextsOf(slots);
  const textOf = (key: string): string =>
    input.slotTexts[key] ?? authorTexts[key] ?? '';

  /* 帧槽不提交素材库 id（它选的是候选帧，走 compile 的 frameSelections）。 */
  const submitValues = mergeSlotValues(input.values, [
    ...suppressedKeys,
    ...textModeKeys,
    ...Array.from(frameKeys),
  ]);

  const missing = slots.filter(slot => {
    if (slot.frame) return false;
    if ((slot.binding ?? 'user') !== 'user') return false;
    if (suppressedKeys.includes(slot.key)) return false;
    if (textModeKeys.includes(slot.key)) return textOf(slot.key).trim().length === 0;
    return (submitValues[slot.key] ?? []).length < (requiredCounts[slot.key] ?? 0);
  });
  const missingHasText = missing.some(slot => textModeKeys.includes(slot.key));
  const missingFrames = frameSlots.filter(
    slot => !(frameSelections[slot.key] ?? '').trim(),
  );
  const frameSelectionMissing = missingFrames.length > 0;

  const fixedSlots = slots.filter(slot => slot.binding === 'fixed' && slot.assetId);

  const frameConfirmLines = frameSlots.map((slot, index) => {
    const selected = (frameSelections[slot.key] ?? '').trim();
    return {
      label: `帧替换 · 帧 ${index + 1}`,
      value: selected ? `已选候选（${selected}）` : '未选择候选帧',
    };
  });

  const confirmSlots: ConfirmSlotLine[] = [
    ...fillSlots.filter(slot => !slot.frame).map(slot => {
      const count = (submitValues[slot.key] ?? []).length;
      if (textModeKeys.includes(slot.key)) {
        const text = textOf(slot.key).trim();
        return {
          label: slot.label || slot.key,
          count,
          ...(text ? { override: text } : {}),
        };
      }
      /* 可选槽位没填 → 提示词会用「未选时文案」。只有**被单张引用**时
         后端才走兜底；没引用的话那段文案是死数据，摆出来会误导。 */
      const fallback =
        isOptionalSlot(slot) &&
        count === 0 &&
        hasSingleSlotRef(prompt, slot.key, slots)
          ? (slot.emptyText ?? '').trim()
          : '';
      return {
        label: slot.label || slot.key,
        count,
        ...(fallback ? { fallback } : {}),
      };
    }),
    ...fixedSlots.map(slot => ({ label: slot.label || slot.key, count: 1 })),
  ];

  const filledCount = fillSlots.length - missing.length - missingFrames.length;
  const progress =
    fillSlots.length > 0 ? Math.round((filledCount / fillSlots.length) * 100) : 0;

  return {
    version,
    mode,
    randomAvailable,
    customAvailable,
    prompt,
    slots,
    fillSlots,
    suppressedKeys,
    textModeKeys,
    requiredCounts,
    authorTexts,
    textOf,
    canEditText,
    submitValues,
    missing,
    missingHasText,
    filledCount,
    progress,
    fixedSlots,
    frameSlots,
    frameTemplate,
    frameSelections,
    missingFrames,
    frameSelectionMissing,
    frameConfirmLines,
    confirmSlots,
    referenceChips: referenceChipsOf(slots as unknown as SpecSlotIn[]),
    groupNames: groupLabels(slots, version?.groups),
    allowedModels: effectiveModelIds(
      version?.model ?? '',
      version?.allowedModels ?? [],
    ),
  };
}

export interface CompilePayloadOptions {
  /** 选中的模型（模板允许清单里挑的那款，或固定模型）。 */
  model: string;
  /** 使用者选的运行时参数（计费模式等），不落进模板版本。 */
  userChoices?: Record<string, unknown>;
  /** 帧槽 key → 候选帧 id；不传时用 plan.frameSelections。 */
  frameSelections?: Record<string, string>;
}

/**
 * 计划 → `/specs/{key}/compile` 的请求体。
 *
 * 三件容易在各处写漂移的事只在这里决定：
 * - 随机档标记用**生效档位**，不是 state 里残留的档位；
 * - 文案格只送非空的改写字，空的那格已经算进缺料；
 * - 钉死 `version`，填表期间作者发新版本也不换槽位集合。
 */
export function buildCompilePayload(
  plan: FillPlan,
  options: CompilePayloadOptions,
): SpecCompileIn {
  const slotTextOverrides: Record<string, string> = {};
  for (const key of plan.textModeKeys) {
    const text = plan.textOf(key).trim();
    if (text) slotTextOverrides[key] = text;
  }
  const userChoices = options.userChoices ?? {};
  const selectionSource = options.frameSelections ?? plan.frameSelections ?? {};
  const frameSelections: Record<string, string> = {};
  for (const slot of plan.frameSlots) {
    const candidateId = (selectionSource[slot.key] ?? '').trim();
    if (candidateId) frameSelections[slot.key] = candidateId;
  }
  return {
    slotValues: plan.submitValues,
    useRandomPrompt: plan.mode === 'random',
    ...(plan.version ? { version: plan.version.version } : {}),
    model: options.model,
    ...(Object.keys(slotTextOverrides).length ? { slotTextOverrides } : {}),
    ...(Object.keys(userChoices).length ? { paramOverrides: userChoices } : {}),
    ...(Object.keys(frameSelections).length ? { frameSelections } : {}),
  };
}

export interface PackMemberLike {
  id: string;
  tagIds?: string[];
  deleted?: boolean;
}

export interface PackDistribution {
  /** 槽位 key → 该包填入的素材 id（每个命中槽位恰好一张）。 */
  patch: Record<string, string[]>;
  /** 命中了多张、需要使用者自己挑的槽位说明（带张数）。 */
  ambiguous: string[];
}

/**
 * 点一个封装包 → 各槽位该填什么。
 *
 * 两道判据：
 * 1. 同一容器（`group` 相同）；独立槽位不参与；
 * 2. 成员标签 ∩ 槽位候选标签，且恰好一张。
 *
 * 三种情况分开处理，**不静默取第一张**：0 张不动；多张不动并回报；
 * 文本格跳过（包往里塞图会覆盖使用者刚写的话）。
 */
export function distributePack(
  plan: FillPlan,
  group: string,
  members: PackMemberLike[],
): PackDistribution {
  const patch: Record<string, string[]> = {};
  const ambiguous: string[] = [];

  for (const slot of plan.fillSlots) {
    if (slot.type !== 'image' && slot.type !== 'video') continue;
    if (plan.textModeKeys.includes(slot.key)) continue;
    if ((slot.group ?? '').trim() !== group) continue;
    const wanted = new Set(slot.tagIds ?? []);
    if (!wanted.size) continue;
    const matched = members.filter(
      member =>
        !member.deleted &&
        (member.tagIds ?? []).some(tagId => wanted.has(tagId)),
    );
    if (matched.length === 1) patch[slot.key] = [matched[0].id];
    else if (matched.length > 1) {
      ambiguous.push(`${slot.label || slot.key}（${matched.length} 张）`);
    }
  }

  return { patch, ambiguous };
}