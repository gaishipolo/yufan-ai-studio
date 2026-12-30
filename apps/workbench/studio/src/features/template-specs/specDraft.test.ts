import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import type { SpecSlotIn, TemplateSpecIn, TemplateSpecOut } from '@/shared/api/schema';
import { KIND_LABEL } from '@/entities/library/model/types';
import {
  MAX_ALLOWED_MODELS,
  SLOT_TYPE_LABELS,
  authoredFingerprint,
  blankFrameSlot,
  blankSlot,
  blankSpec,
  dropUserSelectableParams,
  effectiveModelIds,
  fromCaseSnapshot,
  fromSpecOut,
  hasSingleSlotRef,
  insertRef,
  isOptionalSlot,
  joinModelSelection,
  nextGroupKey,
  nextGroupLabel,
  nextSlotKey,
  normalize,
  promptRefError,
  rekeySlot,
  renumberRefs,
  slotRefToken,
  toSlotTokens,
  referenceChips,
  rewriteSlotRef,
  selfRefChips,
  setSlotOptional,
  slotRefModes,
  textsToClearForRequired,
  slotsMissingTag,
  splitModelSelection,
  stripSlotRefs,
} from './specDraft';

describe('模板规格草稿', () => {
  it('新草稿自带一个图片槽位，位置从 0 开始', () => {
    const spec = blankSpec();
    const slots = spec.slots ?? [];
    expect(slots).toHaveLength(1);
    expect(slots[0].position).toBe(0);
    expect(slots[0].type).toBe('image');
    expect(slots[0].binding).toBe('user');
  });

  it('槽位 key 自动生成且可读：同类型递增、不同类型不撞', () => {
    // 界面上不显示 key，但提示词里的 `{{slot:image_1}}` 要人一眼能读。
    expect(blankSlot(0, 'image', []).key).toBe('image_1');
    const slots = [blankSlot(0, 'image', [])];
    expect(nextSlotKey(slots, 'image')).toBe('image_2');
    expect(nextSlotKey(slots, 'video')).toBe('video_1');
    // 删掉中间那个之后序号可以复用，不要求连续
    slots.push({...blankSlot(1, 'image', slots), key: 'image_3'});
    expect(nextSlotKey(slots, 'image')).toBe('image_2');
  });

  it('插入引用时只在需要的一侧补空格，并把光标放到引用之后', () => {
    // 光标在末尾：只需前导空格，不该凭空多一个尾空格。
    const atEnd = insertRef('替换成', '{{slot:hero}}', 3);
    expect(atEnd.text).toBe('替换成 {{slot:hero}}');
    expect(atEnd.caret).toBe('替换成 {{slot:hero}}'.length);

    // 光标在中间：两侧都要断开，否则 token 会和中文粘成一个词。
    const middle = insertRef('替换成同款', '{{slot:hero}}', 3);
    expect(middle.text).toBe('替换成 {{slot:hero}} 同款');
  });

  it('插入到空文本不产生前后空格', () => {
    expect(insertRef('', '{{slot:hero}}', 0).text).toBe('{{slot:hero}}');
  });

  it('视觉槽位与文本槽位都能引用；多值槽位额外给「全部」', () => {
    const spec = blankSpec();
    spec.slots = [
      {...blankSlot(0), key: 'hero', label: '主图', minCount: 1, maxCount: 1},
      {...blankSlot(1), key: 'detail', label: '细节', minCount: 1, maxCount: 3},
      // 文本槽位是"提示词里唯一可变的地方"：编译成 {{Text N}}，必须能引用。
      {...blankSlot(2, 'text', []), key: 'brief', type: 'text', refMode: 'attachment', label: '口播'},
      {...blankSlot(3), key: 'bgm', type: 'audio', refMode: 'attachment'},
    ];
    const chips = referenceChips(spec);
    /* 视觉槽位按**编号**引用（`{{Mixed N}}`），文本槽位按 key —— 文本有
       独立的 `{{Text N}}` 编号空间，不参与 Mixed 计数。 */
    expect(chips.map(chip => chip.token)).toEqual([
      '{{Mixed 1}}',
      '{{Mixed 2}}',
      '{{Mixed 2*}}',
      '{{slot:brief}}',
    ]);
    // 音频没有编号空间，给入口就等于让用户写出一条必然 400 的引用。
    expect(chips.some(chip => chip.token.includes('bgm'))).toBe(false);
  });

  /* 可选 + 用户填的槽位**不出现在 @ 候选里**（2026-11-26 用户拍板）。
     引用它就必须给它写「未选时文案」，而写它的唯一入口（框选正文）会把那段
     正文让位成插入点 —— 作者只想补一句兜底话，却改动了一整段正文。
     必填 / 已固定 / 文本槽位不受影响。 */
  it('可选 + 用户填的槽位不进 @ 候选（必填 / 固定 / 文本仍在）', () => {
    const spec = blankSpec();
    spec.slots = [
      {...blankSlot(0), key: 'hero', label: '主图', minCount: 1, maxCount: 1},
      {...blankSlot(1), key: 'opt', label: '可选', minCount: 0, maxCount: 1},
      {...blankSlot(2), key: 'fix', label: '固定', minCount: 0, maxCount: 1, binding: 'fixed'},
      {...blankSlot(3, 'text', []), key: 'brief', type: 'text', refMode: 'attachment', label: '口播'},
    ];
    const tokens = referenceChips(spec).map(chip => chip.token);
    expect(tokens).toContain('{{Mixed 1}}'); // 必填
    expect(tokens).not.toContain('{{Mixed 2}}'); // 可选 + 用户填 → 不给
    expect(tokens).toContain('{{Mixed 3}}'); // 已固定（素材一定在）
    expect(tokens).toContain('{{slot:brief}}'); // 文本槽位
  });

  it('删槽位时把它在提示词里的引用一并清掉，并回条数', () => {
    // 留着的下场是「点生成才报引用了不存在的槽位」，看不出跟删槽位有关。
    const text = '把 {{slot:source}} 换成 {{slot:hero*}} 与 {{slot:hero}}';
    const one = stripSlotRefs(text, 'hero');
    expect(one.count).toBe(2);
    // 句子残了是必然的（"换成 与" 这种），这里只保证 token 清干净、别的不动
    expect(one.text).not.toContain('slot:hero');
    expect(one.text).toContain('{{slot:source}}');
    expect(one.text).not.toMatch(/ {2,}/);
    // 没引用过就原样返回，不要顺手重排空格
    const untouched = stripSlotRefs('把 {{slot:source}} 换掉', 'hero');
    expect(untouched).toEqual({text: '把 {{slot:source}} 换掉', count: 0});
    // 前缀相同的 key 不能被误伤
    const sibling = stripSlotRefs('{{slot:image_1}} 与 {{slot:image_10}}', 'image_1');
    expect(sibling.count).toBe(1);
    // 只清精确 key：`image_10` 不能被 `image_1` 连坐
    expect(sibling.text.trim()).toBe('与 {{slot:image_10}}');
  });

  it('槽位类型是四种，展示名取自资产库的 kind', () => {
    // 类型是产品定的四种，不跟着资产库多出来：库里加一类，槽位不该自己多一档。
    expect(Object.keys(SLOT_TYPE_LABELS).sort()).toEqual([
      'audio',
      'image',
      'text',
      'video',
    ]);
    // 展示名仍然取自资产库：库里把 video 叫「成片」，这里也叫成片
    // （曾经写死「视频」，同一个东西两个名字）。
    expect(SLOT_TYPE_LABELS.video).toBe(KIND_LABEL.video);
    expect(SLOT_TYPE_LABELS.image).toBe(KIND_LABEL.image);
  });

  it('改类型时改名：没被引用过才改，引用过就留着', () => {
    const slots = [{...blankSlot(0), key: 'image_1', type: 'image' as const}];
    // 没引用 → 跟着类型改成 video_1
    const renamed = rekeySlot(slots, 0, 'video', '把 {{slot:other}} 换掉');
    expect(renamed[0].key).toBe('video_1');
    expect(renamed[0].type).toBe('video');
    // 已被引用 → 原名不动，否则提示词里的引用会静默失效
    const kept = rekeySlot(slots, 0, 'video', '把 {{slot:image_1}} 换掉');
    expect(kept[0].key).toBe('image_1');
  });

  it('正文写成 Mixed 编号时也认作「被引用」：改类型不改名', () => {
    // `renumberRefs` 的产物是作者写法 `{{Mixed N}}`；只看 key 形状会把
    // 「正文引用过」判成假，改类型时静默改名并留下悬空引用。
    const slots = [{...blankSlot(0), key: 'image_1', type: 'image' as const}];
    expect(rekeySlot(slots, 0, 'video', '用 {{Mixed 1}} 合成')[0].key).toBe('image_1');
  });

  it('带空格的引用也算「被引用」：改类型时不改名', () => {
    // 后端结构校验与编译都容空格；前端曾经只认紧贴写法，于是把带空格引用当成
    // 「没引用」→ 改类型时把 key 改名 → 保存被 400「引用了不存在的槽位」，
    // 而界面完全没提这次改名（审查 3.4）。
    const slots = [{...blankSlot(0), key: 'image_1', type: 'image' as const}];
    for (const prompt of ['用 {{ slot:image_1 }} 合成', '用 {{slot:image_1 }}', '用 {{ slot:image_1}}']) {
      expect(rekeySlot(slots, 0, 'video', prompt)[0].key).toBe('image_1');
    }
    // 删槽位同理：带空格的那几处也要一起清掉
    expect(stripSlotRefs('{{ slot:hero }} 与 {{slot:hero }}', 'hero').count).toBe(2);
  });

  /* 改名时「选中时文案」里的自引用必须跟着改。
     漏了这一步的话：改名后文案里的 token 还指着旧 key，而后端
     `_validate_slot_texts` 规定「选中时文案只能引用自己」—— 引用旧 key
     会被判成「引用了别的槽位」，作者保存时被 400 打回，界面看不出原因。 */
  it('改名时「选中时文案」里的自引用跟着改', () => {
    const slots = [
      {
        ...blankSlot(0),
        key: 'image_1',
        type: 'image' as const,
        filledText: '人物参考 {{slot:image_1}}',
      },
    ];
    const renamed = rekeySlot(slots, 0, 'video', '把 {{slot:other}} 换掉');
    expect(renamed[0].key).toBe('video_1');
    expect(renamed[0].filledText).toBe('人物参考 {{slot:video_1}}');
  });

  it('正文引用过时**不**改名（改了会让正文引用静默失效）', () => {
    const slots = [
      {
        ...blankSlot(0),
        key: 'image_1',
        type: 'image' as const,
        filledText: '人物参考 {{slot:image_1}}',
      },
    ];
    const kept = rekeySlot(slots, 0, 'video', '把 {{slot:image_1}} 换掉');
    expect(kept[0].key).toBe('image_1');
    expect(kept[0].filledText).toBe('人物参考 {{slot:image_1}}');
  });

  it('rewriteSlotRef 只改指定槽位的引用', () => {
    expect(rewriteSlotRef('用 {{slot:image_1}} 换掉', 'image_1', 'video_1')).toBe(
      '用 {{slot:video_1}} 换掉',
    );
    // 别的槽位不动
    expect(rewriteSlotRef('用 {{slot:image_2}} 换掉', 'image_1', 'video_1')).toBe(
      '用 {{slot:image_2}} 换掉',
    );
  });

  /* 修饰符必须**原样保留**：`{{slot:x*}}` 改成 `{{slot:y}}` 是把
     「列出这组」变成了「第一张」—— 语义变了。 */
  it('rewriteSlotRef 保留修饰符（整组 / 第 N 张不能变成单张）', () => {
    expect(rewriteSlotRef('用 {{slot:image_1*}} 换掉', 'image_1', 'video_1')).toBe(
      '用 {{slot:video_1*}} 换掉',
    );
    expect(rewriteSlotRef('用 {{slot:image_1.2}} 换掉', 'image_1', 'video_1')).toBe(
      '用 {{slot:video_1.2}} 换掉',
    );
  });

  /* 三种引用的形态要分得开：单张引用才有「一段文案」可言。 */
  it('slotRefModes 分得清单张 / 整组 / 第 N 张', () => {
    const modes = slotRefModes(
      '用 {{slot:a}} 和 {{slot:b*}} 以及 {{slot:c.2}}，还有 {{slot:a}} 重复',
    );
    expect(modes.a).toEqual(new Set(['']));
    expect(modes.b).toEqual(new Set(['*']));
    expect(modes.c).toEqual(new Set(['.2']));
  });

  it('hasSingleSlotRef 只认单张引用', () => {
    expect(hasSingleSlotRef('用 {{slot:a}}', 'a')).toBe(true);
    expect(hasSingleSlotRef('用 {{slot:a*}}', 'a')).toBe(false);
    expect(hasSingleSlotRef('用 {{slot:a.2}}', 'a')).toBe(false);
    expect(hasSingleSlotRef('用别的', 'a')).toBe(false);
  });

  it('hasSingleSlotRef 容空格（与后端同一口径）', () => {
    expect(hasSingleSlotRef('用 {{ slot:a }}', 'a')).toBe(true);
  });

  it('发布前预检：只有「让用户填的图片/视频」槽位缺标签', () => {
    const slots = [
      {...blankSlot(0, 'image', []), key: 'image_1', tagIds: []},
      {...blankSlot(1, 'video', []), key: 'video_1', tagIds: []},
      // 固定槽位、文本、音频都不要求标签
      {...blankSlot(2, 'image', []), key: 'image_2', binding: 'fixed' as const, tagIds: []},
      {...blankSlot(3, 'text', []), key: 'text_1', tagIds: []},
      {...blankSlot(4, 'image', []), key: 'image_3', tagIds: ['tag-1']},
    ];
    expect(slotsMissingTag(slots)).toEqual(['图片 1', '成片 2']);
    // 都填了就是空数组（保存草稿不判，预检与发布判）
    expect(slotsMissingTag([{...slots[0], tagIds: ['tag-1']}])).toEqual([]);
  });

  it('已发布但没有草稿时，用最近发布版本还原草稿', () => {
    const out: TemplateSpecOut = {
      id: 'm1',
      key: 'demo',
      name: '演示',
      description: '',
      ownerId: 'u1',
      status: 'published',
      revision: 3,
      fingerprint: 'fp',
      currentVersion: 2,
      usageCount: 0,
      createdAt: '2026-11-14T00:00:00Z',
      updatedAt: '2026-11-14T00:00:00Z',
      latest: {
        version: 2,
        model: 'libtv-wan3-replacement',
        params: {aspectRatio: '9:16'},
        prompt: '固定\n\n{{slot:hero}}',
        slots: [{...blankSlot(0), key: 'hero'}, {...blankSlot(5), key: 'extra'}],
        fingerprint: 'fp2',
        publishedBy: 'u1',
        publishedAt: '2026-11-14T00:00:00Z',
      },
    };
    const draft = fromSpecOut(out);
    expect(draft.key).toBe('demo');
    expect(draft.revision).toBe(3);
    expect(draft.model).toBe('libtv-wan3-replacement');
    // 位置按数组顺序重排：发布快照里的 position 可能不连续（历史数据）。
    expect((draft.slots ?? []).map(slot => slot.position)).toEqual([0, 1]);
  });

  it('提交前按当前顺序重排 position', () => {
    const spec = blankSpec();
    spec.slots = [{...blankSlot(7), key: 'b'}, {...blankSlot(2), key: 'a'}];
    expect((normalize(spec).slots ?? []).map(slot => [slot.key, slot.position])).toEqual([
      ['b', 0],
      ['a', 1],
    ]);
  });
});

describe('dropUserSelectableParams · 作者不该写死「使用者选的」参数', () => {
  it('把 userSelectable 的键从 params 里剔掉', () => {
    // 老草稿里可能已经存了计费模式（那时还没这条规矩），换模型后残留也会
    // 跟着走 —— 后端预检/发布会直接拒掉，报「计费模式 由使用模板的人来选」。
    const spec = blankSpec();
    spec.params = {durationSec: 6, billingMode: 'credits'};

    const cleaned = dropUserSelectableParams(spec, ['billingMode']);
    expect(cleaned.params).toEqual({durationSec: 6});
  });

  it('没有这类参数时原样返回，不复制一份', () => {
    const spec = blankSpec();
    spec.params = {durationSec: 6};
    expect(dropUserSelectableParams(spec, [])).toBe(spec);
  });

  it('剔完不剩下任何参数时给空对象，不留 undefined', () => {
    const spec = blankSpec();
    spec.params = {billingMode: 'credits'};
    expect(dropUserSelectableParams(spec, ['billingMode']).params).toEqual({});
  });
});


describe('允许选用的模型', () => {
  it('新草稿的清单是空的 —— 空 = 只有固定模型（老行为）', () => {
    expect(blankSpec().allowedModels).toEqual([]);
  });

  it('可选项 = 固定模型 + 清单：去重、保序，固定模型在前', () => {
    // 固定模型永远在可选项里：它是模板自己的模型，作者没把它写进清单也不该
    // 让使用者无路可走。
    expect(effectiveModelIds('a', ['b', 'c'])).toEqual(['a', 'b', 'c']);
    expect(effectiveModelIds('a', ['a', 'b'])).toEqual(['a', 'b']);
    expect(effectiveModelIds('a', [])).toEqual(['a']);
    expect(effectiveModelIds('', ['b'])).toEqual(['b']);
  });

  it('已发布但没有草稿时，用最近发布版本还原草稿（清单也要带上）', () => {
    const out: TemplateSpecOut = {
      id: 'm2',
      key: 'demo',
      name: '演示',
      description: '',
      ownerId: 'u1',
      status: 'published',
      revision: 4,
      fingerprint: 'fp',
      currentVersion: 3,
      usageCount: 0,
      createdAt: '2026-11-17T00:00:00Z',
      updatedAt: '2026-11-17T00:00:00Z',
      latest: {
        version: 3,
        model: 'libtv-wan3-replacement',
        allowedModels: ['bailian-wan3-replacement'],
        params: {},
        prompt: '固定',
        slots: [],
        fingerprint: 'fp3',
        publishedBy: 'u1',
        publishedAt: '2026-11-17T00:00:00Z',
      },
    };
    const draft = fromSpecOut(out);
    expect(draft.allowedModels).toEqual(['bailian-wan3-replacement']);
  });
});

describe('模型选择：勾选顺序即默认序', () => {
  it('第一个勾选的模型是默认模型（契约里的 model），其余进 allowedModels', () => {
    const {model, allowedModels} = splitModelSelection(['a', 'b', 'c']);
    expect(model).toBe('a');
    expect(allowedModels).toEqual(['b', 'c']);
  });

  it('只勾一款时：model 是它，allowedModels 为空', () => {
    const {model, allowedModels} = splitModelSelection(['a']);
    expect(model).toBe('a');
    expect(allowedModels).toEqual([]);
  });

  it('一个都没勾时：model 为空串（后端会拒「模型必填」）', () => {
    const {model, allowedModels} = splitModelSelection([]);
    expect(model).toBe('');
    expect(allowedModels).toEqual([]);
  });

  it('重复的只留第一次出现的位置', () => {
    const {model, allowedModels} = splitModelSelection(['b', 'a', 'b']);
    expect(model).toBe('b');
    expect(allowedModels).toEqual(['a']);
  });

  it('空串不算一项', () => {
    const {model, allowedModels} = splitModelSelection(['', 'a']);
    expect(model).toBe('a');
    expect(allowedModels).toEqual([]);
  });

  it('还原：契约两段 → 勾选清单，固定模型排第一', () => {
    // 老草稿是「单选 + 多选」两段式的，还原时固定模型（=默认）排第一。
    expect(joinModelSelection('a', ['b', 'c'])).toEqual(['a', 'b', 'c']);
    expect(joinModelSelection('a', [])).toEqual(['a']);
    expect(joinModelSelection('', ['b'])).toEqual(['b']);
  });

  it('split 与 join 互为逆运算', () => {
    const selection = ['a', 'b', 'c'];
    const {model, allowedModels} = splitModelSelection(selection);
    expect(joinModelSelection(model, allowedModels)).toEqual(selection);
  });

  it('还原出来的清单喂给 effectiveModelIds，与 split 的结果一致', () => {
    // 模板库一侧用 effectiveModelIds 算「这份模板能跑哪些模型」。
    // 作者侧用 split 算 —— 两处口径必须一致，否则会「界面里能选、提交时被拒」。
    const selection = ['a', 'b'];
    const {model, allowedModels} = splitModelSelection(selection);
    expect(effectiveModelIds(model, allowedModels)).toEqual(selection);
  });
});

describe('模型数量上限', () => {
  /**
   * 漂移守卫：前端用这个数拦住超限勾选，后端用它 422 拒。
   * 两处不一致 = 用户能勾到超限、提交时才被拒（界面上看不出问题）。
   *
   * 真值在契约里（`TemplateSpecIn.allowedModels.maxItems`），直接对着
   * `api/docs/openapi.json` 读，而不是把数字再抄一遍。
   */
  it('跟契约里 TemplateSpecIn.allowedModels.maxItems 一致', () => {
    const candidates = [
      resolve(process.cwd(), '../api/docs/openapi.json'),
      resolve(process.cwd(), '../../../api/docs/openapi.json'),
      resolve(process.cwd(), 'api/docs/openapi.json'),
    ];
    const file = candidates.find(path => existsSync(path));
    expect(file, '找不到 api/docs/openapi.json').toBeTruthy();
    const openapi = JSON.parse(readFileSync(file!, 'utf8')) as {
      components: {
        schemas: {
          TemplateSpecIn: {
            properties: {allowedModels: {maxItems?: number}};
          };
        };
      };
    };
    expect(openapi.components.schemas.TemplateSpecIn.properties.allowedModels.maxItems).toBe(
      MAX_ALLOWED_MODELS,
    );
  });
});

describe('必填 / 可选', () => {
  /**
   * 判据只有 `minCount === 0` —— **不另存一个 `required` 字段**。
   *
   * 两个事实源不同步时，界面显示「必填」而编译器放行（或反过来），
   * 用户看到的与实际生效的不一致，而这类错只在生成结果里显形。
   */
  it('可选 = 最少数 0', () => {
    expect(isOptionalSlot({minCount: 0} as SpecSlotIn)).toBe(true);
    expect(isOptionalSlot({minCount: 1} as SpecSlotIn)).toBe(false);
    // 老草稿没写 minCount → 按必填（1 张）
    expect(isOptionalSlot({} as SpecSlotIn)).toBe(false);
  });

  it('切成可选时最少数变 0、最多数至少留 1', () => {
    const patch = setSlotOptional({minCount: 1, maxCount: 1} as SpecSlotIn, true);
    expect(patch).toEqual({minCount: 0, maxCount: 1});
  });

  it('切回必填把最少数拉回 1，最多数恒为 1（一槽一张）', () => {
    const patch = setSlotOptional({minCount: 0, maxCount: 3} as SpecSlotIn, false);
    expect(patch).toEqual({minCount: 1, maxCount: 1});
  });

  it('最多数是 0 的怪状态也会被拉回 1（不然没法选任何东西）', () => {
    const patch = setSlotOptional({minCount: 0, maxCount: 0} as SpecSlotIn, false);
    expect(patch).toEqual({minCount: 1, maxCount: 1});
  });

  it('固定槽位不能切成可选：素材早就定死了，不存在「选不选」', () => {
    expect(setSlotOptional({binding: 'fixed', minCount: 1, maxCount: 1} as SpecSlotIn, true)).toEqual({});
  });
});

describe('「选中时文案」的自身候选', () => {
  /**
   * 候选**只列自己**：后端规定「选中时文案只能引用自己」（跨槽位引用会让
   * 编号依赖别的槽位的填充量，同一段文案在不同填充下编译出不同结果）。
   *
   * 候选是**算出来**的 —— 用户不该手敲 `{{slot:key}}`（拼错要到编译期才
   * 报错，槽位改名后手敲的引用会静默失效）。
   */
  it('单值槽位只有「单张」一种写法', () => {
    const chips = selfRefChips({key: 'image_1', type: 'image', maxCount: 1} as SpecSlotIn);
    expect(chips.map(chip => chip.token)).toEqual(['{{slot:image_1}}']);
  });

  it('一槽一素材：只有「单张」一种写法', () => {
    // 「整组 / 第 N 张」在多值槽位时代才有意义；一槽一素材之后它们不存在了
    // （后端结构校验直接拒，见 rules.py::_validate_ref_modifier）。
    const chips = selfRefChips({key: 'image_1', type: 'image', maxCount: 3} as SpecSlotIn);
    expect(chips.map(chip => chip.token)).toEqual(['{{slot:image_1}}']);
  });

  it('「第 1 张」不单独列：它就是「单张」，重复列会让人以为有两个意思', () => {
    const chips = selfRefChips({key: 'image_1', type: 'image', maxCount: 3} as SpecSlotIn);
    expect(chips.map(chip => chip.token)).not.toContain('{{slot:image_1.1}}');
  });

  it('候选里只有这个槽位自己的 key（不列别的槽位）', () => {
    const chips = selfRefChips({key: 'hero', type: 'image', maxCount: 2} as SpecSlotIn);
    expect(chips.every(chip => chip.token.includes('hero'))).toBe(true);
  });

  it('用展示名，不用内部 key（作者看不懂 key）', () => {
    const chips = selfRefChips({
      key: 'image_1',
      type: 'image',
      maxCount: 1,
      label: '主图',
    } as SpecSlotIn);
    expect(chips[0].label).toContain('主图');
    expect(chips[0].label).not.toContain('image_1');
  });

  it('没起名时回退到「类型 + 第几个」（位置可读名）', () => {
    const chips = selfRefChips({
      key: 'image_1',
      type: 'image',
      maxCount: 1,
      position: 0,
    } as SpecSlotIn);
    expect(chips[0].label).toContain(KIND_LABEL.image);
  });
});

describe('必填槽位清掉两段文案', () => {
  /**
   * **必填 = 素材一定在 = 直接插编号**。两段文案（「填了怎么说 / 没填怎么说」）
   * 对必填槽位没有意义 —— 没有「没填」这个状态。
   *
   * 清掉而不是留着：留着的话后端会 400（必填槽位带文案直接拒），而界面
   * 看不出是哪一条规则 —— 作者明明写了文案，点保存却被拒。
   */
  it('切成必填时两段文案被清空', () => {
    const patch = setSlotOptional(
      {
        minCount: 0,
        maxCount: 1,
        filledText: '人物参考 {{slot:hero}}',
        emptyText: '主角是穿红裙的年轻女性',
      } as SpecSlotIn,
      false,
    );
    expect(patch).toEqual({
      minCount: 1,
      maxCount: 1,
      filledText: '',
      emptyText: '',
    });
  });

  it('本来就没文案时不动它（不塞空串进去）', () => {
    const patch = setSlotOptional({minCount: 0, maxCount: 1} as SpecSlotIn, false);
    expect(patch).toEqual({minCount: 1, maxCount: 1});
    expect(patch).not.toHaveProperty('filledText');
  });

  it('切成可选不清文案（那是作者写的，回切回来还要在）', () => {
    const patch = setSlotOptional(
      {minCount: 1, maxCount: 1, filledText: '人物参考'} as SpecSlotIn,
      true,
    );
    expect(patch).toEqual({minCount: 0, maxCount: 1});
  });

  it('判断函数：只管「有没有文案要清」，目标状态由调用方判断', () => {
    expect(
      textsToClearForRequired({minCount: 1, filledText: 'x'} as SpecSlotIn),
    ).toEqual({filledText: '', emptyText: ''});
    // 槽位现在还是可选（minCount=0）也照样返回「要清什么」——
    // 「切完之后是不是必填」是调用方才知道的事。
    expect(
      textsToClearForRequired({minCount: 0, filledText: 'x'} as SpecSlotIn),
    ).toEqual({filledText: '', emptyText: ''});
    expect(
      textsToClearForRequired({minCount: 1} as SpecSlotIn),
    ).toBeNull();
  });

  it('只有空白的文案不算「有文案」（不必清）', () => {
    expect(
      textsToClearForRequired({minCount: 1, filledText: '   '} as SpecSlotIn),
    ).toBeNull();
  });
});

/**
 * 「有没有未保存改动」的判据。
 *
 * 比的是**内容**，不是 JSON 形状 —— 形状差异会让「只点了几下、什么都没改」
 * 的模板反复弹「有未保存的修改」，而用户改回原样后又被判成有改动。
 */
describe('authoredFingerprint：判有没有改动', () => {
  /** 一份内容固定的规格，只用来对比「同内容不同写法」。 */
  const base = (): TemplateSpecIn => ({
    key: 'spec-1',
    name: '商品图',
    description: '',
    model: 'doubao-seedream',
    allowedModels: ['doubao-seedream'],
    params: {size: '1024x1024'},
    prompt: '一张 {{slot:hero}}',
    slots: [
      {
        key: 'hero',
        type: 'image',
        binding: 'user',
        refMode: 'mixed',
        minCount: 1,
        maxCount: 1,
        label: '正面图',
        filledText: '',
        emptyText: '',
        position: 0,
      },
    ],
    attributes: {},
  });

  it('内容一样 → 指纹一样', () => {
    expect(authoredFingerprint(base())).toBe(authoredFingerprint(base()));
  });

  /* 这条是这次改动的起因：`SlotCard` 切回「用户填」时写 `assetId: null`，
     而 `blankSlot()` 根本不带这个键 —— 切一圈内容没变，JSON 却不等。 */
  it('`assetId: null` 与压根没有 `assetId` 是同一件事', () => {
    const withNull = base();
    withNull.slots = [{...withNull.slots![0], assetId: null}];

    expect(authoredFingerprint(withNull)).toBe(authoredFingerprint(base()));
  });

  it('候选标签是集合：空数组、缺失、顺序不同都不算改动', () => {
    const missing = base();
    const empty = base();
    empty.slots = [{...empty.slots![0], tagIds: []}];
    const shuffled = base();
    const reordered = base();
    shuffled.slots = [{...shuffled.slots![0], tagIds: ['t2', 't1']}];
    reordered.slots = [{...reordered.slots![0], tagIds: ['t1', 't2']}];

    const canonical = authoredFingerprint(missing);
    expect(authoredFingerprint(empty)).toBe(canonical);
    expect(authoredFingerprint(shuffled)).toBe(authoredFingerprint(reordered));
  });

  it('缺省字段与显式默认值是同一件事', () => {
    const sparse = base();
    sparse.slots = [{key: 'hero', type: 'image', position: 0} as SpecSlotIn];

    const explicit = base();
    explicit.slots = [
      {
        key: 'hero',
        type: 'image',
        binding: 'user',
        refMode: 'mixed',
        minCount: 1,
        maxCount: 1,
        position: 0,
      } as SpecSlotIn,
    ];

    // label 在 sparse 里缺失、explicit 里也没有 → 两边都归一成 ''
    expect(authoredFingerprint(sparse)).toBe(authoredFingerprint(explicit));
  });

  it('对象键的顺序不影响结果', () => {
    const a = base();
    const b = base();
    a.params = {size: '1024x1024', seed: 1};
    b.params = {seed: 1, size: '1024x1024'};

    expect(authoredFingerprint(a)).toBe(authoredFingerprint(b));
  });

  /* `revision` 是服务端给下一次提交的并发令牌，不是作者写的东西。 */
  it('`revision` 变了不算改动', () => {
    const bumped = {...base(), revision: 7};
    expect(authoredFingerprint(bumped)).toBe(authoredFingerprint(base()));
  });

  it('真改了内容就算改动', () => {
    const canonical = authoredFingerprint(base());
    const cases: TemplateSpecIn[] = [
      {...base(), name: '商品图 2'},
      {...base(), prompt: '两张改 {{slot:hero}}'},
      {...base(), model: 'kling-2.1'},
      {...base(), description: '一段说明'},
    ];
    for (const spec of cases) {
      expect(authoredFingerprint(spec)).not.toBe(canonical);
    }

    // 槽位本身：标签、绑定、必填档位、素材
    const slotPatches: Partial<SpecSlotIn>[] = [
      {label: '背面图'},
      {binding: 'fixed'},
      {minCount: 0},
      {assetId: 'asset-9'},
      {filledText: '用这张'},
      {tagIds: ['t1']},
    ];
    for (const patch of slotPatches) {
      const next = base();
      next.slots = [{...next.slots![0], ...patch}];
      expect(authoredFingerprint(next)).not.toBe(canonical);
    }
  });

  it('槽位的顺序是内容：拖拽重排算改动', () => {
    const two = base();
    two.slots = [
      {...two.slots![0]},
      {...two.slots![0], key: 'back', label: '背面图', position: 1},
    ];
    const swapped = {...two, slots: [two.slots![1], two.slots![0]]};

    expect(authoredFingerprint(swapped)).not.toBe(authoredFingerprint(two));
  });
});

/**
 * 引用校验：**只拦错的，不拦花括号**。
 *
 * 旧判据是「花括号变多就拒」。它拦不住真正的问题（拼错的 key 也只是两个
 * 花括号），却把正确写法一起拦了 —— 粘一段 `{{Mixed 1}}` 进来，
 * 明明是对的，界面却报「不要手写大括号」。
 */
describe('promptRefError：提示词里的引用', () => {
  const SLOTS: SpecSlotIn[] = [
    {key: 'image_1', type: 'image', position: 0},
    {key: 'image_2', type: 'image', position: 1},
    {key: 'group', type: 'video', position: 2},
    {key: 'copy', type: 'text', refMode: 'attachment', position: 3},
  ];

  it('纯文字没问题', () => {
    expect(promptRefError('一张图，暖色调', SLOTS)).toBeNull();
  });

  it('合法引用一律放行（含空格）；带修饰符的写法另说（见下）', () => {
    expect(promptRefError('{{Mixed 1}}', SLOTS)).toBeNull();
    expect(promptRefError('{{ Mixed 2 }}', SLOTS)).toBeNull();
    /* 带修饰符的写法不存在了：一槽一素材，整组 / 第 N 张都会被后端拒。 */
    expect(promptRefError('整组 {{Mixed 3*}}', SLOTS)).toContain('整组引用');
    expect(promptRefError('第二张 {{Mixed 3.2}}', SLOTS)).toContain('第 2 张引用');
    expect(promptRefError('整组 {{slot:copy*}}', SLOTS)).toContain('整组引用');
    /* 正文里普通的乘号与小数点是正常文字，不能被误伤。 */
    expect(promptRefError('价格 * 3，倍率 2.5 倍', SLOTS)).toBeNull();
    // 文本槽位仍有自己的写法（独立编号空间），照旧按 key 引用
    expect(promptRefError('{{slot:copy}}', SLOTS)).toBeNull();
  });

  /* 编号是「第几个图片/成片槽位」：3 个视觉槽位时 `Mixed 4` 指向不存在。 */
  it('编号超出视觉槽位数 → 拒，并说清现在有几个', () => {
    const message = promptRefError('{{Mixed 4}}', SLOTS);
    expect(message).toContain('第 4 个');
    expect(message).toContain('现在 3 个');
  });

  it('key 不存在 → 指名道姓地说出来', () => {
    expect(promptRefError('{{slot:image_9}}', SLOTS)).toContain('image_9');
  });

  /* `{{Text N}}` 仍是派生编号：文本槽位排第几由槽位顺序决定。 */
  it('手写 Text 编号 → 拒', () => {
    expect(promptRefError('{{Text 1}}', SLOTS)).toContain('不要手写');
  });

  it('花括号没闭合 → 拒', () => {
    expect(promptRefError('{{Mixed 1', SLOTS)).toContain('没闭合');
    expect(promptRefError('{{ image_1 }}', SLOTS)).toContain('认不出来');
  });

  it('删字删到一半（合法引用少一个括号）也要拒', () => {
    expect(promptRefError('{{Mixed 1} }}', SLOTS)).not.toBeNull();
  });
});

/**
 * 引用写法：**作者写 `{{Mixed N}}`**，N = 第几个图片/成片槽位。
 *
 * 以前作者写 `{{slot:image_1}}`（内部 key），模型看到 `{{Mixed 1}}` ——
 * 同一件事两套写法。统一之后作者不必再记 key。
 */
describe('引用写法', () => {
  const SLOTS: SpecSlotIn[] = [
    {key: 'image_1', type: 'image', position: 0},
    {key: 'group', type: 'video', position: 1, maxCount: 2},
    {key: 'copy', type: 'text', refMode: 'attachment', position: 2},
  ];

  it('视觉槽位用 Mixed 编号，文本槽位仍用 key', () => {
    expect(slotRefToken(SLOTS, SLOTS[0])).toBe('{{Mixed 1}}');
    expect(slotRefToken(SLOTS, SLOTS[1], '*')).toBe('{{Mixed 2*}}');
    expect(slotRefToken(SLOTS, SLOTS[2])).toBe('{{slot:copy}}');
  });

  it('chip 行与正文是同一套写法', () => {
    const chips = referenceChips({...blankSpec(), slots: SLOTS});
    expect(chips.map(chip => chip.token)).toEqual([
      '{{Mixed 1}}',
      '{{Mixed 2}}',
      '{{Mixed 2*}}',
      '{{slot:copy}}',
    ]);
    // 回退名用同一个编号：胶囊上写「图片 1」、token 却是 Mixed 2 会让人对不上
    expect(chips[0].label).toBe('图片 1');
    expect(chips[1].label).toBe('成片 2');
  });

  it('解析前把 Mixed 换回 key（越界的原样留着）', () => {
    expect(toSlotTokens('{{Mixed 2}} 与 {{Mixed 1*}}', SLOTS)).toBe(
      '{{slot:group}} 与 {{slot:image_1*}}',
    );
    expect(toSlotTokens('{{Mixed 9}}', SLOTS)).toBe('{{Mixed 9}}');
  });

  it('打开一份老草稿时统一成 Mixed 写法', () => {
    const out = {
      id: 'spec-1',
      key: 'spec-1',
      name: '商品图',
      description: '',
      ownerId: 'u-1',
      status: 'draft',
      revision: 1,
      fingerprint: 'fp',
      currentVersion: 0,
      usageCount: 0,
      createdAt: '2026-11-01T00:00:00Z',
      updatedAt: '2026-11-01T00:00:00Z',
      draft: {
        key: 'spec-1',
        name: '商品图',
        model: 'm',
        prompt: '{{slot:image_1}} 和 {{slot:copy}}',
        slots: SLOTS,
      },
    } as TemplateSpecOut;

    expect(fromSpecOut(out).prompt).toBe('{{Mixed 1}} 和 {{slot:copy}}');
  });

  /* 编号按位置算：在前面插一个，后面全部加 1。 */
  it('插槽位后重编号', () => {
    const before = {...blankSpec(), prompt: '{{Mixed 1}} 和 {{Mixed 2}}', slots: SLOTS};
    const inserted = [
      {key: 'image_9', type: 'image' as const, position: 0},
      ...SLOTS.map((slot, index) => ({...slot, position: index + 1})),
    ];

    expect(renumberRefs(before, inserted).prompt).toBe('{{Mixed 2}} 和 {{Mixed 3}}');
  });

  /* 图片改成文本：它退出视觉编号，后面的槽位整体前移。 */
  it('把视觉槽位改成文本后，后面的编号前移', () => {
    const before = {...blankSpec(), prompt: '{{Mixed 1}} 和 {{Mixed 2}}', slots: SLOTS};
    const next = SLOTS.map((slot, index) =>
      index === 0
        ? {...slot, type: 'text' as const, refMode: 'attachment' as const}
        : slot,
    );

    // 原来指 group 的 {{Mixed 2}} 变成 {{Mixed 1}}；原来的 image_1 变成 key 写法
    expect(renumberRefs(before, next).prompt).toBe('{{slot:image_1}} 和 {{Mixed 1}}');
  });
});

describe('案例复用', () => {
  const SNAPSHOT = {
    name: '源模板',
    description: '源模板的描述',
    model: 'model_x',
    allowedModels: ['model_x', 'model_y'],
    prompt: '一张图，暖色调',
    demoAssetId: 'asset_demo',
    slots: [
      {key: 'image_1', type: 'image', position: 0},
      {key: 'image_2', type: 'image', position: 1},
    ],
  };

  it('案例快照带成新草稿：key 与名字换新的，内容原样带入', () => {
    const spec = fromCaseSnapshot(SNAPSHOT, {key: 'spec_new', name: '源模板 副本'});

    expect(spec.key).toBe('spec_new');
    expect(spec.name).toBe('源模板 副本');
    expect(spec.model).toBe('model_x');
    expect(spec.allowedModels).toEqual(['model_x', 'model_y']);
    expect(spec.prompt).toBe('一张图，暖色调');
    expect(spec.slots?.map(slot => slot.key)).toEqual(['image_1', 'image_2']);
  });

  it('不带源模板的展示素材：那是发布者的资产，复用者多半没有使用权', () => {
    const spec = fromCaseSnapshot(SNAPSHOT, {key: 'spec_new', name: '源模板 副本'});

    expect(spec.demoAssetId).toBeNull();
  });

  it('复用出来的是**还没存过**的草稿：没有并发令牌', () => {
    const spec = fromCaseSnapshot(SNAPSHOT, {key: 'spec_new', name: '源模板 副本'});

    expect(spec.revision).toBeNull();
  });

  it('快照是空的也不炸：给一份能直接编辑的空草稿', () => {
    const spec = fromCaseSnapshot(undefined, {key: 'spec_new', name: '空模板'});

    expect(spec.key).toBe('spec_new');
    expect(spec.name).toBe('空模板');
    expect(spec.slots).toEqual([]);
    expect(spec.demoAssetId).toBeNull();
  });
});

describe('nextGroupKey', () => {
  it('已声明但没有成员的容器 key 也算占用', () => {
    const slots: SpecSlotIn[] = [];
    // 旧容器被拖空后 groups 里仍留着 g1 声明
    expect(nextGroupKey(slots, [{key: 'g1'}])).toBe('g2');
    expect(nextGroupKey(slots, [])).toBe('g1');
  });
});


describe('nextGroupLabel', () => {
  it('空名容器占住的回退名也算占用，不会生成两个同名容器', () => {
    const slots = [
      {...blankSlot(0), key: 'a', group: 'g1'},
      {...blankSlot(1), key: 'b', group: 'g2'},
    ];
    const groups = [
      {key: 'g1', label: '  '},
      {key: 'g2', label: '后景'},
    ];
    expect(nextGroupLabel(slots, groups)).toBe('封装槽位2');
  });
});


describe('帧槽草稿支持', () => {
  const FRAME_META = {
    videoSlotKey: 'source',
    timeSec: 1.5,
    targetSlotKeys: ['hero'],
    prompt: '把背景换成海边',
  };

  it('nextSlotKey 支持 frame 前缀并避开已有 frame_N', () => {
    expect(nextSlotKey([], 'frame')).toBe('frame_1');
    const slots = [
      {...blankSlot(0), key: 'frame_1'},
      {...blankSlot(1), key: 'frame_3'},
    ];
    expect(nextSlotKey(slots, 'frame')).toBe('frame_2');
  });

  it('blankFrameSlot 生成 image/user/mixed/必填/无标签的帧槽，并支持 frame 元数据', () => {
    const slots = [{...blankSlot(0), key: 'frame_1'}];
    const frameSlot = blankFrameSlot(FRAME_META, 2, slots);
    expect(frameSlot).toMatchObject({
      key: 'frame_2',
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
      minCount: 1,
      maxCount: 1,
      tagIds: [],
      position: 2,
      frame: FRAME_META,
    });
    // 普通 blankSlot 也接受可选 frame 参数
    const viaBlank = blankSlot(3, 'image', slots, '', FRAME_META);
    expect(viaBlank.key).toBe('frame_2');
    expect(viaBlank.frame).toEqual(FRAME_META);
  });

  it('帧槽不需要标签；referenceChips 自动包含帧槽编号', () => {
    const hero = {...blankSlot(0), key: 'hero', label: '主图', minCount: 1, tagIds: ['tag-1']};
    const frame = {
      ...blankFrameSlot(FRAME_META, 1, [hero]),
      key: 'frame_1',
      label: '帧替换',
    };
    expect(slotsMissingTag([hero, frame])).toEqual([]);
    const chips = referenceChips({...blankSpec(), slots: [hero, frame]});
    expect(chips.map(chip => chip.token)).toEqual(['{{Mixed 1}}', '{{Mixed 2}}']);
    expect(chips[1].label).toBe('帧替换');
  });

  it('renumberRefs 兼容帧槽在末尾：插入图片槽后帧编号顺延', () => {
    const hero = {...blankSlot(0), key: 'hero', position: 0};
    const frame = {...blankFrameSlot(FRAME_META, 1, [hero]), key: 'frame_1', position: 1};
    const before = {
      ...blankSpec(),
      slots: [hero, frame],
      prompt: '{{Mixed 1}} 与 {{Mixed 2}}',
    };
    const extra = {...blankSlot(1), key: 'extra', position: 1};
    const next = [
      {...hero, position: 0},
      extra,
      {...frame, position: 2},
    ];
    expect(renumberRefs(before, next).prompt).toBe('{{Mixed 1}} 与 {{Mixed 3}}');
  });

  it('authoredFingerprint 包含帧槽元数据与模板级帧字段；缺省与默认一致', () => {
    const base = blankSpec();
    const frame = {...blankFrameSlot(FRAME_META, 1, []), key: 'frame_1'};
    const withFrame = {...base, slots: [frame]};
    expect(authoredFingerprint(withFrame)).not.toBe(authoredFingerprint(base));
    const changedTime = {
      ...withFrame,
      slots: [{...frame, frame: {...FRAME_META, timeSec: 2.5}}],
    };
    expect(authoredFingerprint(changedTime)).not.toBe(authoredFingerprint(withFrame));
    const changedModel = {...withFrame, frameImageModel: 'agnes-image-2.5-flash'};
    expect(authoredFingerprint(changedModel)).not.toBe(authoredFingerprint(withFrame));
    const changedCount = {...withFrame, frameCandidateCount: 5};
    expect(authoredFingerprint(changedCount)).not.toBe(authoredFingerprint(withFrame));
    // 缺省字段与显式默认值等价
    const explicit = {...base, frameCandidateCount: 1, frameImageModel: ''};
    const missing = {...base};
    delete missing.frameCandidateCount;
    delete missing.frameImageModel;
    expect(authoredFingerprint(missing)).toBe(authoredFingerprint(explicit));
  });

  it('fromSpecOut / fromCaseSnapshot 带上模板级帧字段与帧槽元数据', () => {
    const frameSlot = {...blankFrameSlot(FRAME_META, 1, []), key: 'frame_1'};
    const out = {
      id: 'spec-1',
      key: 'spec-1',
      name: '帧模板',
      description: '',
      ownerId: 'u-1',
      status: 'published',
      revision: 2,
      fingerprint: 'fp',
      currentVersion: 1,
      usageCount: 0,
      createdAt: '2026-11-01T00:00:00Z',
      updatedAt: '2026-11-01T00:00:00Z',
      latest: {
        version: 1,
        model: 'libtv-wan3-replacement',
        params: {},
        prompt: '{{Mixed 1}}',
        slots: [frameSlot],
        frameCandidateCount: 5,
        frameImageModel: 'agnes-image-2.5-flash',
        fingerprint: 'fp2',
        publishedBy: 'u-1',
        publishedAt: '2026-11-01T00:00:00Z',
      },
    } as TemplateSpecOut;
    const fromLatest = fromSpecOut(out);
    expect(fromLatest.frameCandidateCount).toBe(5);
    expect(fromLatest.frameImageModel).toBe('agnes-image-2.5-flash');
    expect(fromLatest.slots?.[0].frame).toEqual(FRAME_META);

    const fromCase = fromCaseSnapshot(
      {
        model: 'm',
        prompt: '{{Mixed 1}}',
        slots: [frameSlot],
        frameCandidateCount: 4,
        frameImageModel: 'agnes-image-2.5-flash',
      },
      {key: 'spec-new', name: '副本'},
    );
    expect(fromCase.frameCandidateCount).toBe(4);
    expect(fromCase.frameImageModel).toBe('agnes-image-2.5-flash');
    expect(fromCase.slots?.[0].frame).toEqual(FRAME_META);
  });

  it('旧形状帧槽（只有 targetSlotKey）复用进草稿时归一，指纹不抛', () => {
    const legacyFrame = {
      videoSlotKey: 'source',
      timeSec: 1.5,
      targetSlotKey: 'hero',
      prompt: '把背景换成海边',
    } as unknown as typeof FRAME_META;
    const legacySlot = {...blankFrameSlot(FRAME_META, 1, []), key: 'frame_1', frame: legacyFrame};
    const spec = fromCaseSnapshot(
      {model: 'm', prompt: '{{Mixed 1}}', slots: [legacySlot]},
      {key: 'spec-new', name: '副本'},
    );
    expect(spec.slots?.[0].frame?.targetSlotKeys).toEqual(['hero']);
    expect(spec.slots?.[0].frame).not.toHaveProperty('targetSlotKey');
    expect(() => authoredFingerprint(spec)).not.toThrow();
    // 与「一开始就是新形状」等价：打开即基线，不会被判成有未保存改动
    const canonical = {...spec, slots: [{...spec.slots![0], frame: FRAME_META}]};
    expect(authoredFingerprint(spec)).toBe(authoredFingerprint(canonical));
  });

  it('未归一的旧帧对象直接算指纹也不抛', () => {
    const legacyFrame = {
      videoSlotKey: 'source',
      timeSec: 1.5,
      targetSlotKey: 'hero',
      prompt: '把背景换成海边',
    } as unknown as typeof FRAME_META;
    const legacySlot = {...blankFrameSlot(FRAME_META, 1, []), key: 'frame_1', frame: legacyFrame};
    expect(() => authoredFingerprint({...blankSpec(), slots: [legacySlot]})).not.toThrow();
  });
});
