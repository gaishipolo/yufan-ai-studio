import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useBlocker, useSearchParams } from 'react-router-dom';
import {
  ChevronLeft,
  FolderInput,
  GripVertical,
  ImageOff,
  Layers,
  Library,
  Plus,
  RotateCcw,
  Tag,
  Tags,
  Trash2,
} from 'lucide-react';
import { SpecTagBar } from './SpecTagBar';
import { useMutation } from '@tanstack/react-query';
import { useModels } from '@/entities/model/api/model.queries';
import { findModelSpec, type ModelSpec } from '@/entities/model/model/types';
import { referenceSecondsFor } from '@/entities/model/model/referenceLimits';
import { ParamFields } from '@/entities/model/ui/ParamFields';
import {
  authorParamControls,
  resolveParamValues,
  type ParamValue,
} from '@/entities/model/lib/paramForm';
import { libraryApi } from '@/entities/library/api/library.api';
import { useLibraryDetail, useLibraryTags } from '@/entities/library/api/library.queries';
import { isPubliclyReadable, viewQuery } from '@/entities/library/model/types';
import {
  scopeTagOptions,
  tagLabel,
  tagsAtDepth,
} from '@/entities/library/model/tagTree';
import { tagRequestIds } from '@/shared/lib/tagSelection';
import {
  localDateRangeToUtc,
  SPEC_DATE_FIELD_OPTIONS,
  SPEC_SORT_OPTIONS,
  type SpecDateField,
  type SpecSortKey,
} from '@app/entities/template-spec/model/specFilters';
import { CaseCover } from '@/entities/library/ui/CaseCover';
import { AssetPreview } from '@/entities/library/ui/AssetPreview';
import {
  useSpecMutations,
  useSpecs,
  useSpecTagMutations,
  useTemplateTags,
  useTrashedSpecs,
} from '@app/entities/template-spec/api/spec.queries';
import { useCaseMutations, useTemplateCases } from '@app/entities/template-case/api/case.queries';
import { reuseSpecName } from '@app/entities/template-case/model/caseMeta';
import type {
  LibraryTagStatOut,
  SpecSlotIn,
  TagOut,
  TemplateCaseOut,
  TemplateSpecIn,
  TemplateSpecOut,
} from '@/shared/api/schema';
import {
  Button,
  Chip,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  FormField,
  Modal,
  MultiSelect,
  Notice,
  PageHeader,
  Pager,
  SearchInput,
  Select,
  TextInput,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { FORM_LIMITS } from '@/shared/lib/formLimits';
import { toast } from '@/shared/lib/toast';
import { useCan } from '@/shared/access/use-access';
import { AssetPicker, type PickKind, type PickedAsset } from '@app/features/template-specs/AssetPicker';
import { isStateChanged } from '@/shared/api/types';
import { AddSlotMenu } from '@app/features/template-specs/AddSlotMenu';
import { CaseLibrary } from '@app/features/template-specs/case-library/CaseLibrary';
import { CasePickerDialog } from '@app/features/template-specs/case-library/CasePickerDialog';
import { PublishCaseDialog } from '@app/features/template-specs/case-library/PublishCaseDialog';
import { DemoMenu } from '@app/features/template-specs/DemoMenu';
import { ModelPicker } from '@app/features/template-specs/ModelPicker';
import { useSpecLimits } from '@app/entities/template-spec/api/spec.queries';
import { PromptBox } from '@app/features/template-specs/PromptBox';
import { groupLabels, groupRuns } from '@app/entities/template-spec/model/slotGroups';
import { SlotCard } from '@app/features/template-specs/SlotCard';
import { FrameSwapModal } from '@app/features/template-specs/FrameSwapModal';
import { frameDraftsFromSlots } from '@app/features/template-specs/frameSwap';
import {
  SLOT_TYPE_LABELS,
  SLOT_TYPES,
  authoredFingerprint,
  blankSpec,
  fromCaseSnapshot,
  fromSpecOut,
  joinModelSelection,
  newKey,
  referenceChips,
  slotTypeOf,
  splitModelSelection,
  type SlotType,
} from './specDraft';
import {
  hydrateAnchors,
  stripAnchors,
} from './defaultText';
import { applyDraftOp, type DraftOp } from './draftOps';
import {DefaultTextMenu} from './DefaultTextMenu';
import {
  assignDefaultText as assignPromptDefaultText,
  buildSubmissionView,
  cancelDefaultText as cancelPromptDefaultText,
  editMainPrompt,
} from './promptDocument';
import { ImageSlotPresetModal } from './ImageSlotPresetModal';
import { TemplateTagManager } from './TemplateTagManager';
import type { CaretPoint } from './CursorMenu';
import {
  loadPresets,
  type ImageSlotPreset,
} from './imageSlotPresets';

/* 槽位类型 = 产品定的四种（图片 / 成片 / 音频 / 文本）。取值不跟着资产库走 ——
   库里多一类，槽位不该自己多出一档；展示名仍取自资产库的 kind 词表。

   **文本与音频的选项名带上「占不占编号」** —— 那是选类型时就要知道的
   差别（`{{Text N}}` 独立编号空间 / 附加输入完全不编号）。原来把它写成
   槽位下面一行常驻小字，既占版面又与下拉里的选项名对不上。 */
const TYPE_OPTIONS = SLOT_TYPES.map(type => ({
  value: type,
  label:
    type === 'text'
      ? `${SLOT_TYPE_LABELS[type]}（占 {{Text N}}）`
      : type === 'audio'
        ? `${SLOT_TYPE_LABELS[type]}（附加输入，不占编号）`
        : SLOT_TYPE_LABELS[type],
}));

/** 容器里能放什么：只有图片/视频（文本/音频不参与编号分发，也不来自包）。 */
const PACK_CHILD_OPTIONS = TYPE_OPTIONS.filter(
  item => item.value === 'image' || item.value === 'video',
);

/** 预设在菜单里的值前缀：和槽位类型值区分开，回调里一眼能认出来。 */
const PRESET_VALUE_PREFIX = 'preset:';

/**
 * 带图片插槽预设的「加槽位」选项。
 *
 * 图片这一项带二级：`默认图片`（不套预设，走的还是老路）+ 每个预设。
 * 单独留「默认图片」是为了让作者能加一个完全空白的图片槽位 ——
 * 预设只省文案，不该变成「加图片就必须套一个模板」的强制。
 */
function addSlotOptions(
  presets: ImageSlotPreset[],
  base: {value: string; label: string}[],
) {
  return base.map((item) =>
    item.value !== 'image'
      ? item
      : {
          ...item,
          children: [
            {value: 'image', label: '默认图片（不套预设）'},
            ...presets.map((preset) => ({
              value: `${PRESET_VALUE_PREFIX}${preset.id}`,
              label: preset.name.trim() || '未命名预设',
            })),
          ],
        },
  );
}

/** 顶层「加槽位」菜单：四类槽位 + 一个封装容器。 */
const ADD_SLOT_BASE = [
  ...TYPE_OPTIONS,
  {value: '__pack__', label: '封装（一次选包填多格）'},
];


const STATUS_LABELS: Record<string, string> = {
  draft: '草稿',
  published: '已发布',
  testing: '测试中',
  disabled: '已停用',
};

/**
 * 正在拖什么：**一个槽位**，或者**整个封装**（里面的槽位一起挪）。
 *
 * 用 key 定位比下标稳（重排过程中下标会变）。两件事要分开，因为落点规则不同：
 * 槽位能落到某一行上（插进那一行所属的组），整个封装只能落到「段与段之间」。
 */
type DragState = {kind: 'slot'; key: string} | {kind: 'group'; group: string} | null;

/** 素材选择器的目标：某个槽位，或展示案例。 */
type PickTarget = {target: 'slot'; index: number} | {target: 'demo'; kind: PickKind};

/**
 * 待确认的「设为案例」：确认之后要把这条素材落到哪儿。
 *
 * `target` 决定落点（展示案例 / 某个固定槽位），`index` 与 `label` 是槽位那边的
 * 上下文 —— 确认后要按普通挑素材的同一套逻辑把素材钉进那个槽位。
 */
type PendingCase = {
  asset: PickedAsset;
  target: 'demo' | 'slot';
  index: number;
  label: string;
};

export function SpecWorkspace() {
  /* 模板独立的两级标签筛选：选中的 id 直接进 useSpecs 的查询键，
     切维度/取值就是切一份列表缓存，不会读到上一组的结果。 */
  const [selectedTagIds, setSelectedTagIds] = useState<string[]>([]);
  const templateTags = useTemplateTags('mine');
  const effectiveTagIds = useMemo(
    () => tagRequestIds(templateTags.data ?? [], selectedTagIds),
    [templateTags.data, selectedTagIds],
  );
  /* 按名称 / 状态 / 排序 / 时间范围：与模板库同一套字段，全部进 queryKey 走服务端。 */
  const [listKeyword, setListKeyword] = useState('');
  const [listStatus, setListStatus] = useState('');
  const [listSort, setListSort] = useState<SpecSortKey>('-updatedAt');
  const [listDateField, setListDateField] = useState<SpecDateField>('updatedAt');
  const [listDateFrom, setListDateFrom] = useState('');
  const [listDateTo, setListDateTo] = useState('');
  const listDateRange = useMemo(
    () => localDateRangeToUtc(listDateFrom, listDateTo),
    [listDateFrom, listDateTo],
  );
  /* 起止颠倒 / 非法串时不发日期参数（页面提示，不撞后端 400）。 */
  const listDateParams = listDateRange.invalid
    ? {}
    : {dateField: listDateField, dateFrom: listDateRange.dateFrom, dateTo: listDateRange.dateTo};
  /* 编辑中那份模板的版本 / 线上状态从**未筛选**的列表里找：筛选把当前模板挡在
     列表外时回退成 draft/0，会让「已发布」模板的编辑器又长出「测试发布」按钮。
     没有筛选/标签时与下面的 list 是同一个 queryKey，不额外发请求。 */
  const allList = useSpecs();
  const list = useSpecs(listStatus, effectiveTagIds, {
    keyword: listKeyword,
    sort: listSort,
    ...listDateParams,
  });
  const trash = useTrashedSpecs();
  const specTagMutation = useSpecTagMutations();
  const {
    validate,
    save,
    refreshRevision,
    publish,
    publishTest,
    withdraw,
    disable,
    remove,
    restore,
  } = useSpecMutations();
  // 规格可以指向视频模型，也可以指向图片模型；两组的参数区都由服务端 schema 驱动。
  const videoModels = useModels('video');
  const imageModels = useModels('image');
  const models = useMemo(() => [...videoModels, ...imageModels], [videoModels, imageModels]);

  /* 上限来自后端（编辑页要显示的那个数），不在前端写死。 */
  const limits = useSpecLimits();

  /* 案例池是全员的共享内容：上传 / 把素材转成案例都要 `library:case:write`。
     没有它就不摆「设置案例」—— 后端一定 403，露出来只是让人点一次错。 */
  const canCaseWrite = useCan('library:case:write');

  /* 模板案例（模板封装这套「案例」，不是资产库的案例池）是另一套权限：
     `template_pack:case:read` 才能进案例库，`template_pack:case:write` 才能
     发布 / 编辑 / 下架 / 删除。发布案例还要 `template_pack:publish` ——
     案例快照的是模板内容，没发布权的人不该把它发到公共案例库。 */
  const canTemplateCaseRead = useCan('template_pack:case:read');
  const canTemplateCaseWrite = useCan('template_pack:case:write');
  const canPublishTemplate = useCan('template_pack:publish');
  const canPublishCase = canTemplateCaseWrite && canPublishTemplate;
  /* 词表管理是写操作，沿用既有的建模板权限码（新增权限码会让内置角色失权）。 */
  const canManageTemplateTags = useCan('template_pack:create');

  const [draft, setDraft] = useState<TemplateSpecIn | null>(null);
  /* 保存/发布是异步的：响应回来时要判断「期间用户有没有继续改」。
     闭包里的 `draft` 是点击那一刻的旧值，必须用 ref 读最新草稿。 */
  const draftRef = useRef<TemplateSpecIn | null>(null);
  draftRef.current = draft;
  /*
   * 进编辑时记一份基线，之后每次变化都跟它比。
   *
   * 比的是 `authoredFingerprint`（语义指纹）而不是 `JSON.stringify`：形状差异
   * 不是内容差异 —— `assetId: null` 与没有 `assetId`、`tagIds: []` 与没有它、
   * 缺省字段与显式默认值、键的插入顺序、`revision` 令牌，任何一条都会让
   * 「只点了几下、什么都没改」的模板反复弹「有未保存的修改」。
   *
   * 保存 / 发布成功后基线跟着换（`openDraft` 里）—— 否则刚存完还挂着
   * 「有未保存修改」，用户会以为自己白存了。
   */
  const [baseline, setBaseline] = useState('');
  /** 有未保存改动：只有这时才拦离开。 */
  const dirty = draft !== null && authoredFingerprint(draft) !== baseline;

  /**
   * 进入编辑：设草稿并把当前内容记成基线。
   *
   * **先把提交形态还原成编辑形态**：服务端存的是 `{{Mixed N}}` + `emptyText`
   * 字段（编译契约），正文里没有锚点。不还原的话，作者下次打开只看到一枚
   * 胶囊，那段兜底文案又躲回卡片里，没法在正文里二次编辑 —— 这个功能的
   * 整个意义就没了。`hydrateAnchors` 按「有兜底文案 + 有单张引用」定位，
   * 存量模板不会凭空长出高亮段。
   */
  const openDraft = useCallback((next: TemplateSpecIn) => {
    const restored: TemplateSpecIn = {
      ...next,
      prompt: hydrateAnchors(next.prompt ?? '', next.slots ?? []),
    };
    setDraft(restored);
    setBaseline(authoredFingerprint(restored));
  }, []);

  const [picker, setPicker] = useState<PickTarget | null>(null);
  const [frameSwapOpen, setFrameSwapOpen] = useState(false);
  const [frameSwapVideoKey, setFrameSwapVideoKey] = useState<string | null>(null);
  /* 固定视频槽位按模型参考时长禁用超限素材；允许清单有多款视频模型时取最严：
     min 取最大、max/maxTotal 取最小（未声明模型按 1/15/15 兜底）。 */
  const referenceVideoLimit = useMemo(() => {
    if (!draft) return null;
    const limits = [draft.model, ...(draft.allowedModels ?? [])]
      .map((id) => findModelSpec(models, id))
      .filter((spec): spec is ModelSpec => !!spec && spec.capability === 'video')
      .map((spec) => referenceSecondsFor(spec, 'video'));
    if (limits.length === 0) return null;
    return {
      minSeconds: Math.max(...limits.map((limit) => limit.minSeconds)),
      maxSeconds: Math.min(...limits.map((limit) => limit.maxSeconds)),
      maxTotalSeconds: Math.min(...limits.map((limit) => limit.maxTotalSeconds)),
      declared: limits.some((limit) => limit.declared),
    };
  }, [draft, models]);
  const [uploading, setUploading] = useState(false);
  /* 选了一条还不在案例池里的素材：先问一句再动它。
     「设为案例」= 把这条素材**移出**个人库（普通列表默认不再显示它），
     不是复制一份，所以要让人看见这件事再确认。

     `target` 记着确认之后要把素材落到哪儿：展示案例，还是某个固定槽位。 */
  const [pendingCase, setPendingCase] = useState<PendingCase | null>(null);
  const [drag, setDrag] = useState<DragState>(null);
  /* 拖动时的落点，存成字符串 id（`row:<key>:before` / `box:<group>` / `tail`）：
     每条 dragover 都会重算一次，用字符串才比得动 —— 对象字面量每次都是新引用，
     `setState` 会一路重渲染整列。
     **它只负责高亮**；真正插到哪儿由 drop 那一刻的鼠标位置现算，
     免得「看到的高亮位置」和「实际落点」因为一次没来得及的重渲染而对不上。 */
  const [over, setOver] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const promoteCase = useMutation({
    mutationFn: (pending: PendingCase) => libraryApi.setPurpose(pending.asset.id, 'case'),
    onSuccess: (_row, pending) => {
      if (pending.target === 'demo') {
        setDraft(current => (current ? {...current, demoAssetId: pending.asset.id} : current));
      } else {
        patchSlot(pending.index, {
          assetId: pending.asset.id,
          label: pending.label,
          binding: 'fixed',
        });
      }
      setPendingCase(null);
      toast(
        pending.target === 'demo' ? '已移入案例池并设为展示案例' : '已移入案例池，可随模板发布',
        'success',
      );
    },
    onError: (reason: unknown) => {
      setPendingCase(null);
      fail(reason);
    },
  });

  const busy =
    validate.isPending ||
    save.isPending ||
    publish.isPending ||
    publishTest.isPending ||
    withdraw.isPending ||
    disable.isPending ||
    remove.isPending ||
    restore.isPending ||
    specTagMutation.isPending ||
    uploading ||
    promoteCase.isPending;
  // 契约里 `slots` 是可选的（后端有默认空列表），编辑器一律按非空处理。
  const slots = draft?.slots ?? [];
  const pickerSlot = picker?.target === 'slot' ? slots[picker.index] : undefined;

  /* 结构编辑统一入口：纯变换在 `draftOps`，这里只落 state、播提示、开选择器。 */
  const applyOp = (op: DraftOp) => {
    if (!draft) return;
    const outcome = applyDraftOp(draft, op);
    for (const notice of outcome.notices) toast(notice.message, notice.tone);
    if (!outcome.changed) return;
    setDraft(outcome.draft);
    if (outcome.focusKey) {
      const index = (outcome.draft.slots ?? []).findIndex(
        item => item.key === outcome.focusKey,
      );
      if (index >= 0) setPicker({target: 'slot', index});
    }
  };

  /* 容器名：声明了的用声明的，没声明的按段序回退「封装槽位1/2/…」。
     与模板库共用同一个解析（`groupLabels`），否则作者看到的框名与使用者看到
     的块名可能不是同一个 —— 这类不一致只在别人用的时候被发现。

     依赖整个 `draft`（而不是 `slots` / `draft.groups`）：`slots` 是
     `draft?.slots ?? []` 算出来的，每次渲染都是新数组，放进依赖会让这个 memo
     形同虚设（lint 也会拦）。 */
  const groupNames = useMemo(
    () => groupLabels(draft?.slots ?? [], draft?.groups),
    [draft],
  );

  /** 改容器名。没有这一条就补一条（老草稿 / 刚从 latest 打开时的常态）。 */
  const renameGroup = (group: string, label: string) =>
    applyOp({kind: 'renameGroup', group, label});

  /* 当前模型里「由使用者选」的参数（计费模式）。作者不设它们 —— 写死等于
     替每个使用者决定要不要花积分。提交前会把草稿里残留的这类参数剔掉。 */
  const userSelectableKeys = useMemo(() => {
    // 目录未就绪时模型 schema 读不到，但已知的「使用者参数」仍要剔：
    // 否则老草稿里残留的 billingMode 会在保存时被后端 400 打回。
    const known = ['billingMode'];
    const model = findModelSpec(models, draft?.model);
    const fromCatalog = model?.paramSchema
      ? Object.entries(model.paramSchema)
          .filter(([, field]) => field?.userSelectable === true)
          .map(([key]) => key)
      : [];
    return Array.from(new Set([...fromCatalog, ...known]));
  }, [models, draft?.model]);

  /* 槽位能圈**任意级别**的标签（一级分组 / 二级系列 / 三级具体词）：槽位的标签
     是「圈定候选范围」，不是「打在素材上」，所以不必限叶子 —— 圈一个分组正是
     它的用途。数量按全库算，跟槽位类型无关：这里的用途是「挑范围」，不是
     「看有多少条」。 */
  // 圈候选集时看到的是**成员**（选择器不藏封装成员）→ 计数按成员算。
  const tags = useLibraryTags({ ...viewQuery('all'), includePackMembers: true });
  const tagOptions = useMemo(() => scopeTagOptions(tags.data ?? []), [tags.data]);

  const clear = useCallback(() => {
    setError('');
    setHint('');
  }, []);

  /* 从创意端「已封装，去工作台修改」跳过来会带 ?key=<模板 key>：
     列表拿到数据后自动打开那条模板的编辑态（只试一次，不反复触发；地址栏的
     ?key= 保留，刷新后仍直接回到这条模板）。找不到就明确说一声，别让人停在
     列表上猜。 */
  const [searchParams] = useSearchParams();
  const autoOpenKey = (searchParams.get('key') ?? '').trim();
  const autoOpenTried = useRef<string | null>(null);
  useEffect(() => {
    if (!autoOpenKey || draft) return;
    if (!allList.data) return;
    if (autoOpenTried.current === autoOpenKey) return;
    autoOpenTried.current = autoOpenKey;
    const item = (allList.data.items ?? []).find(entry => entry.key === autoOpenKey);
    if (item) {
      openDraft(fromSpecOut(item));
      clear();
    } else {
      setError(`找不到要打开的模板（${autoOpenKey}）：可能已删除或不属于当前账号`);
    }
  }, [autoOpenKey, draft, allList.data, openDraft, clear]);

  const fail = (reason: unknown) =>
    setError(reason instanceof Error ? reason.message : String(reason));

  /** 返回是否**成功**：离开保护要靠它判断「存住了没有、能不能走」。 */
  const submit = async (
    action: 'validate' | 'save' | 'publish' | 'publishTest',
  ): Promise<boolean> => {
    if (!draft) return false;
    clear();
    try {
      // 剔掉「使用者可选」的参数（计费模式）：它们由用模板的人在模板库选，
      // 作者设了后端会拒。老草稿里可能残留，剔一次省得改个无关字段就被卡住。
      const submitted = authoredFingerprint(draft);
      // 预检、保存、发布消费同一份提交视图：锚点已换成引用，阻断项也针对
      // 真正要提交的文档计算，不再出现「校验 A、提交 B」。
      const view = buildSubmissionView(draft, userSelectableKeys);
      const promptChars = stripAnchors(draft.prompt ?? '').length;
      if (action !== 'save' && promptLimit != null && promptChars > promptLimit) {
        setError(`提示词 ${promptChars} 字，超过该模型的发布上限 ${promptLimit}`);
        return false;
      }
      if (action !== 'save' && view.blockers.length) {
        setError(view.blockers[0]);
        return false;
      }
      if (action === 'validate') {
        const result = await validate.mutateAsync(view.payload);
        toast(`预检通过 · 指纹 ${result.fingerprint.slice(0, 12)}`, 'success');
        return true;
      }
      const saved = await save.mutateAsync(view.payload);
      const afterSave = draftRef.current;
      const saveUnchanged =
        afterSave !== null && authoredFingerprint(afterSave) === submitted;
      if (saveUnchanged) {
        openDraft(fromSpecOut(saved));
      } else {
        // 请求在途时又改了：只推进 revision，保住本地内容与「未保存」状态。
        setDraft(current =>
          current ? {...current, revision: saved.revision ?? current.revision} : current,
        );
      }
      if (action === 'save') {
        toast(
          saveUnchanged
            ? `已保存（第 ${saved.revision} 次修订）`
            : `已保存（第 ${saved.revision} 次修订）；保存期间的新输入还未提交`,
          'success',
        );
        return true;
      }
      const receipt =
        action === 'publishTest'
          ? await publishTest.mutateAsync({
              key: saved.key,
              expectedRevision: saved.revision,
            })
          : await publish.mutateAsync({
              key: saved.key,
              expectedRevision: saved.revision,
            });
      const afterPublish = draftRef.current;
      const publishUnchanged =
        afterPublish !== null && authoredFingerprint(afterPublish) === submitted;
      if (publishUnchanged) {
        openDraft(fromSpecOut(receipt.spec));
      } else {
        setDraft(current =>
          current
            ? {...current, revision: receipt.spec.revision ?? current.revision}
            : current,
        );
      }
      toast(
        action === 'publishTest'
          ? `已生成测试版 v${receipt.version}；切到模板库「测试中」筛选即可测试`
          : publishUnchanged
            ? `已发布 v${receipt.version}`
            : `已发布 v${receipt.version}；发布期间的新输入还未提交`,
        'success',
      );
      return true;
    } catch (reason) {
      /* 409 = 草稿已在别处被改过（别的标签页/设备）。刷新页面等于丢掉屏幕上的
         全部修改，所以这里拉一次最新 revision 后**用本地内容重发一次**：
         用户刚点的就是保存，本地的这份就是他看到的。 */
      if (action === 'save' && isStateChanged(reason) && draft?.key) {
        try {
          const latest = await refreshRevision.mutateAsync(draft.key);
          const retried = await save.mutateAsync(
            buildSubmissionView(
              {...draft, revision: latest.revision},
              userSelectableKeys,
            ).payload,
          );
          openDraft(fromSpecOut(retried));
          toast('草稿已在别处更新，已按最新版本重新保存', 'success');
          return true;
        } catch (retryReason) {
          fail(retryReason);
          return false;
        }
      }
      fail(reason);
      return false;
    }
  };

  /*
   * 离开保护：改过的内容只在当前这一屏，离开就没了。
   *
   * 三个出口都要挡 —— 只挡一个等于没挡（用户从另一个出口走掉，同样白改）：
   * 1. 站内切页面（`useBlocker`，项目用的是 data router，能拦）；
   * 2. 关闭 / 刷新标签页（`beforeunload`，浏览器自己的原生提示）；
   * 3. 左上角「返回模板列表」（自己实现的按钮，跟 1 走同一套确认）。
   */
  const [leaveOpen, setLeaveOpen] = useState(false);
  /** 确认后要执行的那个「离开动作」（返回列表时用；路由切换走 blocker） */
  const leaveAction = useRef<(() => void) | null>(null);

  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  );

  /* 浏览器关标签 / 刷新：只能给原生提示（浏览器不允许自定义文案）。 */
  useEffect(() => {
    if (!dirty) return undefined;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      // 老浏览器靠 returnValue 才弹
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  /* 对话框的来源有两种：路由拦截、点返回按钮。统一成一个入口。 */
  const askLeave = (proceed: () => void) => {
    if (!dirty) {
      proceed();
      return;
    }
    leaveAction.current = proceed;
    setLeaveOpen(true);
  };

  const closeLeave = () => {
    setLeaveOpen(false);
    leaveAction.current = null;
    if (blocker.state === 'blocked') blocker.reset();
  };

  /**
   * 对话框里选了「先存再走」：存完、基线刷新（dirty 变 false），
   * 再把当初被拦下的那次离开放行。
   */
  const saveThenLeave = async (mode: 'save' | 'publish') => {
    const proceed = leaveAction.current;
    setLeaveOpen(false);
    /* 用 `submit` 的返回值判断，**不能**在这之后比 `draft` 与 `baseline`：
       那两个是本次渲染的闭包里捕获的旧值，`submit` 里 setState 不会改它们，
       比出来永远是「还不一样」。 */
    const ok = await submit(mode);
    // 存失败就别走了：内容还在，错误已经贴在吸顶栏上
    if (!ok) {
      leaveAction.current = null;
      if (blocker.state === 'blocked') blocker.reset();
      return;
    }
    leaveAction.current = null;
    if (proceed) proceed();
    else if (blocker.state === 'blocked') blocker.proceed();
  };

  const leaveNow = () => {
    const proceed = leaveAction.current;
    leaveAction.current = null;
    setLeaveOpen(false);
    if (proceed) proceed();
    else if (blocker.state === 'blocked') blocker.proceed();
  };
  const [view, setView] = useState<'list' | 'cases' | 'trash'>('list');
  /* 模板列表分页：每张卡的案例封面都取流 + 悬停播放，一屏铺太多既卡又费内存。 */
  const [listPage, setListPage] = useState(1);
  const [listPageSize, setListPageSize] = useState(10);
  useEffect(() => {
    setListPage(1);
  }, [
    view,
    selectedTagIds,
    listKeyword,
    listStatus,
    listSort,
    listDateField,
    listDateFrom,
    listDateTo,
  ]);
  /** 模板标签词表管理弹窗。 */
  const [tagManagerOpen, setTagManagerOpen] = useState(false);
  /** 「从案例库复用」的案例选择器。 */
  const [casePickerOpen, setCasePickerOpen] = useState(false);
  /** 「发布为案例」的弹窗。 */
  const [publishCaseOpen, setPublishCaseOpen] = useState(false);
  /* 「移进回收站」的二次确认：删除是**不可逆的方向**（虽然能恢复），
     所以要有一层页面内的确认，而不是浏览器的原生弹窗。 */
  const [trashingSpec, setTrashingSpec] = useState<TemplateSpecOut | null>(null);
  /* 「转测试」的二次确认：一旦撤回，**别人**就立刻用不了了，得先讲清影响。 */
  const [withdrawingSpec, setWithdrawingSpec] = useState<TemplateSpecOut | null>(null);
  /* 案例的写操作（发布 / 编辑 / 下架 / 上架 / 删除 / 恢复）。 */
  const caseMutations = useCaseMutations();
  /* 案例库里已有的分类：发布案例时给几个现成的点选。 */
  const caseMeta = useTemplateCases({scope: 'library', pageSize: 100});
  /* 当前这份模板的发布版本：从模板列表缓存里找。找不到（刚建的）就是 0 ——
     案例上记的版本由后端定，这里只是给作者一个「我发的是哪一版」的提示。 */
  const draftVersion = useMemo(
    () => (allList.data?.items ?? []).find(item => item.key === draft?.key)?.currentVersion ?? 0,
    [allList.data, draft?.key],
  );
  /* 编辑器里当前这份模板**线上是什么状态**：同样从列表缓存里找。
     找不到（刚新建、还没进列表）按草稿算 —— 那时「测试发布」本来就该在。
     用它藏掉已发布模板的「测试发布」：已发布的要下线只能走卡片的
     「转测试」（带确认框），编辑器里那颗点了会**无声地**把模板撤成测试中。 */
  const draftStatus = useMemo(
    () => (allList.data?.items ?? []).find(item => item.key === draft?.key)?.status ?? 'draft',
    [allList.data, draft?.key],
  );
  const [error, setError] = useState('');
  const [hint, setHint] = useState('');
  /* 「设为槽位默认描述」菜单：框选正文后弹出来。 */
  const [defaultTextRange, setDefaultTextRange] = useState<{start: number; end: number} | null>(null);
  /* 框选菜单的锚点：编辑器上报选区时一起给（视口坐标），菜单浮在框选的那段字旁。 */
  const [defaultTextPoint, setDefaultTextPoint] = useState<CaretPoint | null>(null);
  const reportTextSelection = (
    range: {start: number; end: number} | null,
    point?: CaretPoint | null,
  ) => {
    setDefaultTextRange(range);
    setDefaultTextPoint(range ? point ?? null : null);
  };
  /* 图片插槽预设：配置页改的是本地存储，不触发当前页重渲染 ——
     关掉配置弹窗时重新读一遍，二级菜单才会立刻出现刚加的预设。 */
  const [presets, setPresets] = useState<ImageSlotPreset[]>(() => loadPresets());
  const [presetConfigOpen, setPresetConfigOpen] = useState(false);
  const patchSlot = (index: number, patch: Partial<SpecSlotIn>) =>
    applyOp({kind: 'patchSlot', index, patch});

  /**
   * 把槽位拖到「第 `at` 个位置之前」，并归入 `group`（空 = 顶层）。
   *
   * `at` 用**移动前**的数组坐标（`at === slots.length` = 放到最后）。
   * 跨组时会改写归属：
   * - **进容器**：`group` 换成容器的、来源换成封装包、绑定换成用户填。
   *   固定的槽位进不来（它钉着一张具体素材，改过来等于把那句话删掉而没人知道），
   *   文本/音频也进不来（不参与编号分发，包里没有它们的位置）。
   * - **出容器**：`group` 清空，**来源保留**。拖出来表示「这一格不再跟那套绑定」，
   *   不表示「不再从包里取」—— 独立槽位的来源在更多设置里可以自己改。
   */
  const moveSlotTo = (key: string, at: number, group: string) =>
    applyOp({kind: 'moveSlot', key, at, group});

  /**
   * 把**整个封装**挪到第 `at` 个位置之前。
   *
   * 成员必须相邻，所以整块搬：从数组里摘掉这一段，再整体插到目标位置。
   * `at` 落在自己这段里面（前后两端之间）= 没动 —— 把它拖到自己的成员之间
   * 没有意义，而且会让相邻性看起来被破坏。
   */
  const moveGroupTo = (group: string, at: number) =>
    applyOp({kind: 'moveGroup', group, at});

  const addSlot = (
    type: SlotType = 'image',
    group = '',
    preset?: ImageSlotPreset,
  ) => applyOp({kind: 'addSlot', type, group, ...(preset ? {preset} : {})});

  /** 菜单值 → 加槽位。`preset:` 开头的是二级里的预设，其余是槽位类型。 */
  const addFromMenu = (value: string, group = '') => {
    if (value.startsWith(PRESET_VALUE_PREFIX)) {
      const preset = presets.find((item) => item.id === value.slice(PRESET_VALUE_PREFIX.length));
      if (preset) addSlot('image', group, preset);
      return;
    }
    addSlot(slotTypeOf(value), group);
  };

  /**
   * 加一个封装容器：默认两个图片槽位。
   *
   * 「封装也是一种槽位，里面可以放别的槽位」—— 使用者只会看到**一个**选包入口，
   * 点一次包按标签把成员分到这几个槽位。默认给两个，是因为「正面 + 三视图」
   * 这类一对是最常见的用法；只要一个也能删掉另一个。
   */
  const addPackGroup = () => applyOp({kind: 'addPackGroup'});

  /**
   * 删掉一组槽位（单个槽位 / 整个封装容器）。
   *
   * 顺序很重要：**先**按新结构重编号（删掉第 1 个，后面的编号整体前移），
   * **再**逐个清掉被删槽位的引用 —— 反过来的话，清理时用的还是旧编号，
   * 会漏掉几条（它们已经变号了）。
   */
  const removeSlots = (keys: string[]) => applyOp({kind: 'removeSlots', keys});

  /**
   * 一行槽位（含拖动落点）。
   *
   * **整行都是放置区**，落点按半区算：鼠标在行上半 → 插到它前面，下半 → 后面。
   * 高亮画在**将要插入的那个位置**（行上方 / 下方那条线），是「松手会插到这里」
   * 的预览，不是「这一行可以放」—— 后者整列都在发光，等于没信息。
   *
   * 目标行的 `group` 决定插进哪儿：容器成员的前后 = 进那个容器，独立槽位的前后
   * = 留在顶层。所以「拖进封装」和「拖出封装」是同一个动作的两侧，不用两个手势。
   */
  const slotRowOf = (slot: SpecSlotIn, index: number, inGroup: boolean) => {
    const group = (slot.group ?? '').trim();
    const edge =
      over === `row:${slot.key}:before`
        ? 'before'
        : over === `row:${slot.key}:after`
          ? 'after'
          : null;
    return (
      <div
        key={slot.key}
        data-slot-key={slot.key}
        className="relative"
        onDragOver={event => {
          if (!drag) return;
          /* 拖的是**整个封装**时，容器里的行不接落点：往外冒泡，交给外面那层
             「这一段」处理。否则把容器拖到自己某个成员行上，会被读成
             「插进这个容器」—— 而它本来就在里面，等于什么都没发生。 */
          if (drag.kind === 'group' && inGroup) return;
          /* 拖到自己身上也要 preventDefault：不然事件冒泡到容器上，
             会被当成「丢进这个封装」，整块框亮起来。松手 = 不动，只是不画线。 */
          event.preventDefault();
          event.stopPropagation();
          const same = drag.kind === 'slot' && drag.key === slot.key;
          const next = same
            ? null
            : `row:${slot.key}:${
                event.clientY - event.currentTarget.getBoundingClientRect().top <
                event.currentTarget.getBoundingClientRect().height / 2
                  ? 'before'
                  : 'after'
              }`;
          setOver(current => (current === next ? current : next));
        }}
        onDrop={event => {
          if (!drag) return;
          if (drag.kind === 'group' && inGroup) return;
          event.preventDefault();
          event.stopPropagation();
          /* 落点按**松手这一刻**的鼠标位置现算，不用 render 时的 `edge`：
             高亮最多晚一帧，插入位置不能晚一帧。 */
          const rect = event.currentTarget.getBoundingClientRect();
          const at = event.clientY - rect.top < rect.height / 2 ? index : index + 1;
          const dragged = drag;
          setOver(null);
          setDrag(null);
          if (dragged.kind === 'group') moveGroupTo(dragged.group, at);
          else moveSlotTo(dragged.key, at, group);
        }}
      >
        {edge === 'before' && <DropLine at="before" />}
        <SlotCard
          slot={slot}
          index={index}
          inGroup={inGroup}
          dragging={drag?.kind === 'slot' && drag.key === slot.key}
          onDragStart={() => setDrag({kind: 'slot', key: slot.key})}
          onDragEnd={() => {
            setDrag(null);
            setOver(null);
          }}
          onPatch={patch => patchSlot(index, patch)}
          onDelete={() => removeSlots([slot.key])}
          onPickAsset={() => setPicker({target: 'slot', index})}
          onFrameSwap={
            slotTypeOf(slot.type) === 'video' &&
            (slot.binding ?? 'user') === 'fixed' &&
            slot.assetId
              ? () => {
                  setFrameSwapVideoKey(slot.key);
                  setFrameSwapOpen(true);
                }
              : undefined
          }
          tagOptions={tagOptions}
          typeOptions={inGroup ? PACK_CHILD_OPTIONS : TYPE_OPTIONS}
          slots={slots}
          prompt={draft?.prompt ?? ''}
        />
        {edge === 'after' && <DropLine at="after" />}
      </div>
    );
  };

  /** 拖动源所在的容器（空 = 顶层）。只有它非空时才需要「移出封装」那个落点。 */
  const draggingGroup =
    drag?.kind === 'slot'
      ? (slots.find(item => item.key === drag.key)?.group ?? '').trim()
      : '';

  const pick = (asset: PickedAsset) => {
    if (!draft || !picker) return;
    if (picker.target === 'demo') {
      setPicker(null);
      // 已经在案例池里的直接引用；否则先确认 —— 这一步会改变素材的可见范围。
      if (asset.purpose === 'case') setDraft({...draft, demoAssetId: asset.id});
      else setPendingCase({asset, target: 'demo', index: 0, label: ''});
      return;
    }
    const id = picker.index;
    const slot = slots[id];
    const label = slot.label?.trim() ? slot.label : asset.name;
    /* 挑了素材 = 钉住了：这个槽位从此是「已固定」。
       别的槽位本来就是这样 —— 素材只能钉在固定槽位上（SlotCard 的「选择素材」
       按钮也只在固定槽位上出现，切回「用户填」会把素材清掉）；文本槽位新增后
       直接弹选择器，原来落在「用户填」上，于是素材钉在一个「用户填」的槽位上，
       后端规则「由用户选择时不能预置 assetId」会让整份草稿存不下去。 */
    /* 固定槽位钉的那条素材会**随模板发布给所有人**——但**文本例外**：
       发布时正文直接抄进提示词（后端 `_inline_fixed_text`），模板里不再有
       这条素材的引用，复用者根本不会去读它，所以不要求它公开可读。
       图 / 视频没法内联，仍然必须先移进案例池或改成团队可见。 */
    if (slotTypeOf(slot.type) !== 'text' && !isPubliclyReadable(asset)) {
      setPicker(null);
      setPendingCase({asset, target: 'slot', index: id, label});
      return;
    }
    patchSlot(id, {
      assetId: asset.id,
      label,
      binding: 'fixed',
    });
    setPicker(null);
  };

  const uploadDemo = async (file: File) => {
    if (!draft) return;
    clear();
    setUploading(true);
    try {
      // 案例与普通素材分开落库：`purpose=case` 让它进案例池（对所有人可读、
      // 不进个人库列表），模板只引用一个 id，不复制字节。
      const asset = file.type.startsWith('video/')
        ? await libraryApi.uploadSourceVideo(file, {purpose: 'case'})
        : await libraryApi.upload(file, 'image', {purpose: 'case'});
      setDraft(current => (current ? {...current, demoAssetId: asset.id} : current));
    } catch (reason) {
      fail(reason);
    } finally {
      setUploading(false);
    }
  };

  /**
   * 提示词里的引用只认**对的东西**，不按「有没有花括号」一刀切。
   *
   * 原来的判据是「花括号变多就拒」：它拦不住真正的问题（拼错的 key 同样只是
   * 一对花括号），却把正确的写法一起拦了 —— 从别处粘一段 `{{slot:image_1}}`
   * 进来，内容完全正确，界面却报「不要手写大括号」，而且写入被拒、`value` 没变，
   * 连重渲染都不触发，粘进去的字以「半截文本」的样子留在框里（看见的和会存的
   * 不是一回事）。
   *
   * 现在按 `promptRefError` 判：key 存在与否、编号有没有手写、花括号闭没闭合。
   * 合法的引用一律收 —— 它与按钮插入的是同一个 token。
   *
   * 返回 `false` 表示**没写进去**，编辑器据此把 DOM 对齐回 `value`。
   */
  const applyPromptText = (text: string): boolean => {
    if (!draft) return false;
    const result = editMainPrompt(draft, text);
    if (!result.ok) {
      setHint(result.hint ?? '');
      return false;
    }
    if (result.draft) setDraft(result.draft);
    setHint(result.hint ?? '');
    return true;
  };

  const chips = draft ? referenceChips(draft) : [];
  /* 正文里框选出的默认描述段悬停时，气泡要说出它属于哪个槽位。
     只取展示名，不重复那段描述文本（唯一真相仍在正文）。 */
  const slotNames = useMemo(
    () =>
      Object.fromEntries(
        (draft?.slots ?? []).map((slot) => [
          slot.key,
          slot.label?.trim() || SLOT_TYPE_LABELS[slotTypeOf(slot.type)],
        ]),
      ),
    [draft?.slots],
  );

  /**
   * 把正文里选中的那段设为某槽位的「默认描述」。
   *
   * **正文是唯一真相来源**：那段文字**原地留在正文里**（加锚点标记，
   * 渲染成高亮），同时成为该槽位的 `emptyText`（= 编译期的未选时文案）。
   * 作者在正文里二次编辑它，`applyPromptText` 会把改动同步回槽位。
   *
   * **旧的那段先摘掉**：同一个槽位只能有一段默认描述 ——
   * 否则正文里留下两段都声称是这个槽位的兜底，编译期用哪段就成了
   * 「看谁先被匹配上」的事。
   */
  const handleAssignDefaultText = (slotKey: string, range: {start: number; end: number}) => {
    if (!draft) return;
    const result = assignPromptDefaultText(draft, slotKey, range);
    if (!result.ok) {
      setHint(result.hint ?? '');
      return;
    }
    if (result.draft) setDraft(result.draft);
    setHint(result.hint ?? '');
    if (result.toast) toast(result.toast, 'success');
    setDefaultTextRange(null);
  };


  /**
   * 取消一段默认描述：摘掉锚点标记、文字留在正文（作者写的字不该凭空消失），
   * 同步清掉槽位的 emptyText。这样指派就可逆了。
   */
  const handleCancelDefaultText = (slotKey: string) => {
    if (!draft) return;
    const result = cancelPromptDefaultText(draft, slotKey);
    if (result.draft) setDraft(result.draft);
    setHint(result.hint ?? '');
    if (result.toast) toast(result.toast, 'success');
    setDefaultTextRange(null);
  };


  /* 提示词上限：**能不能发布**的那个数（执行层，按原文字数比）。
     没取到时显示 `—`，不猜一个数字 —— 猜错了比不显示更糟。 */
  /* 字数上限按**模板模型能力**取：图片是 2000、视频 7000。以前只看视频那一档，
     图片模板到发布才 400。 */
  const imageTemplateModel = findModelSpec(imageModels, draft?.model ?? '');
  const promptLimit = imageTemplateModel
    ? limits.data?.imagePromptExecutionLimit
    : limits.data?.promptExecutionLimit;
  const promptChars = stripAnchors(draft?.prompt ?? '').length;
  const promptOver = promptLimit != null && promptChars > promptLimit;

  /* 移进回收站：先问一句，问的是「这次会发生什么」。
     确认框是页面内的 `ConfirmDialog`（能摊开事实清单），不是浏览器的
     `window.confirm` —— 原生那个样式不受控，还会把整个页面卡住。 */
  const moveToTrash = (item: TemplateSpecOut) => {
    setTrashingSpec(item);
  };

  const confirmTrash = () => {
    const item = trashingSpec;
    if (!item) return;
    setTrashingSpec(null);
    clear();
    remove.mutateAsync(item.key).then(() => toast(`已移进回收站：${item.name}`, 'success'), fail);
  };

  /* 已发布 → 测试中：不新增版本，只是把「其他人能用」收回。 */
  const confirmWithdraw = () => {
    const item = withdrawingSpec;
    if (!item) return;
    /* 上一次操作留下的内联错误/提示先清掉：不然后面这条成功 toast
       旁边还挂着一条旧报错，看起来像这次也失败了。 */
    clear();
    withdraw
      .mutateAsync(item.key)
      .then(() => {
        toast(`已转为测试中：${item.name}`, 'success');
        setWithdrawingSpec(null);
      })
      .catch(fail);
  };

  /**
   * 从案例复用：把案例的配置快照打开成一份**新草稿**。
   *
   * 案例与模板是「快照」关系，不是引用关系 —— 复用出来的模板与案例各自独立，
   * 之后改案例不会影响它，反之亦然。所以 key 与名字都要换成新的：沿用源模板的
   * key 会把别人的模板覆盖掉。
   */
  const reuseCase = (item: TemplateCaseOut) => {
    const base = fromCaseSnapshot(item.config, {
      key: newKey('spec'),
      name: reuseSpecName(item),
    });
    /* 作者私有的固定素材，后端在快照里已经按可见性裁掉了（复用者读不到）。
       这种槽位到这里没有素材，要复用者自己挑一张 —— 提前说一句，
       免得打开一看是空的，以为模板坏了。 */
    const blanks = (base.slots ?? []).filter(
      slot => slot.binding === 'fixed' && !slot.assetId,
    ).length;
    clear();
    setCasePickerOpen(false);
    openDraft({...base, description: item.description || base.description});
    toast(
      blanks > 0
        ? `已复用「${item.name}」，有 ${blanks} 个固定槽位需要自己选素材`
        : `已复用「${item.name}」，可以接着改`,
      'success',
    );
  };

  /**
   * 发布为案例：案例快照的是**服务端已保存的草稿**。
   *
   * 所以先存一遍当前内容 —— 免得发出去的案例里少掉用户还没保存的改动
   * （用户以为发出去的是屏幕上的这一版）。
   */
  const publishCase = async (payload: {name: string; description: string; category: string}) => {
    if (!draft) throw new Error('没有正在编辑的模板');
    const saved = await submit('save');
    if (!saved) throw new Error('模板还没存住（见上方提示），先解决保存的问题');
    await caseMutations.create.mutateAsync({specKey: draft.key, ...payload});
    setPublishCaseOpen(false);
    toast(`已发布为案例「${payload.name}」`, 'success');
  };

  /* ---------- 列表 / 回收站 ---------- */
  if (!draft) {
    const trashed = view === 'trash';
    const rows = (trashed ? trash.data?.items : list.data?.items) ?? [];
    const hasListFilter = Boolean(
      listKeyword.trim().length > 0 ||
        listStatus ||
        selectedTagIds.length > 0 ||
        listDateRange.dateFrom ||
        listDateRange.dateTo,
    );
    const listTotalPages = Math.max(1, Math.ceil(rows.length / listPageSize));
    const safeListPage = Math.min(listPage, listTotalPages);
    const pagedRows = rows.slice(
      (safeListPage - 1) * listPageSize,
      safeListPage * listPageSize,
    );
    const loading = trashed ? trash.isLoading : list.isLoading;
    const listQueryError = trashed ? (trash.isError ? trash.error : null) : (list.isError ? list.error : null);
    /* 三档：模板 / 案例库 / 回收站。
       案例库没有读权限时不摆这一档 —— 后端一定 403，摆出来点了只看到一个空页。 */
    const viewTabs: {value: 'list' | 'cases' | 'trash'; label: string}[] = [
      {value: 'list', label: '模板'},
      ...(canTemplateCaseRead ? [{value: 'cases' as const, label: '案例库'}] : []),
      {value: 'trash', label: '回收站'},
    ];
    return (
      <section className="flex flex-col gap-4">
        {/* 列表态是普通页头；编辑态的标题在编辑器自己的吸顶栏里（跟面包屑、
            动作按钮排在一行），所以页头由这里出，不在外层页面。 */}
        <PageHeader title="模板封装" />
        <div className="flex flex-wrap items-center justify-between gap-2">
          {/* 分段控件：外圈是一层凹槽（软底 + 内描边），选中项是"浮起来的白片"。
              以前是两颗胶囊共享一个圆角边框，选中只换字色 —— 在一排白卡上面几乎看不出
              当前在哪一档。 */}
          <div className="inline-flex items-center gap-0.5 rounded-xl bg-canvas/90 p-0.5 shadow-inset-soft ring-1 ring-inset ring-line-strong">
            {viewTabs.map(tab => (
              <button
                key={tab.value}
                type="button"
                onClick={() => {
                  setView(tab.value);
                  clear();
                }}
                className={cn(
                  'rounded-pill px-3 py-[5px] text-meta transition-all duration-150',
                  view === tab.value
                    ? 'bg-panel font-medium text-ink shadow-thumb'
                    : 'text-ink-mute hover:text-ink-soft',
                )}
              >
                {tab.label}
                {tab.value === 'trash' && (trash.data?.total ?? 0) > 0 && (
                  <span className="ml-1 tabular-nums text-ink-mute">{trash.data?.total}</span>
                )}
              </button>
            ))}
          </div>
          {/* 列表页只有这一个动作，给它实心：整页就一个焦点，不用读字也知道从哪开始。
              「从案例复用」是第二个入口，描边即可 —— 它是**另一种**开始方式，
              不该跟「新建模板」抢同一个权重。 */}
          {!trashed && (
            <div className="flex items-center gap-2">
              <Button variant="primary" onClick={() => openDraft(blankSpec())}>
                <Plus size={14} /> 新建模板
              </Button>
              {canTemplateCaseRead && (
                <Button variant="secondary" onClick={() => setCasePickerOpen(true)}>
                  <FolderInput size={14} /> 从案例复用
                </Button>
              )}
              {canManageTemplateTags && (
                <Button variant="secondary" onClick={() => setTagManagerOpen(true)}>
                  <Tags size={14} /> 管理标签
                </Button>
              )}
            </div>
          )}
        </div>

        {/* 筛选栏：与模板库同一套（按名称 / 状态 / 排序 / 时间范围），全部走服务端。 */}
        {!trashed && view === 'list' && (
          <div className="flex flex-wrap items-center gap-2.5">
            <SearchInput
              value={listKeyword}
              onChange={event => setListKeyword(event.target.value)}
              aria-label="搜索模板"
              placeholder="按名称筛选"
              wrapperClassName="w-56"
            />
            <span className="inline-flex w-[120px]">
              <Select
                aria-label="模板状态"
                options={[
                  {value: '', label: '全部状态'},
                  {value: 'draft', label: '草稿'},
                  {value: 'testing', label: '测试中'},
                  {value: 'published', label: '已发布'},
                  {value: 'disabled', label: '已停用'},
                ]}
                value={listStatus}
                onChange={event => setListStatus(event.target.value)}
                className="h-[30px] w-full"
              />
            </span>
            <span className="inline-flex w-[120px]">
              <Select
                aria-label="排序"
                options={SPEC_SORT_OPTIONS.map(o => ({value: o.value, label: o.label}))}
                value={listSort}
                onChange={event => setListSort(event.target.value as SpecSortKey)}
                className="h-[30px] w-full"
              />
            </span>
            <span className="inline-flex w-[120px]">
              <Select
                aria-label="日期字段"
                options={SPEC_DATE_FIELD_OPTIONS.map(o => ({value: o.value, label: o.label}))}
                value={listDateField}
                onChange={event => setListDateField(event.target.value as SpecDateField)}
                className="h-[30px] w-full"
              />
            </span>
            <TextInput
              type="date"
              aria-label="起始日期"
              value={listDateFrom}
              onChange={event => setListDateFrom(event.target.value)}
              className="h-[30px] w-[136px]"
            />
            <TextInput
              type="date"
              aria-label="结束日期"
              value={listDateTo}
              onChange={event => setListDateTo(event.target.value)}
              className="h-[30px] w-[136px]"
            />
          </div>
        )}
        {!trashed && view === 'list' && listDateRange.invalid && (
          <p role="alert" className="text-micro text-warn-deep">
            起始日期不能晚于结束日期
          </p>
        )}
        {/* 标签筛选条只在模板列表那档出现：案例库、回收站有自己的口径。 */}
        {!trashed && view === 'list' && (
          <SpecTagBar
            tags={templateTags.data ?? []}
            selected={selectedTagIds}
            onChange={setSelectedTagIds}
            busy={templateTags.isLoading}
          />
        )}

        {view === 'cases' ? (
          /* 案例库：另一档内容，口径（公共 / 我的 / 已删除）在面板内部再切一层。 */
          <CaseLibrary onReuse={reuseCase} />
        ) : (
          <>
            {error && <Notice tone="error">{error}</Notice>}
            {loading ? (
              <p className="py-10 text-center text-xs text-ink-mute">正在读取…</p>
            ) : listQueryError ? (
              <ErrorState
                title={trashed ? '回收站加载失败' : '模板列表加载失败'}
                error={listQueryError}
                onRetry={() => void (trashed ? trash.refetch() : list.refetch())}
                retrying={trashed ? trash.isFetching : list.isFetching}
              />
            ) : rows.length === 0 ? (
              /* 「新建模板」按钮就在上方，不用来一段话再说一遍怎么新建 */
              <EmptyState
                title={
                  trashed
                    ? '回收站是空的'
                    : hasListFilter
                      ? '没有符合筛选条件的模板'
                      : '还没有模板'
                }
              />
            ) : (
          /* 卡片而不是表格行：一张模板的"长相"是它的案例封面，列表里也该看得见。
             操作放在卡片脚上，扫一眼就知道哪张能发布、哪张已停用。
             一行 5 个（`lg` 档 3 列过渡）：封面是 9:16，列数再少每张卡就太高。
             5 列下卡片较窄，脚上「打标签」用图标按钮（带 title/aria-label）
             给其余文字按钮让位，五个一行刚好放得下。 */
          <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
            {pagedRows.map(item => (
              <SpecCard
                key={item.id}
                item={item}
                modelLabel={
                  findModelSpec(models, item.draft?.model || item.latest?.model)?.label
                }
                busy={busy}
                trashed={trashed}
                tags={templateTags.data ?? []}
                canTag={canManageTemplateTags}
                onSetTags={(key, tagIds) =>
                  specTagMutation.mutate(
                    {key, tagIds},
                    {
                      onSuccess: () => toast('已更新模板标签', 'success'),
                      onError: fail,
                    },
                  )
                }
                onEdit={() => {
                  openDraft(fromSpecOut(item));
                  clear();
                }}
                onPublish={() =>
                  publish
                    .mutateAsync({key: item.key, expectedRevision: item.revision})
                    .then(result =>
                      toast(
                        /* 停用态走的是同一个接口，但版本号不变（幂等分支）——
                           这时候说「已发布 v1」会让人以为又发了一版。 */
                        item.status === 'disabled'
                          ? `已启用 ${item.name}`
                          : item.status === 'testing'
                            ? `已正式发布 ${item.name} v${result.version}`
                            : `已发布 ${item.name} v${result.version}`,
                        'success',
                      ),
                    )
                    .catch(fail)
                }
                onWithdraw={() => setWithdrawingSpec(item)}
                onDisable={() =>
                  disable
                    .mutateAsync(item.key)
                    .then(() => toast(`已停用 ${item.name}`, 'success'))
                    .catch(fail)
                }
                onRemove={() => moveToTrash(item)}
                onRestore={() =>
                  restore
                    .mutateAsync(item.key)
                    .then(() => toast(`已恢复 ${item.name}`, 'success'))
                    .catch(fail)
                }
              />
            ))}
          </div>
          {rows.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft px-1 pt-2.5 text-meta text-ink-mute">
              <div className="flex items-center gap-3">
                <span>{rows.length} 个模板</span>
                <label className="flex items-center gap-1.5">
                  每页
                  <select
                    aria-label="每页条数"
                    value={listPageSize}
                    onChange={event => {
                      setListPageSize(Number(event.target.value));
                      setListPage(1);
                    }}
                    className="h-7 rounded-lg border border-line bg-panel px-1.5 text-meta text-ink outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
                  >
                    {[10, 20, 40].map(size => (
                      <option key={size} value={size}>
                        {size}
                      </option>
                    ))}
                  </select>
                  条
                </label>
              </div>
              <Pager
                page={listPage}
                totalPages={listTotalPages}
                onChange={setListPage}
                className="border-t-0 px-0 py-0"
              />
            </div>
          )}
          </>
            )}
          </>
        )}

        {/* 图片插槽预设配置：关掉时重新读本地存储，二级菜单立刻出现刚加的预设。 */}
        <ImageSlotPresetModal
          open={presetConfigOpen}
          onClose={() => {
            setPresets(loadPresets());
            setPresetConfigOpen(false);
          }}
        />

        {/* 案例选择器：新建模板流程里的「从案例库复用」入口。 */}
        <CasePickerDialog
          open={casePickerOpen}
          onClose={() => setCasePickerOpen(false)}
          onPick={reuseCase}
        />

        {/* 模板独立词表的管理弹窗：写操作入口由 template_pack:create 把关。 */}
        {tagManagerOpen && (
          <TemplateTagManager
            tags={templateTags.data ?? []}
            onClose={() => setTagManagerOpen(false)}
          />
        )}

        {/* 移进回收站的二次确认：删除这种**方向不可逆**的动作要让用户
            明确点一次，按钮上写着会发生什么（可恢复），不用去猜。 */}
        <ConfirmDialog
          open={trashingSpec !== null}
          title="移进回收站？"
          description={`「${trashingSpec?.name ?? ''}」会移进回收站，随时可以恢复。`}
          details={[
            {label: '模板', value: trashingSpec?.name ?? '—'},
            {label: '影响', value: '不再出现在模板列表里'},
          ]}
          notice="回收站里的模板仍然保留全部配置，恢复后与原来一致。"
          noticeTone="info"
          confirmTone="danger"
          confirmLabel="移进回收站"
          onCancel={() => setTrashingSpec(null)}
          onConfirm={confirmTrash}
        />

        {/* 转测试中的确认：讲清「谁受影响」「之后怎么恢复」，别让人把它
            当成一次普通的保存。 */}
        <ConfirmDialog
          open={withdrawingSpec !== null}
          title="转为测试中？"
          description={`「${withdrawingSpec?.name ?? ''}」会立即从其他人的模板库中移除，作者仍可继续测试。`}
          details={[
            {label: '模板', value: withdrawingSpec?.name ?? '—'},
            {label: '影响', value: '其他用户无法再填表或生成'},
            {label: '作者', value: '仍可在模板库「测试中」筛选下使用'},
          ]}
          notice="不会新增版本；之后点「正式发布」即可恢复所有人可用。"
          noticeTone="warn"
          confirmTone="danger"
          confirmLabel="转为测试中"
          onCancel={() => setWithdrawingSpec(null)}
          onConfirm={confirmWithdraw}
        />
      </section>
    );
  }

  /* ---------- 编辑器 ---------- */
  /* 参数控件由模型声明驱动（中文标签、档位文案都在 `paramControlsFor` 里）：
     以前这里拿 `Object.entries(paramSchema)` 直接渲染，界面上印的是 `durationSec`
     这种英文 key，枚举值也是裸的 `9:16`。

     只给「作者设的」参数 —— 标了 `userSelectable` 的（计费模式）由**使用模板的人**
     在模板库选，作者写死等于替每个使用者决定要不要花积分。 */
  const paramControls = authorParamControls(findModelSpec(models, draft.model));
  const paramOverrides: Record<string, ParamValue> = {};
  for (const [key, value] of Object.entries(draft.params ?? {})) {
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      paramOverrides[key] = value;
    }
  }
  const paramValues = resolveParamValues(paramControls, paramOverrides);
  /* 帧替换相关派生值：固定视频槽 / 用户图片槽 / 现有帧草稿 / 模板级配置。 */
  const frameSlots = slots.filter(slot => !!slot.frame);
  const frameDrafts = frameDraftsFromSlots(slots);
  const fixedVideoSlots = slots.filter(
    slot =>
      slotTypeOf(slot.type) === 'video' &&
      (slot.binding ?? 'user') === 'fixed' &&
      !!slot.assetId,
  );
  const frameImageSlots = slots.filter(
    slot =>
      slotTypeOf(slot.type) === 'image' &&
      (slot.binding ?? 'user') === 'user' &&
      !slot.frame,
  );
  const frameCandidateCount = draft.frameCandidateCount ?? 1;
  const frameImageModel = draft.frameImageModel ?? '';
  const frameImageModelLabel =
    findModelSpec(imageModels, frameImageModel)?.label ?? frameImageModel;
  return (
    <section className="flex flex-col gap-4">
      {/* 操作栏吸顶：槽位一多就要滚很久，保存/发布不该被滚出屏幕。
          `top-[59px]` 让开顶栏那条同为 sticky 的 header，否则会被它盖住。 */}
      <div className="sticky top-[59px] z-20 -mx-1 flex flex-col gap-1.5 border-b border-line-soft bg-panel px-1 py-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* 标题、面包屑、动作按钮排在一行：眼睛扫过一行就知道
              「我在哪、我编辑的是哪个、下一步按哪个」。 */}
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              aria-label="返回模板列表"
              className="flex shrink-0 items-center gap-1 text-lead font-semibold tracking-[.2px] text-ink transition-colors hover:text-primary"
              onClick={() =>
                askLeave(() => {
                  setDraft(null);
                  clear();
                })
              }
            >
              <ChevronLeft size={16} />
              模板封装
            </button>
            <span className="shrink-0 text-body text-ink-mute">/</span>
            <span className="min-w-0 truncate text-body text-ink-soft">
              {draft.name || '未命名模板'}
            </span>
          </div>
          <div className="flex items-center gap-2">
            {/* 「发布为案例」排在最左边：它是**另一种对外动作**（发到公共案例库），
                跟右边三个「改这份模板」的动作不是一回事，挨太近容易被误按。
                没权限就不摆 —— 后端一定 403。 */}
            {canPublishCase && (
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => setPublishCaseOpen(true)}
              >
                <Library size={14} /> 发布为案例
              </Button>
            )}
            {/* 动作的权重必须分开：一页只留一个实心按钮（保存并发布），
                否则几颗长得一样的白按钮并排，用户每次都要读字才知道该点哪个。

                分档靠**有没有填充**分，不靠「有没有边框」——
                以前「预检」是无边框的 ghost，夹在两个有边框的按钮中间，
                看着像贴着的一段说明文字。现在几颗都是按钮，只有
                「保存并发布」是实心的。

                「测试发布」紧挨在「保存并发布」左边：两者都是「存一份并
                暴露出去」，区别只在**给谁看**（只有作者 / 所有人），
                摆在一起才读得出这层关系。

                别把它做成「淡灰色的描边按钮」：那读起来像**禁用**。
                预检只是不改数据，不是不可点。 */}
            <Button variant="secondary" disabled={busy} onClick={() => void submit('validate')}>
              预检
            </Button>
            <Button variant="secondary" disabled={busy} onClick={() => void submit('save')}>
              保存草稿
            </Button>
            {/* 已发布的模板**不画**「测试发布」：那颗按钮不做二次确认，
                点下去会立刻把模板撤成测试中，别人就用不了了。下线只能走
                卡片上的「转测试」（有确认框），这里不给这条无声的捷径。 */}
            {draftStatus !== 'published' && (
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => void submit('publishTest')}
              >
                测试发布
              </Button>
            )}
            <Button variant="primary" disabled={busy} onClick={() => void submit('publish')}>
              保存并发布
            </Button>
          </div>
        </div>
        {/* 错误留在吸顶区：槽位多的时候用户是在页面底部点「保存并发布」的，
            错误留在页首等于没提示（预检失败/发布被拦正是最需要看见的时候）。
            成功提示走浮层 toast（不占文档流）—— 内联横幅出现/消失会顶动下面的表单。 */}
        {error && <Notice tone="error">{error}</Notice>}
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <div className="flex flex-col gap-4">
          <Section title="基本信息">
            <div className="grid gap-3 sm:grid-cols-[1.4fr_1fr]">
              <FormField label="名称" required>
                <TextInput
                  value={draft.name}
                  maxLength={FORM_LIMITS.specName}
                  placeholder="例如：米兰之夜 · 产品替换"
                  onChange={event => setDraft({...draft, name: event.target.value})}
                />
                <span className="self-end font-mono text-micro tabular-nums text-ink-mute">
                  {draft.name.length} / {FORM_LIMITS.specName}
                </span>
              </FormField>
            </div>
            {/* 模型：**一个**多选控件，不是「单选 + 多选」两个。
                这份模板能用哪几款模型、以及先拿哪款，本来就是一件事；拆成两个控件
                会让用户在同一块信息里找两遍，还得出「模型和允许选用的模型不一样」
                这种没法自洽的心智模型。

                **勾选顺序第一个是默认模型**（契约里的 `model`），其余是
                「使用者也可以挑的」那几款（`allowedModels`）。契约里 `model` 必填，
                所以提交时拆成两半 —— 见 `splitModelSelection`。

                顺序即默认序这件事要让人看见：展开列表里已勾的排在最前，
                第一个标「默认」。用户改顺序就改默认，不另设一个下拉。 */}
            <FormField className="mt-3" label="模型" required>
              <ModelPicker
                models={models}
                value={joinModelSelection(draft.model, draft.allowedModels ?? [])}
                onChange={selection => {
                  const {model, allowedModels} = splitModelSelection(selection);
                  setDraft({...draft, model, allowedModels, params: {}});
                }}
              />
            </FormField>
            {paramControls.length > 0 && (
              <ParamFields
                className="mt-3"
                idPrefix="spec-param"
                controls={paramControls}
                values={paramValues}
                onChange={(key, value) =>
                  setDraft({...draft, params: {...draft.params, [key]: value}})
                }
              />
            )}
          </Section>

          <Section
            title="槽位"
            extra={
              <div className="flex items-center gap-1.5">
                {/* 配置入口紧挨着「加槽位」：预设就是在那儿用的，分两处找会漏。 */}
                <button
                  type="button"
                  onClick={() => setPresetConfigOpen(true)}
                  title="配置「加槽位 → 图片」下的预设"
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-panel px-2.5 text-xs font-medium text-ink-soft transition-colors hover:border-line-strong hover:text-ink"
                >
                  <Layers size={12} />
                  图片插槽配置
                </button>
                <AddSlotMenu
                  options={addSlotOptions(presets, ADD_SLOT_BASE)}
                  onAdd={(value) =>
                    value === '__pack__' ? addPackGroup() : addFromMenu(value)
                  }
                />
              </div>
            }
          >
            {/* 三个动作（拖动排序 / 改名称 / 切绑定）**不需要教** ——
                拖动手柄是可见的图标（`title` 里写着「顺序即编号」）、
                展示名是个长得像标题的输入框、切绑定是右侧那个写着
                「用户填 / 已固定」的分段控件。三个都自带解释，
                再摆一行教学条就是同一件事说两遍，还占一行版面。 */}
            {/* 槽位是一列清单，用细线分隔而不是一张张卡片：
                一排小方块缩到 50% 看会糊成一片，分隔线才看得出「几行、每行谁」。 */}
            <div className="flex flex-col gap-2">
              {slots.length === 0 && (
                <p className="rounded-lg border border-dashed border-line-strong bg-panel-soft px-3 py-4 text-meta text-ink-mute">
                  没有槽位。纯提示词的模板不需要素材，从上面的按钮加一个就行。
                </p>
              )}
              {/* 按「独立槽位 / 封装容器」切分渲染：容器里的几格画在一个框里，
                  因为它们在模板库那边只有**一个**选包入口。 */}
              {groupRuns(slots).map(run =>
                run.group === '' ? (
                  slotRowOf(run.members[0].slot, run.members[0].index, false)
                ) : (
                  /* 外面再套一层「这一段」：拖**整个封装**时落点是段与段之间，
                     而框里面全是行，行本身不接这个落点（见 slotRowOf 的 kind 判断）。 */
                  <div
                    key={run.group}
                    data-slot-run={run.group}
                    className="relative"
                    onDragOver={event => {
                      if (drag?.kind !== 'group') return;
                      event.preventDefault();
                      event.stopPropagation();
                      const rect = event.currentTarget.getBoundingClientRect();
                      const next = `run:${run.group}:${
                        event.clientY - rect.top < rect.height / 2 ? 'before' : 'after'
                      }`;
                      setOver(current => (current === next ? current : next));
                    }}
                    onDrop={event => {
                      if (drag?.kind !== 'group') return;
                      event.preventDefault();
                      event.stopPropagation();
                      const rect = event.currentTarget.getBoundingClientRect();
                      const at =
                        event.clientY - rect.top < rect.height / 2
                          ? run.members[0].index
                          : run.members[run.members.length - 1].index + 1;
                      const group = drag.group;
                      setOver(null);
                      setDrag(null);
                      moveGroupTo(group, at);
                    }}
                  >
                    {(over === `run:${run.group}:before` ||
                      over === `before-group:${run.group}`) && (
                      <DropLine at="before" scope="group" />
                    )}
                    <div
                      data-slot-group={run.group}
                      className={cn(
                        'rounded-xl border border-primary-line/50 bg-primary-soft/20 px-2 pb-2 pt-1 transition-shadow',
                        // 拖到框的**下半**（底部按钮那一圈）= 追加到这个容器的末尾
                        over === `box:${run.group}` && 'ring-2 ring-primary/35',
                        // 拖的就是这个封装：淡一档，表示「它正在被搬走」
                        drag?.kind === 'group' && drag.group === run.group && 'opacity-50',
                      )}
                      onDragOver={event => {
                        if (drag?.kind !== 'slot') return;
                        /* 行自己会 `stopPropagation`，所以能走到这里就说明指针在框的
                           **空白处** —— 只有两头：标题栏和底部按钮那一圈。
                           上半是标题栏：那是「插到这个封装**前面**」（另起一格，顶层）；
                           下半是底部：那是「丢进这个封装」（追加到末尾）。

                           以前整块框都算「追加到末尾」，于是「把外面的槽位插到封装
                           前面」在容器排第一时**完全没有落点** —— 它上面没有行可以让
                           你拖到「某一行的下半区」。 */
                        event.preventDefault();
                        const rect = event.currentTarget.getBoundingClientRect();
                        const next =
                          event.clientY - rect.top < rect.height / 2
                            ? `before-group:${run.group}`
                            : `box:${run.group}`;
                        setOver(current => (current === next ? current : next));
                      }}
                      onDrop={event => {
                        if (drag?.kind !== 'slot') return;
                        event.preventDefault();
                        const rect = event.currentTarget.getBoundingClientRect();
                        const before = event.clientY - rect.top < rect.height / 2;
                        const key = drag.key;
                        setOver(null);
                        setDrag(null);
                        if (before) {
                          // 插到容器的第一个成员**之前**，但归**顶层**（group 空）
                          moveSlotTo(key, run.members[0].index, '');
                          return;
                        }
                        const last = run.members[run.members.length - 1];
                        moveSlotTo(key, last.index + 1, run.group);
                      }}
                    >
                    <div className="flex items-center gap-1.5 px-1 py-1">
                      <span
                        draggable
                        data-group-handle={run.group}
                        onDragStart={event => {
                          event.stopPropagation();
                          setDrag({kind: 'group', group: run.group});
                        }}
                        onDragEnd={() => {
                          setDrag(null);
                          setOver(null);
                        }}
                        title="拖动整个封装（里面的槽位一起移动）"
                        className="flex shrink-0 cursor-grab items-center text-ink-mute transition-colors hover:text-ink active:cursor-grabbing"
                      >
                        <GripVertical size={12} />
                      </span>
                      <Layers size={13} className="text-primary" aria-hidden />
                      <input
                        /* 容器名：和槽位的展示名同一套交互 —— 平时像一行标题，
                           hover / 聚焦才显出边框（「看着像文本、点进去能改」）。
                           **边框隐形**是必须的：这里一显眼，整块就看不出
                           「这是个可以改名的标题」，会以为是个输入框表单。 */
                        value={
                          draft?.groups?.find(item => item.key === run.group)?.label ?? ''
                        }
                        placeholder={groupNames.get(run.group) ?? ''}
                        maxLength={FORM_LIMITS.specGroupLabel}
                        aria-label="封装名称"
                        onChange={event => renameGroup(run.group, event.target.value)}
                        className={cn(
                          'min-w-0 max-w-[11rem] rounded-md border border-transparent bg-transparent px-1.5 py-1 text-meta font-medium text-ink outline-none transition-colors',
                          'hover:border-line-soft focus:border-primary-line focus:bg-panel focus:ring-2 focus:ring-primary/70',
                          'placeholder:text-ink-mute',
                        )}
                      />
                      <span className="text-micro text-ink-mute">
                        {run.members.length} 个槽位 · 使用者选一次包，一起填好
                      </span>
                      <button
                        type="button"
                        title="删除整个封装槽位（连同里面的槽位）"
                        onClick={() => removeSlots(run.members.map(item => item.slot.key))}
                        className="ml-auto rounded-md p-1 text-ink-mute transition-colors hover:bg-danger-soft hover:text-danger"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    <div className="divide-y divide-line-soft border-t border-primary-line/30">
                      {run.members.map(({slot, index}) => slotRowOf(slot, index, true))}
                    </div>
                    <div className="mt-1 flex justify-end">
                      <AddSlotMenu
                        options={addSlotOptions(presets, PACK_CHILD_OPTIONS)}
                        onAdd={value => addFromMenu(value, run.group)}
                      />
                    </div>
                    </div>
                    {over === `run:${run.group}:after` && <DropLine at="after" scope="group" />}
                  </div>
                ),
              )}
              {/* 拖的是容器里的槽位时，末尾单给一个「放到封装外面」的位置。
                  没有它，「容器是最后一段」就拖不出去 —— 后面没有行可以当落点，
                  而这一格在视觉上又确实在框里。 */}
              {draggingGroup !== '' && (
                <div
                  data-drop-tail="1"
                  onDragOver={event => {
                    event.preventDefault();
                    setOver(current => (current === 'tail' ? current : 'tail'));
                  }}
                  onDrop={event => {
                    if (drag?.kind !== 'slot') return;
                    event.preventDefault();
                    const key = drag.key;
                    setOver(null);
                    setDrag(null);
                    moveSlotTo(key, slots.length, '');
                  }}
                  className={cn(
                    'rounded-lg border border-dashed px-3 py-2 text-center text-micro transition-colors',
                    over === 'tail'
                      ? 'border-primary bg-primary-soft text-primary-deep'
                      : 'border-line-strong text-ink-mute',
                  )}
                >
                  拖到这里移出封装（放在最后）
                </div>
              )}
            </div>
            {frameSlots.length > 0 && (
              <div
                data-testid="frame-config-summary"
                className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-line-soft bg-panel-soft px-2.5 py-2 text-meta text-ink-soft"
              >
                <span className="font-medium text-ink">帧替换</span>
                <span>{frameSlots.length} 帧</span>
                <span>候选数 {frameCandidateCount}</span>
                <span>生图模型 {frameImageModelLabel || '未选择'}</span>
              </div>
            )}
          </Section>
        </div>

        <div className="flex flex-col gap-4 lg:sticky lg:top-[112px]">
          {/* 提示词这一块只留**一个标题**，不套整条板块外壳。
              它是这一页真正在写的东西，和下面「展示案例」不是同级信息。
              「+ 文本素材」也去掉了：左栏「槽位」板块的加号菜单已经能加
              任意类型（含文本），同一个动作摆两个入口，用户还得判断
              哪个才是"正确"的。 */}
          <div className="rounded-2xl border border-line bg-panel p-4">
            {/* 这一页真正在写的东西，字阶与「展示案例」的分区标题同级（lead）——
                以前用 meta，比次级分区还小，扫一眼先看到「展示案例」，层次反了。
                仍只是一行字，不套整条标题带。 */}
            <p className="mb-2 flex items-center gap-2 text-lead font-semibold tracking-[.2px] text-ink">
              <span className="h-3.5 w-[3px] rounded-full bg-primary" />
              提示词
            </p>
            <div className="relative">
              <PromptBox
                value={draft.prompt ?? ''}
                chips={chips}
                slotNames={slotNames}
                /* 两条写入路径（手打 / 按钮与 @）走**同一个**校验：
                   合法的引用与按钮插入的是同一个 token，没有理由区别对待。 */
                onChange={applyPromptText}
                onInsert={applyPromptText}
                onSelectionChange={reportTextSelection}
              />
              {/* 「设为槽位默认描述」菜单：框选正文里的一段就弹出来。
                  菜单贴着提示词框 —— 作者的注意力在那段文字上，
                  菜单飘到别处就得再找一次「刚才框的是哪段」。 */}
              <DefaultTextMenu
                slots={draft.slots ?? []}
                range={defaultTextRange}
                point={defaultTextPoint}
                prompt={draft.prompt ?? ''}
                onPick={handleAssignDefaultText}
                onCancel={handleCancelDefaultText}
                onDismiss={() => setDefaultTextRange(null)}
              />
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {hint && <p className="text-meta text-warn-deep">{hint}</p>}
              {/* 字数是一门**约束**（超了发不出去），不是解释，必须留着。
                  显示的是**能不能发布**的上限（执行层，按原文字数比），
                  不是存草稿的上限 —— 后者是 20000，照着它写等于白写。
                  数字从后端取（`/template-specs/limits`），前端不再抄一份。 */}
              <span
                className={cn(
                  'ml-auto font-mono text-micro tabular-nums',
                  promptOver ? 'text-danger-deep' : 'text-ink-mute',
                )}
              >
                {promptChars} / {promptLimit ?? '—'}
              </span>
            </div>

          </div>

          <Section
            title="展示案例"
          >
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <DemoCase
                  assetId={draft.demoAssetId ?? null}
                  onClear={() => setDraft({...draft, demoAssetId: null})}
                />
              </div>
              {/* 动作放在它作用的东西旁边：案例在左边，「设置案例」在右边，
                  不用把眼睛从卡片内容挪到标题栏去找按钮。

                  没有 `library:case:write` 就不出现：三个入口（上传 / 选图 / 选视频）
                  都会改案例池，后端一律 403 —— 露出来只是让人点一次错。
                  已有案例照样能看（卡片在左边），只是不能换。 */}
              {canCaseWrite && (
                <DemoMenu
                  disabled={busy}
                  onUpload={() => fileRef.current?.click()}
                  onPickImage={() => setPicker({target: 'demo', kind: 'image'})}
                  onPickVideo={() => setPicker({target: 'demo', kind: 'video'})}
                />
              )}
            </div>
            <input
              ref={fileRef}
              type="file"
              accept="image/*,video/*"
              className="hidden"
              onChange={event => {
                const file = event.target.files?.[0];
                event.target.value = '';
                if (file) void uploadDemo(file);
              }}
            />
          </Section>
        </div>
      </div>

      <AssetPicker
        open={picker !== null}
        kind={
          picker?.target === 'demo'
            ? picker.kind
            : slotTypeOf(pickerSlot?.type ?? 'image')
        }
        /* 出「我的素材 / 案例池」两档的场合：
           - 选展示案例：案例不进普通列表，没有这一档作者传过的案例第二次就挑不到；
           - 挑图 / 视频固定素材：挑了就是钉住，钉住的那条要**随模板公开**，
             公开的素材就在案例池里。
           文本槽位不给这一档：正文发布时会抄进提示词，不存在可见性问题。 */
        casePool={
          picker !== null &&
          (picker.target === 'demo' || slotTypeOf(pickerSlot?.type ?? 'image') !== 'text')
        }
        title={
          picker?.target === 'demo'
            ? '选择展示案例'
            : slotTypeOf(pickerSlot?.type ?? 'image') === 'text'
              ? undefined
              : '选择固定素材'
        }
        /* 槽位的标签就是候选集范围：封装页挑固定素材时也要收窄，
           否则作者能选到模板使用者那边根本看不到的东西。 */
        tagIds={picker?.target === 'slot' ? (pickerSlot?.tagIds ?? []) : []}
        durationLimit={
          picker?.target === 'slot' &&
          slotTypeOf(pickerSlot?.type ?? 'image') === 'video'
            ? referenceVideoLimit
            : undefined
        }
        selected={
          picker === null
            ? []
            : picker.target === 'demo'
              ? [draft.demoAssetId ?? ''].filter(Boolean)
              : [slots[picker.index].assetId ?? ''].filter(Boolean)
        }
        onClose={() => setPicker(null)}
        onToggle={pick}
      />

      {/* 把一条普通素材变成案例：要说清「不是复制一份」，否则作者会以为素材
          还在自己库里的老位置，回头找不到就当成丢了。 */}
      <Modal
        open={pendingCase !== null}
        onClose={() => setPendingCase(null)}
        title="把这条素材设为案例"
        width={460}
      >
        <div className="flex flex-col gap-3 px-4.5 py-4">
          {/* 先把它要动的是哪一条摆出来：文件名一长，混在正文里就看不见了。
              平时素材列表里也是这么一条一行，形状认得出来。 */}
          <div className="flex items-center gap-2 rounded-lg border border-line-soft bg-panel-soft px-2.5 py-2">
            <FolderInput size={14} className="shrink-0 text-ink-mute" aria-hidden />
            <span className="min-w-0 flex-1 truncate text-body text-ink" title={pendingCase?.asset.name}>
              {pendingCase?.asset.name}
            </span>
          </div>

          {/* 后果逐条列。原来是一整段：读到第三句，第一句已经忘了。 */}
          <ul className="flex flex-col gap-1.5 text-body leading-relaxed text-ink-soft">
            <li className="flex gap-2">
              <span className="mt-[8px] size-[5px] shrink-0 rounded-full bg-ink-mute/45" />
              <span className="min-w-0">
                移入<span className="font-medium text-ink">案例池</span>
                ：{pendingCase?.target === 'slot' ? '所有复用这个模板的人' : '模板库的所有人'}
                都能看到它
              </span>
            </li>
            <li className="flex gap-2">
              <span className="mt-[8px] size-[5px] shrink-0 rounded-full bg-ink-mute/45" />
              <span className="min-w-0">不再出现在你的个人素材列表里</span>
            </li>
            <li className="flex gap-2">
              <span className="mt-[8px] size-[5px] shrink-0 rounded-full bg-ink-mute/45" />
              <span className="min-w-0">素材只有一份，不是复制一份</span>
            </li>
          </ul>

          {/* 这是**读者猜不到**的两件事（既有模板受不受影响、能不能反悔），
              不是复述上面的话 —— 收成一条注脚。
              用「分隔线 + 弱化文字」而不是 `Notice`：Notice 的底色和描边跟输入框
              是同一套语言，摆在弹窗里会被读成「这里能填」。 */}
          <p className="border-t border-line-soft pt-3 text-meta leading-relaxed text-ink-mute">
            已经在别处用到的模板不受影响；之后也可以改回普通素材。
          </p>

          <div className="flex justify-end gap-2 pt-1">
            <Button onClick={() => setPendingCase(null)}>取消</Button>
            <Button
              variant="primary"
              loading={promoteCase.isPending}
              onClick={() => pendingCase && promoteCase.mutate(pendingCase)}
            >
              确认设为案例
            </Button>
          </div>
        </div>
      </Modal>

      {/* 离开前的三选一。**一个出口一套**，别只挡返回按钮 ——
          从浏览器后退、点侧边栏切页面走的是另一条路，那条不挡等于白做。 */}
      <Modal
        open={leaveOpen || blocker.state === 'blocked'}
        onClose={closeLeave}
        title="还有未保存的修改"
        width={440}
      >
        <div className="flex flex-col gap-3 px-4.5 py-4">
          <p className="text-body leading-relaxed text-ink-soft">
            这些修改只存在当前页面，离开就没了。
          </p>

          {/* 两条「先存再走」是推荐路径：并排摆在一起、占满整行 ——
              它们回答的是同一个问题（存下来），只是存成哪一种。 */}
          <div className="flex flex-col gap-2">
            <Button
              variant="primary"
              block
              disabled={busy}
              onClick={() => void saveThenLeave('publish')}
            >
              保存并发布
            </Button>
            <Button block disabled={busy} onClick={() => void saveThenLeave('save')}>
              保存草稿后离开
            </Button>
          </div>

          {/* 「不保存」那一侧的决定收到底部一行：左边是留下（退路），
              右边是放弃（危险）。四个按钮平铺成一个菜单时，用户得
              从头读到尾才知道哪个是退路。 */}
          <div className="mt-1 flex items-center justify-between border-t border-line-soft pt-3">
            {/* 两个都用**带描边**的样子：它们各自是一个动作，不是一段文字。
                用 ghost（`border-transparent`）会被读成可点的文字链接，
                危险的那个还会因为只剩红色而显得比「留在这一页」更像主按钮。 */}
            <Button variant="secondary" disabled={busy} onClick={closeLeave}>
              留在这一页
            </Button>
            <Button
              variant="secondary"
              className="border-danger-line text-danger hover:border-danger hover:bg-danger-soft hover:text-danger"
              disabled={busy}
              onClick={leaveNow}
            >
              不保存，直接离开
            </Button>
          </div>
        </div>
      </Modal>

      {/* 「发布为案例」弹窗：发布的是**这份模板当前内容的一份快照**，
          提交前会先把模板存一遍（见 `publishCase`）。 */}
      <PublishCaseDialog
        open={publishCaseOpen}
        spec={{
          key: draft.key,
          name: draft.name,
          version: draftVersion,
          slotCount: slots.length,
          model: draft.model,
        }}
        categories={caseMeta.data?.categories ?? []}
        onClose={() => setPublishCaseOpen(false)}
        onSubmit={publishCase}
      />

      {/* 图片插槽预设配置。编辑器与列表是两个独立的 render 分支，
          按钮只在编辑器里，所以这里也要挂一份（关掉时刷新二级选项）。 */}
      <ImageSlotPresetModal
        open={presetConfigOpen}
        onClose={() => {
          setPresets(loadPresets());
          setPresetConfigOpen(false);
        }}
      />

      {frameSwapOpen && (
        <FrameSwapModal
          open={frameSwapOpen}
          onClose={() => {
            setFrameSwapOpen(false);
            setFrameSwapVideoKey(null);
          }}
          videoSlots={fixedVideoSlots}
          imageSlots={frameImageSlots}
          frames={frameDrafts}
          candidateCount={frameCandidateCount}
          imageModel={frameImageModel}
          models={imageModels}
          initialVideoSlotKey={frameSwapVideoKey ?? undefined}
          onSave={payload => {
            applyOp({
              kind: 'replaceFrames',
              videoSlotKey: payload.videoSlotKey,
              frames: payload.frames,
              candidateCount: payload.candidateCount,
              imageModel: payload.imageModel,
            });
            setFrameSwapOpen(false);
            setFrameSwapVideoKey(null);
          }}
        />
      )}
    </section>
  );
}

/**
 * 插入位置的提示线：拖动时画在「松手会插到这里」的那条缝上。
 *
 * 用绝对定位跨在行的上/下边缘，不占版面 —— 占位的话整列会在拖动时抖一下，
 * 而抖动的代价是用户以为拖错了。`pointer-events-none` 是必须的：这条线正好
 * 压在行的命中区边缘，能收事件的话会让另一半区的判定闪断。
 */
function DropLine({at, scope = 'row'}: {at: 'before' | 'after'; scope?: 'row' | 'group'}) {
  return (
    <span
      aria-hidden
      data-drop-line={at}
      data-drop-scope={scope}
      className={cn(
        'pointer-events-none absolute inset-x-0 z-10 h-[3px] rounded-full bg-primary',
        'shadow-ring',
        at === 'before' ? '-top-[5px]' : '-bottom-[5px]',
      )}
    />
  );
}

/** 展示案例：没设就明说没有，不要拿渐变块冒充缩略图。 */
function DemoCase({assetId, onClear}: {assetId: string | null; onClear: () => void}) {
  const detail = useLibraryDetail(assetId);
  if (!assetId) {
    return (
      <div className="flex h-40 flex-col items-center justify-center gap-2 rounded-xl border border-line bg-canvas/40 shadow-well">
        <span className="grid size-9 place-items-center rounded-full bg-panel text-ink-mute ring-1 ring-inset ring-line-soft">
          <ImageOff size={15} />
        </span>
        <span className="text-meta text-ink-mute">暂无案例</span>
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-line-soft bg-panel-soft p-2">
      {/* 视频只给封面 + 播放按钮，点开才取流；封面一直有，不会出现黑块。 */}
      <AssetPreview assetId={assetId} className="h-44 w-full rounded-lg" />
      <div className="mt-2 flex items-center justify-between gap-2 px-1">
        <p className="truncate text-meta text-ink-soft">
          {detail.data?.name ?? assetId.slice(0, 8)}
        </p>
        <button
          type="button"
          onClick={onClear}
          className="shrink-0 text-meta text-ink-mute transition-colors hover:text-danger"
        >
          移除案例
        </button>
      </div>
    </div>
  );
}

/** 分区卡片：左侧色条 + 标题。色条统一用主色 —— 颜色留给**状态**用
 *  （固定的槽位是绿的、用户填的是蓝的），不再拿颜色给区块编号，
 *  否则一屏里五根不同颜色的条，抢的是「状态」的注意力。 */
function Section({
  title,
  hint,
  extra,
  meta,
  children,
}: {
  title: string;
  hint?: string;
  extra?: ReactNode;
  /** 标题右边的状态位（字数、计数）：右对齐，排在操作下面 */
  meta?: ReactNode;
  children: ReactNode;
}) {
  return (
    // 分区卡片：标题单独做成一条"带子"（浅底 + 下边线），内容区是白的。
    // 以前标题和内容同一片白，四块卡片只剩四根 1px 边框在区分——缩到 50% 看，
    // 整页就是四块一样的方块。有带子之后，眼睛能先认出「这是哪一块」，再读内容。
    <div className="relative rounded-2xl border border-line bg-panel">
      {/* 标题带子的圆角靠它自己那层裁（`rounded-t-2xl`），整张卡片不用
          `overflow-hidden` —— 提示词里的 @ 候选面板要从卡片里浮出去，
          被裁掉的话用户只看到输入框闪一下、什么也没出现。 */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-2xl border-b border-line-soft bg-gradient-to-r from-panel-soft to-panel px-4 py-2.5">
        <h3 className="flex items-center gap-2 text-lead font-semibold tracking-[.2px] text-ink">
          <span className="h-3.5 w-[3px] rounded-full bg-primary" />
          {title}
          {hint && <span className="font-normal text-ink-mute">· {hint}</span>}
        </h3>
        {(extra || meta) && (
          <div className="flex flex-col items-end gap-1">
            {extra && <div className="flex flex-wrap items-center gap-1">{extra}</div>}
            {meta && (
              <div className="font-mono text-micro tabular-nums text-ink-mute">{meta}</div>
            )}
          </div>
        )}
      </div>
      <div className="p-4">{children}</div>
    </div>
  );
}

/**
 * 模板卡片（列表页）。
 *
 * 用卡片而不是表格行：一张模板的"长相"是它的案例封面，表格里这条信息全丢了，
 * 一排十一行看起来像数据库导出。操作放在卡片脚上 —— 扫一眼就知道哪张能发布。
 */
function SpecCard({
  item,
  modelLabel,
  busy,
  trashed,
  tags,
  canTag,
  onSetTags,
  onEdit,
  onPublish,
  onWithdraw,
  onDisable,
  onRemove,
  onRestore,
}: {
  item: TemplateSpecOut;
  /** 模型的友好名（目录里的 label）。**卡片上不印 id** —— 模板库那边显示的是
      这个名字，同一个模型在两个页面叫法不同只会让人以为不是同一个。 */
  modelLabel?: string;
  busy: boolean;
  trashed: boolean;
  /** 模板独立词表：卡片上的标签名与打标选项都从它查。 */
  tags: TagOut[];
  canTag: boolean;
  onSetTags: (key: string, tagIds: string[]) => void;
  onEdit: () => void;
  onPublish: () => void;
  onWithdraw: () => void;
  onDisable: () => void;
  onRemove: () => void;
  onRestore: () => void;
}) {
  const slotCount = item.draft?.slots?.length ?? item.latest?.slots?.length ?? 0;
  const model = item.draft?.model || item.latest?.model || '';  /* 悬停态挂在整张卡上（不是封面那个 button）：脚上的状态与操作也算「鼠标在这张卡上」，
     视频不该因为鼠标压到下面几行就断掉。 */
  const [hovering, setHovering] = useState(false);
  const [tagging, setTagging] = useState(false);
  const [tagIds, setTagIds] = useState<string[]>([]);
  /* 面板开着时列表被刷新：勾选要跟着服务端走，否则「保存标签」会用旧值
     覆盖别人刚加的标签。 */
  useEffect(() => {
    if (tagging) setTagIds(item.tagIds ?? []);
  }, [tagging, item.tagIds]);
  const stats = useMemo(() => tags as unknown as LibraryTagStatOut[], [tags]);
  const byId = useMemo(() => new Map(stats.map((tag) => [tag.id, tag])), [stats]);
  const labels = (item.tagIds ?? [])
    .map((id) => byId.get(id))
    .filter((tag): tag is LibraryTagStatOut => Boolean(tag));
  /* 维度不可打标：只列二级取值（TagOut 没有 childCount，depth 最可靠）。 */
  const tagSelectOptions = useMemo(
    () => tagsAtDepth(stats, 2).map((tag) => ({ value: tag.id, label: tagLabel(tag) })),
    [stats],
  );
  return (
    <div
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      className={cn(
        // 卡片是「浮起来的一层」：静止就有一线投影，悬停再抬半像素。
        // 只描边的话，浅色封面与白底会连成一片（案例图经常是浅色），
        // 卡片边界得靠投影与封面内描边一起撑住。
        'group flex flex-col overflow-hidden rounded-2xl border border-line-soft bg-panel',
        'transition-all duration-200',
        'hover:border-line-strong',
      )}
    >
      <button
        type="button"
        onClick={onEdit}
        disabled={trashed}
        className="relative block w-full disabled:cursor-default"
      >
        {/* 9:16：库里案例视频全是竖版（720×1280 / 1080×1920），16:9 的
            封面上下一裁就只剩中间一条。 */}
        <CaseCover
          assetId={item.demoAssetId}
          seed={item.key}
          className="aspect-[9/16] w-full"
          hoverPlay
          active={hovering}
        />
        <span
          aria-hidden
          className="pointer-events-none absolute inset-0 rounded-t-2xl ring-1 ring-inset ring-black/[.04]"
        />
        <span className="absolute left-2 top-2">
          {trashed ? (
            <Chip tone="danger">回收站</Chip>
          ) : (
            <Chip
              tone={
                item.status === 'published'
                  ? 'ok'
                  : item.status === 'disabled' || item.status === 'testing'
                    ? 'warn'
                    : 'default'
              }
              className="backdrop-blur-sm"
            >
              {STATUS_LABELS[item.status] ?? item.status}
            </Chip>
          )}
        </span>
        {!trashed && item.currentVersion > 0 && (
          <span className="absolute right-2 top-2 rounded-full bg-black/40 px-1.5 py-0.5 text-micro font-medium leading-[14px] text-white/95 backdrop-blur-sm">
            v{item.currentVersion}
          </span>
        )}
      </button>

      <div className="flex min-w-0 flex-1 flex-col gap-0.5 px-3 pt-2.5">
        <button
          type="button"
          onClick={onEdit}
          disabled={trashed}
          className="truncate text-left text-body font-medium text-ink transition-colors hover:text-primary disabled:cursor-default disabled:hover:text-ink"
        >
          {item.name}
        </button>
        <p className="flex items-center gap-1.5 truncate text-meta text-ink-mute">
          {trashed ? (
            `删除于 ${item.deletedAt ? new Date(item.deletedAt).toLocaleString() : '—'}`
          ) : (
            <>
              <span className="shrink-0 tabular-nums">{slotCount} 个槽位</span>
              {model && (
                <>
                  <span className="shrink-0 text-line-strong">·</span>
                  {/* 目录里还认得出这个模型时显示友好名，认不出（已下线 / 目录没拉到）
                      就照实显示 id —— 那时 id 是唯一能定位问题的线索。 */}
                  <span className="truncate text-ink-soft" title={model}>
                    {modelLabel || model}
                  </span>
                </>
              )}
            </>
          )}
        </p>
        {labels.length > 0 && (
          <div className="flex flex-wrap gap-1 pt-0.5">
            {labels.slice(0, 3).map((tag) => (
              <span
                key={tag.id}
                title={tagLabel(tag)}
                className="max-w-[92px] truncate rounded-xs bg-primary-soft px-1.5 py-[1px] text-micro text-primary-deep"
              >
                {tag.name}
              </span>
            ))}
            {labels.length > 3 && (
              <span className="rounded-xs bg-panel-soft px-1.5 py-[1px] text-micro text-ink-mute">
                +{labels.length - 3}
              </span>
            )}
          </div>
        )}
      </div>

      {/* 脚上的动作随状态 3～5 个：「编辑」+ 状态动作（草稿「发布」、
          已发布「转测试 + 停用」、测试中「发布 + 停用」、已停用「启用」）
          + 「打标签」+「删除」。都是**按钮**，不是一行文字链接。
          以前是 11px 无边框的裸文字（`px-1.5 py-1`），既没有可点面积的暗示，
          几个又同样弱 ——「编辑」是蓝字、「删除」是灰字，剩下的分不出轻重。
          现在统一成 `size="sm"` 的小按钮（与全局 Button 同一种形状），
          差别只靠字色与 hover 的底色表达。 */}
      {/* 5 列下卡片内宽约 215px，5 个按钮要塞进一行，靠两处收紧：
          gap 1（4px）与按钮 px-1.5（比默认 px-2.5 每个省 8px，5 个共 40px）。
          不换行 + shrink-0：宁可挤也不让「删除」孤零零掉到第二行。 */}
      <div className="mt-2 flex items-center gap-1 border-t border-line-soft px-2 py-2 [&>button]:shrink-0 [&>button]:px-1.5">
        {trashed ? (
          <Button
            size="sm"
            icon={<RotateCcw size={11} />}
            disabled={busy}
            onClick={onRestore}
          >
            恢复
          </Button>
        ) : (
          <>
            <Button
              size="sm"
              className="text-primary hover:border-primary-line hover:bg-primary-soft hover:text-primary-deep"
              onClick={onEdit}
            >
              编辑
            </Button>
            {/* 已发布的卡片上**不画「发布」**：那种状态下再点一次，用户以为
                是在更新线上版本，实际只是幂等重发。更新走编辑器里的
                「保存并发布」，卡片上只留「转测试」（收回其他人的使用权）。

                「发布」与「启用」是同一个动作（`POST /publish`），但说的不是
                一回事：发布 = 把当前草稿冻结成新版本（测试中→正式公开）；
                启用 = 把下架的模板放回去。

                以前停用态**整个按钮都不画**（`status !== 'disabled'` 才显示），
                于是下架的模板只剩「编辑」和「删除」—— 想放回去没有任何入口，
                是条死胡同。 */}
            {item.status === 'published' ? (
              <>
                <Button size="sm" disabled={busy} onClick={onWithdraw}>
                  转测试
                </Button>
                <Button
                  size="sm"
                  className="hover:border-warn-line hover:bg-warn-soft hover:text-warn-deep"
                  disabled={busy}
                  onClick={onDisable}
                >
                  停用
                </Button>
              </>
            ) : (
              <>
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={onPublish}
                  title={
                    item.status === 'testing'
                      ? '正式发布：所有模板库用户可用'
                      : undefined
                  }
                >
                  {item.status === 'disabled' ? '启用' : '发布'}
                </Button>
                {item.status === 'testing' && (
                  <Button
                    size="sm"
                    className="hover:border-warn-line hover:bg-warn-soft hover:text-warn-deep"
                    disabled={busy}
                    onClick={onDisable}
                  >
                    停用
                  </Button>
                )}
              </>
            )}
            {canTag && (
              /* 图标按钮：5 列下卡片内宽约 256px，5 个文字按钮要 284px，
                 会把「删除」挤到第二行。图标省下 48px，其余按钮仍是文字。
                 名字放在 title / aria-label 里，悬浮可读、读屏可懂。 */
              <Button
                size="sm"
                icon={<Tag size={12} />}
                className="px-1.5"
                aria-label="打标签"
                title="打标签"
                aria-pressed={tagging}
                disabled={busy}
                onClick={() => {
                  /* 打开时把服务端当前的标签带进来，取消就等于什么都没改。 */
                  setTagIds(item.tagIds ?? []);
                  setTagging((value) => !value);
                }}
              />
            )}
            <Button
              size="sm"
              className="ml-auto hover:border-danger-line hover:bg-danger-soft hover:text-danger"
              disabled={busy}
              onClick={onRemove}
            >
              删除
            </Button>
          </>
        )}
      </div>

      {tagging && !trashed && (
        <div className="border-t border-line-soft px-2 py-2">
          <MultiSelect
            options={tagSelectOptions}
            value={tagIds}
            onChange={setTagIds}
            placeholder="选择取值标签"
            emptyText="还没有可打标的取值标签"
            searchable
            ariaLabel={`${item.name} 的标签`}
          />
          <div className="mt-2 flex justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setTagging(false)}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={busy}
              onClick={() => {
                onSetTags(item.key, tagIds);
                setTagging(false);
              }}
            >
              保存标签
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
