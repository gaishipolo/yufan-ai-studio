/**
 * 草稿结构编辑：`(draft, op) -> (draft', notices)`。
 *
 * 增删槽位、拖动排序、进出容器、改类型、加封装容器都要走同一条收尾：
 * **先重编号，再处理引用/改名/规范化**。以前这六处各自在组件里写一遍
 * `slice → position → renumberRefs → setDraft`，顺序错一次就会留下悬空引用，
 * 而保存时的 400 不会指出是哪一步改出来的。
 *
 * 这里只做纯变换；toast 由页面消费 `notices` 播放 —— 模块本身不碰 UI。
 * 非法操作（固定槽位拖进封装等）返回原 draft + error notice，页面据此不写 state。
 */
import type { SpecSlotIn, TemplateSpecIn } from '@/shared/api/schema';
import {
  FRAME_CANDIDATE_DEFAULT,
  clampFrameCandidateCount,
  FRAME_MAX_COUNT,
  roundFrameTime,
} from './frameSwap';
import type { FrameDraft } from './frameSwap';
import {
  SLOT_TYPE_LABELS,
  blankSlot,
  nextGroupKey,
  nextGroupLabel,
  nextSlotKey,
  normalize,
  renumberRefs,
  rekeySlot,
  setSlotOptional,
  slotRefToken,
  slotTypeOf,
  stripSlotRefsAuthored,
  textsToClearForRequired,
  type SlotType,
} from './specDraft';
import { rekeyAnchor, replaceAnchorWithRef, unwrapAnchor } from './defaultText';
import {
  filledTextOf,
  nextPresetLabel,
  type ImageSlotPreset,
} from './imageSlotPresets';

export interface DraftNotice {
  message: string;
  tone: 'success' | 'error';
}

export type DraftOp =
  | { kind: 'patchSlot'; index: number; patch: Partial<SpecSlotIn> }
  | { kind: 'moveSlot'; key: string; at: number; group: string }
  | { kind: 'moveGroup'; group: string; at: number }
  | { kind: 'addSlot'; type?: SlotType; group?: string; preset?: ImageSlotPreset }
  | { kind: 'addPackGroup' }
  | { kind: 'removeSlots'; keys: string[] }
  | { kind: 'renameGroup'; group: string; label: string }
  | {
      kind: 'replaceFrames';
      /** 只替换某个固定视频槽的帧（缺省 = 替换全部帧槽） */
      videoSlotKey?: string;
      frames: FrameDraft[];
      candidateCount?: number;
      imageModel?: string;
    };

export interface DraftOpOutcome {
  draft: TemplateSpecIn;
  notices: DraftNotice[];
  /** 结构变了的槽位 key：加文本槽位后页面据此打开选择器。 */
  focusKey?: string;
  /** `false` = 操作被拒或没有变化，页面不要写 state。 */
  changed: boolean;
}

function unchanged(draft: TemplateSpecIn, notices: DraftNotice[] = []): DraftOpOutcome {
  return { draft, notices, changed: false };
}

function slotLabel(slot: SpecSlotIn): string {
  return slot.label?.trim() || SLOT_TYPE_LABELS[slotTypeOf(slot.type)];
}

export function applyDraftOp(draft: TemplateSpecIn, op: DraftOp): DraftOpOutcome {
  const slots = draft.slots ?? [];
  switch (op.kind) {
    case 'patchSlot':
      return patchSlot(draft, slots, op.index, op.patch);
    case 'moveSlot':
      return moveSlot(draft, slots, op.key, op.at, op.group);
    case 'moveGroup':
      return moveGroup(draft, slots, op.group, op.at);
    case 'addSlot':
      return addSlot(draft, slots, op.type ?? 'image', op.group ?? '', op.preset);
    case 'addPackGroup':
      return addPackGroup(draft);
    case 'removeSlots':
      return removeSlots(draft, slots, op.keys);
    case 'replaceFrames':
      return replaceFrames(draft, slots, op);
    case 'renameGroup': {
      const groups = draft.groups ?? [];
      return {
        draft: {
          ...draft,
          groups: groups.some(item => item.key === op.group)
            ? groups.map(item => (item.key === op.group ? {...item, label: op.label} : item))
            : [...groups, {key: op.group, label: op.label}],
        },
        notices: [],
        changed: true,
      };
    }
  }
}

function patchSlot(
  draft: TemplateSpecIn,
  slots: SpecSlotIn[],
  index: number,
  patch: Partial<SpecSlotIn>,
): DraftOpOutcome {
  if (!slots[index]) return unchanged(draft);
  if (slots[index].frame) {
    /* 帧槽的类型 / 绑定 / 编号方式是帧替换的结构约束：只允许改展示名，
       其余字段由 `replaceFrames` 统一维护；直接 patch 类型会把它变成坏帧槽。 */
    const allowed: Partial<SpecSlotIn> = {};
    if (patch.label !== undefined) allowed.label = patch.label;
    if (patch.frame !== undefined) allowed.frame = patch.frame;
    if (Object.keys(allowed).length === 0) return unchanged(draft);
    const frameSlots = slots.slice();
    frameSlots[index] = {...frameSlots[index], ...allowed};
    return {draft: {...draft, slots: frameSlots}, notices: [], changed: true};
  }
  const nextSlots = slots.slice();
  const next = {...nextSlots[index], ...patch};
  // 音频/文本一律是附加输入：类型一改就同步，别让用户先撞一次 400 再回来改。
  if (next.type === 'audio' || next.type === 'text') next.refMode = 'attachment';
  if (next.type === 'image' || next.type === 'video') next.refMode = 'mixed';

  const notices: DraftNotice[] = [];
  // 切成**必填**时清掉两段文案：必填 = 素材一定在 = 直接插编号。
  // 判断用 `next`（已含新 minCount），不能按切换前的槽位判。
  if ((next.minCount ?? 1) >= 1) {
    const cleared = textsToClearForRequired(next);
    if (cleared) {
      Object.assign(next, cleared);
      notices.push({
        message:
          `「${slotLabel(next)}」改成必填了，` +
          '两段文案已清空（必填槽位一定是直接插入素材编号）',
        tone: 'success',
      });
    }
  }
  /* 切成已固定时也清掉两段文案：固定槽位素材定死，没有「填了 / 没填」两种说法；
     界面也不再显示这两个框，留着就是「看不见却还在生效」。 */
  if (next.binding === 'fixed' && nextSlots[index].binding !== 'fixed') {
    const cleared = textsToClearForRequired(next);
    if (cleared) {
      Object.assign(next, cleared);
      notices.push({
        message:
          `「${slotLabel(next)}」改成已固定了，` +
          '两段文案已清空（固定槽位的素材是定死的，只有一种说法）',
        tone: 'success',
      });
    }
  }
  nextSlots[index] = next;

  /* **顺序不能反**：先重编号（key 未变，`{{Mixed N}}` 能换算回自己的 key），
     再决定改不改名（`rekeySlot` 靠正文里有没有 `{{slot:key}}` 判断）。
     反过来先改名，重编号时按旧 key 查不到这个槽位，会留下悬空引用。 */
  const renumbered = renumberRefs(draft, nextSlots);
  let prompt = renumbered.prompt ?? '';
  if (patch.type !== undefined) {
    const oldKey = slots[index].key;
    const rekeyed = rekeySlot(renumbered.slots ?? [], index, slotTypeOf(next.type), prompt);
    const newKey = rekeyed[index]?.key;
    if (newKey && newKey !== oldKey) prompt = rekeyAnchor(prompt, oldKey, newKey);
    return {
      draft: {...renumbered, prompt, slots: rekeyed},
      notices,
      changed: true,
    };
  }
  /* 必填 / 固定后，锚点段要变成普通单张引用：那一段从此由素材编号接管。 */
  if ((next.minCount ?? 1) >= 1 || next.binding === 'fixed') {
    prompt = replaceAnchorWithRef(prompt, slots[index].key, slotRefToken(nextSlots, next));
  }
  return {draft: {...renumbered, prompt}, notices, changed: true};
}

function normalizeFrameCandidateCount(
  value: number | undefined,
  fallback: number | undefined,
): number {
  return clampFrameCandidateCount(value ?? fallback ?? FRAME_CANDIDATE_DEFAULT);
}

/**
 * 替换帧槽（模板封装「截帧换元素」保存）：
 * - 帧槽自动追加在 `slots` 末尾；保留已有帧槽 key 与展示名，其余字段按新帧更新；
 * - 新帧分配 `frame_N`（取最小可用序号）；被移除的帧槽按 `removeSlots` 同口径清理
 *   正文 / 槽位文案里的引用与锚点；
 * - 新帧引用的目标参考图槽自动置为必填（`minCount=1`）；移除帧**不**自动还原必填；
 * - 模板级 `frameCandidateCount` / `frameImageModel` 同步更新。
 *
 * `videoSlotKey` 给定时只替换该视频槽的帧，其他视频槽的帧保留；缺省替换全部帧槽。
 */
function replaceFrames(
  draft: TemplateSpecIn,
  slots: SpecSlotIn[],
  op: Extract<DraftOp, {kind: 'replaceFrames'}>,
): DraftOpOutcome {
  const frames = op.frames ?? [];
  if (frames.length > FRAME_MAX_COUNT) {
    return unchanged(draft, [
      {message: `最多添加 ${FRAME_MAX_COUNT} 帧`, tone: 'error'},
    ]);
  }
  const scopeKey = (op.videoSlotKey ?? '').trim();
  const oldFrameSlots = slots.filter(slot => !!slot.frame);
  const inScope = scopeKey
    ? oldFrameSlots.filter(slot => (slot.frame?.videoSlotKey ?? '') === scopeKey)
    : oldFrameSlots;
  const nonFrameSlots = slots.filter(slot => !slot.frame);
  const nonFrameByKey = new Map(nonFrameSlots.map(slot => [slot.key, slot]));
  for (let index = 0; index < frames.length; index += 1) {
    const targets = (frames[index].targetSlotKeys ?? [])
      .map(key => key.trim())
      .filter(Boolean);
    if (!targets.length) {
      return unchanged(draft, [
        {message: `第 ${index + 1} 帧至少选择一个目标参考图槽`, tone: 'error'},
      ]);
    }
    for (const target of targets) {
      const slot = nonFrameByKey.get(target);
      if (!slot || slot.type !== 'image' || (slot.binding ?? 'user') !== 'user') {
        return unchanged(draft, [
          {
            message: `第 ${index + 1} 帧的目标参考图槽不存在或不可用`,
            tone: 'error',
          },
        ]);
      }
    }
  }

  const inScopeByKey = new Map(inScope.map(slot => [slot.key, slot]));
  const inScopeKeys = new Set(inScope.map(slot => slot.key));
  const reserved = new Set<string>();
  for (const frame of frames) {
    const key = (frame.key ?? '').trim();
    if (key && inScopeKeys.has(key) && !reserved.has(key)) reserved.add(key);
  }
  const usedKeys = new Set<string>();
  const keys: (string | null)[] = frames.map(frame => {
    const key = (frame.key ?? '').trim();
    if (key && inScopeKeys.has(key) && !usedKeys.has(key)) {
      usedKeys.add(key);
      return key;
    }
    return null;
  });
  /* 未带 key 的帧（比如新建截取）按位置沿用同位置旧帧槽的 key：保持顺序编辑时
     key 稳定；已被显式 key 预定的旧 key 不抢。 */
  frames.forEach((frame, index) => {
    if (keys[index]) return;
    if ((frame.key ?? '').trim()) return;
    const previous = inScope[index];
    if (previous && !usedKeys.has(previous.key) && !reserved.has(previous.key)) {
      keys[index] = previous.key;
      usedKeys.add(previous.key);
    }
  });
  const preservedFrames = oldFrameSlots.filter(slot => !inScope.includes(slot));
  const claimedKeys = new Set<string>([
    ...nonFrameSlots.map(slot => slot.key),
    ...preservedFrames.map(slot => slot.key),
    ...Array.from(usedKeys),
  ]);
  frames.forEach((_frame, index) => {
    if (keys[index]) return;
    const synthetic = Array.from(claimedKeys).map(key => ({key}) as SpecSlotIn);
    const nextKey = nextSlotKey(synthetic, 'frame');
    keys[index] = nextKey;
    claimedKeys.add(nextKey);
  });

  const selectedTargets = new Set(
    frames
      .flatMap(frame => frame.targetSlotKeys ?? [])
      .map(key => key.trim())
      .filter(Boolean),
  );
  const newFrameSlots: SpecSlotIn[] = frames.map((frame, index) => {
    const key = keys[index] ?? nextSlotKey(slots, 'frame');
    const previous = inScopeByKey.get(key);
    const videoSlotKey = (
      frame.videoSlotKey ??
      scopeKey ??
      previous?.frame?.videoSlotKey ??
      ''
    ).trim();
    return {
      key,
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
      minCount: 1,
      maxCount: 1,
      label: previous?.label ?? '',
      filledText: '',
      emptyText: '',
      tagIds: [],
      position: 0,
      frame: {
        videoSlotKey,
        timeSec: roundFrameTime(frame.timeSec),
        targetSlotKeys: (frame.targetSlotKeys ?? [])
          .map(key => key.trim())
          .filter(Boolean),
        prompt: frame.prompt ?? '',
      },
    };
  });
  const baseNonFrame = nonFrameSlots.map(slot => {
    if (!selectedTargets.has(slot.key)) return slot;
    /* 被帧引用的目标槽必须必填（只改 minCount，不收紧 maxCount；不自动还原）。
       切必填时清掉两段文案，避免「必填槽位带文案」被后端 400。 */
    return {
      ...slot,
      minCount: 1,
      ...(textsToClearForRequired(slot) ?? {}),
    };
  });
  const nextSlots = [...baseNonFrame, ...preservedFrames, ...newFrameSlots].map(
    (slot, index) => ({...slot, position: index}),
  );
  const retainedKeys = new Set(nextSlots.filter(slot => !!slot.frame).map(slot => slot.key));
  const removedKeys = inScope
    .map(slot => slot.key)
    .filter(key => !retainedKeys.has(key));

  let next = renumberRefs(
    {
      ...draft,
      frameCandidateCount: normalizeFrameCandidateCount(
        op.candidateCount,
        draft.frameCandidateCount,
      ),
      frameImageModel:
        op.imageModel !== undefined
          ? op.imageModel.trim()
          : draft.frameImageModel ?? '',
    },
    nextSlots,
  );
  let stripped = 0;
  for (const key of removedKeys) {
    const result = stripSlotRefsAuthored(next.prompt ?? '', key, nextSlots);
    next = {...next, prompt: unwrapAnchor(result.text, key)};
    stripped += result.count;
  }
  if (removedKeys.length) {
    next = {
      ...next,
      slots: (next.slots ?? []).map(slot => {
        let filled = slot.filledText ?? '';
        let empty = slot.emptyText ?? '';
        for (const key of removedKeys) {
          const inFilled = stripSlotRefsAuthored(filled, key, nextSlots);
          filled = inFilled.text;
          stripped += inFilled.count;
          const inEmpty = stripSlotRefsAuthored(empty, key, nextSlots);
          empty = inEmpty.text;
          stripped += inEmpty.count;
        }
        if (!slot.filledText && !slot.emptyText) return slot;
        return {...slot, filledText: filled, emptyText: empty};
      }),
    };
  }
  const notices: DraftNotice[] = [];
  if (stripped > 0) {
    notices.push({
      message: `已更新帧替换配置，提示词与槽位文案里的 ${stripped} 处引用一并清掉`,
      tone: 'success',
    });
  }
  return {draft: normalize(next), notices, changed: true};
}

function moveSlot(
  draft: TemplateSpecIn,
  slots: SpecSlotIn[],
  key: string,
  at: number,
  group: string,
): DraftOpOutcome {
  const from = slots.findIndex(item => item.key === key);
  if (from < 0) return unchanged(draft);
  const moving = slots[from];
  const src = (moving.group ?? '').trim();
  const dst = group.trim();
  // 移出源之后，目标下标要往前挪一位（否则落到自己后面那一格）。
  const localAt = from < at ? at - 1 : at;
  if (src === dst && localAt === from) return unchanged(draft);

  if (dst && dst !== src) {
    if (moving.binding === 'fixed') {
      return unchanged(draft, [
        {message: '固定槽位钉着一张具体素材，先改成「用户填」再拖进封装', tone: 'error'},
      ]);
    }
    if (moving.type !== 'image' && moving.type !== 'video') {
      return unchanged(draft, [{message: '封装里只能放图片或视频槽位', tone: 'error'}]);
    }
  }

  const rest = slots.filter((_, index) => index !== from);
  const patched =
    src === dst
      ? moving
      : dst
        ? {...moving, group: dst, binding: 'user' as const, assetId: null}
        : {...moving, group: ''};
  const next = [...rest.slice(0, localAt), patched, ...rest.slice(localAt)].map(
    (slot, index) => ({...slot, position: index}),
  );
  // 位置就是编号：拖一下，后面所有 `{{Mixed N}}` 都要跟着变。
  return {draft: renumberRefs(draft, next), notices: [], changed: true};
}

function moveGroup(
  draft: TemplateSpecIn,
  slots: SpecSlotIn[],
  group: string,
  at: number,
): DraftOpOutcome {
  const members = slots.filter(slot => (slot.group ?? '') === group);
  if (!members.length) return unchanged(draft);
  const first = slots.findIndex(slot => (slot.group ?? '') === group);
  // 落在自己这段里面 = 没动；成员必须相邻。
  if (at > first && at <= first + members.length) return unchanged(draft);
  const rest = slots.filter(slot => (slot.group ?? '') !== group);
  const localAt = first < at ? at - members.length : at;
  const next = [...rest.slice(0, localAt), ...members, ...rest.slice(localAt)].map(
    (slot, index) => ({...slot, position: index}),
  );
  return {draft: renumberRefs(draft, next), notices: [], changed: true};
}

function addSlot(
  draft: TemplateSpecIn,
  slots: SpecSlotIn[],
  type: SlotType,
  group: string,
  preset?: ImageSlotPreset,
): DraftOpOutcome {
  /* 容器成员必须**挨着**（后端 `_validate_groups` 拦）：往容器里加时插在它
     最后一个成员的后面，而不是一路 append 到末尾。 */
  const at = group
    ? slots.reduce(
        (last, item, index) => ((item.group ?? '') === group ? index + 1 : last),
        0,
      )
    : slots.length;
  const slot = blankSlot(at, type, slots, group);
  /* 文本/音频不参与 Mixed 编号：新增时也要同步 refMode，不能只靠之后改类型
     的那条路径（否则新加的文本槽位会占掉一个视觉编号）。 */
  if (type === 'text' || type === 'audio') slot.refMode = 'attachment';
  if (preset) {
    /* 预设文案里的 `{{slot:key}}` 换成新槽位的真实 key；必须设成可选，
       否则后端对必填槽位带文案直接 422。 */
    Object.assign(slot, setSlotOptional(slot, true));
    slot.label = nextPresetLabel(preset.name, slots);
    slot.filledText = filledTextOf(preset, slot.key);
  }
  const next = [...slots.slice(0, at), slot, ...slots.slice(at)].map((item, index) => ({
    ...item,
    position: index,
  }));
  return {
    draft: renumberRefs(draft, next),
    notices: [],
    changed: true,
    ...(type === 'text' ? {focusKey: slot.key} : {}),
  };
}

function addPackGroup(draft: TemplateSpecIn): DraftOpOutcome {
  // 先规范化：全部拖空的容器声明还留在 `groups` 里，直接复用会让新容器
  // 继承旧名字，且同一 key 出现两条声明。
  const base = normalize(draft);
  const baseSlots = base.slots ?? [];
  const group = nextGroupKey(baseSlots, base.groups ?? []);
  const first = blankSlot(baseSlots.length, 'image', baseSlots, group);
  const second = blankSlot(baseSlots.length + 1, 'image', [...baseSlots, first], group);
  /* 容器名在新建这一刻定下来；编号取第一个没被占用的，避免删过中间容器后撞名。 */
  return {
    draft: renumberRefs(
      {
        ...base,
        groups: [
          ...(base.groups ?? []),
          {key: group, label: nextGroupLabel(baseSlots, base.groups)},
        ],
      },
      [...baseSlots, first, second],
    ),
    notices: [],
    changed: true,
  };
}

function removeSlots(
  draft: TemplateSpecIn,
  slots: SpecSlotIn[],
  keys: string[],
): DraftOpOutcome {
  if (keys.length === 0) return unchanged(draft);
  const names = slots
    .filter(item => keys.includes(item.key))
    .map(item => slotLabel(item));
  const remaining = slots.filter(item => !keys.includes(item.key));
  let next = renumberRefs(draft, remaining);
  let stripped = 0;
  for (const key of keys) {
    /* 用 authored 版：正文里要留的仍是作者写法（`{{Mixed N}}`），
       内部写法漏出去的话作者看到的是 `{{slot:hero}}`，胶囊也认不出槽位名。 */
    const result = stripSlotRefsAuthored(next.prompt ?? '', key, remaining);
    // 槽位没了，正文里指向它的锚点也成了孤儿：摘掉标记、保留那段字。
    next = {...next, prompt: unwrapAnchor(result.text, key)};
    stripped += result.count;
  }
  /* 两段文案里也可能引用被删的槽位（正文之外的第二、第三处），只清正文
     会留下必然保存 400 的悬空 key。 */
  next = {
    ...next,
    slots: (next.slots ?? []).map(slot => {
      let filled = slot.filledText ?? '';
      let empty = slot.emptyText ?? '';
      for (const key of keys) {
        const inFilled = stripSlotRefsAuthored(filled, key, remaining);
        filled = inFilled.text;
        stripped += inFilled.count;
        const inEmpty = stripSlotRefsAuthored(empty, key, remaining);
        empty = inEmpty.text;
        stripped += inEmpty.count;
      }
      if (!slot.filledText && !slot.emptyText) return slot;
      return {...slot, filledText: filled, emptyText: empty};
    }),
  };
  const label = keys.length > 1 ? `封装里的 ${keys.length} 个槽位` : `槽位「${names[0]}」`;
  return {
    // 顺带规范化：容器删光后 `groups` 里的名字成了无成员残留，会让指纹与后端对不上。
    draft: normalize(next),
    notices: [
      {
        message:
          stripped > 0
            ? `已删除${label}，提示词与槽位文案里的 ${stripped} 处引用一并清掉`
            : `已删除${label}`,
        tone: 'success',
      },
    ],
    changed: true,
  };
}