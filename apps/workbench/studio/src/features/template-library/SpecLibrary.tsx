import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Play, Plus, Rocket } from 'lucide-react';
import { KIND_LABEL } from '@/entities/library/model/types';
import { useLibraryPack } from '@/entities/library/api/library.queries';
import { AssetChip } from '@/entities/library/ui/AssetChip';
import { CaseCover } from '@/entities/library/ui/CaseCover';
import { PackGroupPicker } from './PackGroupPicker';
import { SlotMediaPicker } from './SlotMediaPicker';
import { FrameSlotPanel } from './FrameSlotPanel';
import { frameSelectionError } from './frameBatches';
import { useGenerateImage } from '@/entities/image/api/image.api';
import { useModels } from '@/entities/model/api/model.queries';
import { findModelSpec } from '@/entities/model/model/types';
import { referenceSecondsFor } from '@/entities/model/model/referenceLimits';
import {
  isUserSelectable,
  paramControlsFor,
  paramDisplayText,
  resolveParamValues,
  type ParamValue,
} from '@/entities/model/lib/paramForm';
import { useCreateTask } from '@/entities/task/api/task.queries';
import {
  usePublishedSpecs,
  useSpecCompile,
  useSpecEstimatedCost,
  useSpecEstimatedCostModels,
  useSpecMutations,
  useTemplateTags,
} from '@app/entities/template-spec/api/spec.queries';
import type { LibraryStatus } from '@app/entities/template-spec/api/spec.queries';
import {
  localDateRangeToUtc,
  SPEC_DATE_FIELD_OPTIONS,
  SPEC_SORT_OPTIONS,
  type SpecDateField,
  type SpecSortKey,
} from '@app/entities/template-spec/model/specFilters';
import type {
  FrameBatchOut,
  SpecCompileOut,
  SpecSlotOut,
  TemplateCostEstimateOut,
  TemplateCostModelsOut,
  TemplateSpecOut,
} from '@/shared/api/schema';
import { AssetPicker, type PickedAsset } from '@app/features/template-specs/AssetPicker';
import { ApiError, errorHttpStatus } from '@/shared/api/types';
import { confirmStillValid } from './submitGuard';
import { slotTypeOf } from '@app/features/template-specs/specDraft';
import { ParamFields } from '@/entities/model/ui/ParamFields';
import {
  Button,
  Chip,
  ConfirmDialog,
  BottomActionBar,
  EmptyState,
  ErrorState,
  Modal,
  Pager,
  SearchInput,
  Segmented,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatCny, formatDate, formatDateTime } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import { useMediaQuery } from '@/shared/hooks/useMediaQuery';
import { useStickyFitHeight } from '@/shared/hooks/useStickyFitHeight';
import { toSubmitPayload } from '@app/features/generation-form/taskPayload';
import { useGenerationSubmit } from '@app/features/generation-form/useGenerationSubmit';
import type { GenerateImagePayload, ImageJob } from '@/entities/image/model/types';
import type { CreateTaskPayload, VideoTask } from '@/entities/task/model/types';
import { modelChoiceOptions, resolveModelChoice } from './modelChoice';
import { buildGenerateConfirm } from './generateConfirm';
import {
  DEFAULT_RANDOMNESS,
  RANDOMNESS_DESCRIPTION,
  RANDOMNESS_LABEL,
  displaySlotValues,
  type ManualSlotValues,
  type RandomnessMode,
  type SlotFillMode,
} from './randomness';
import {
  buildCompilePayload,
  buildFillPlan,
  distributePack as planPackDistribution,
} from './fillPlan';
import { SpecTagBar } from '@app/features/template-specs/SpecTagBar';
import { templateTagLabel } from '@app/features/template-specs/specTagUtils';
import { tagRequestIds } from '@/shared/lib/tagSelection';
import { useSessionStore } from '@/shared/access/session';

/** `POST /generations/image` 的结果有 `name`，`POST /tasks` 的结果有 `title`。 */
function isImageJob(result: VideoTask | ImageJob): result is ImageJob {
  return 'name' in result;
}

/**
 * 模板库（填表）：左边选模板，右边就地填素材 → 生成。
 *
 * 与「模板规格」的分工：那边**定表**（槽位、提示词、模型），这边**填表**（挑素材、
 * 可选地改写可编辑段），提交后走 `compile` → `POST /tasks`。所以本页不出现任何
 * 模板编辑控件 —— 要改模板回规格页；这里只有「填」和「生成」，外加作者本人把
 * 自己的测试中模板一键转为正式发布（发布不依赖填表内容，由后端校验把关）。
 *
 * 页面不做规则校验：数量上下限、素材可读性、编号展开都在服务端。
 * 这里只把「还缺哪几个槽位」算出来禁用按钮 —— 那是提交前置条件，不是业务规则。
 */

/* 类型名与卡片上的类型标签同源：都是资产库的 kind。别再写一份本地表 ——
   漏掉一项时页面上会直接印出英文（真机截到过）。 */
const TYPE_LABEL: Record<string, string> = KIND_LABEL;

/** 空帧选择：稳定引用，避免 useMemo 依赖每次渲染都变。 */
const NO_FRAME_SELECTIONS: Record<string, string> = {};

function maxOf(slot: SpecSlotOut): number {
  return slot.maxCount ?? 1;
}

/**
 * 展示案例：作者上传/选的样例图或视频。
 *
 * 没设就明写「暂无案例」，不摆渐变块冒充缩略图 —— 那会让人以为模板带图。
 * 它是**纯展示**字段（存在草稿里、不进发布快照），所以这里只读、不可交互。
 */
/**
 * 模板卡片：案例封面 + 压在图上的名称 + 模板标签胶囊 + 一行模型。
 *
 * 名称压在封面底部而不是另起一行：卡片是「挑图」，图应该占满视觉重心，文字只做
 * 标注。版本号反而放右上角 —— 它是作者关心的东西，不该占掉选模板时的注意力。
 */
function TemplateCard({
  item,
  selected,
  onSelect,
  modelLabel,
  tagLabels,
  disabled = false,
}: {
  item: TemplateSpecOut;
  selected: boolean;
  onSelect: () => void;
  /** 模型的**友好名**（目录里的中文名）。拿不到就退回 id。 */
  modelLabel?: string;
  /** 由 `item.tagIds` 经词表映射出的**全路径**标签（父 / 名）。 */
  tagLabels: string[];
  /** 看得见但选不了（别人的测试中模板）。卡片仍然渲染：让人知道自己有这一张。 */
  disabled?: boolean;
}) {
  /* 悬停态挂在**整张卡**上：封面只占卡片上半截，鼠标落在名称/标签那一带时
     视频区收不到 mouseenter，看起来就是「这张卡不会动」。 */
  const [hovering, setHovering] = useState(false);
  return (
    <button
      type="button"
      onClick={onSelect}
      /* 用 `aria-disabled` 而不是 `disabled`：原生禁用会把卡片变成不可聚焦、
         也不能点 —— 那样单击连「为什么点不进去」都说不出来。 */
      aria-disabled={disabled}
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      className={cn(
        // 三层深度的中间那层：卡片静止时也有一线投影（告诉眼睛"这是浮在页面上的"），
        // 悬停抬起半像素并加深，选中的用蓝色投影而不是只描一圈边 —— 只描边在
        // 一排白卡里几乎看不出来（尤其是缩略图把边压满的时候）。
        'group flex flex-col items-stretch min-w-0 rounded-2xl border bg-panel p-1.5 text-left transition-all duration-200',
        selected
          ? 'border-primary bg-primary-soft/20 shadow-pop ring-2 ring-primary/45'
          : 'border-line-soft hover:border-line-strong',
        disabled && 'cursor-not-allowed hover:border-line-soft',
      )}
    >
      {/* 显式 w-full + shrink-0：这层是卡片里第一个 flex item，某些 Edge 内核
          不会把 flex column 的 align-items:stretch 应用到含 aspect-ratio 的子树，
          于是它宽度算成 0，下面 absolute 的封面跟着全塌（图片其实早已解码成功）。
          钉死宽度并禁止压缩，任何内核都按卡片内容宽度渲染。 */}
      <div className="relative w-full shrink-0 overflow-hidden rounded-xl">
        {/* 禁用态只把**封面**调暗，不整卡 opacity：整卡半透明会把名称、作者、
            「仅作者可测试」和「测试中」徽标一起压到读不清 —— 而这几处正是解释
            「为什么点不进去」的地方。 */}
        <CaseCover
          assetId={item.latest?.demoAssetId ?? item.demoAssetId}
          seed={item.key}
          /* 窄屏单列时封面比例收到 4:3：4:5 在 390px 下是 447px 高的一块占位，
             把首屏整块让给了封面，模板名与规格要滚半屏才看得到。
             宽屏是两列三列，封面窄一些，比例维持 4:5。 */
          className={cn('aspect-[4/3] w-full shrink-0 sm:aspect-[4/5]', disabled && 'opacity-60')}
          hoverPlay
          active={hovering && !disabled}
        />
        {/* 状态徽标压在封面左上角：这一张能不能用，比它长什么样更要紧。 */}
        {item.status === 'testing' && (
          <span className="absolute left-2 top-2 rounded-pill bg-warn-soft px-1.5 py-0.5 text-micro font-medium text-warn-deep ring-1 ring-inset ring-warn-line">
            测试中
          </span>
        )}
      </div>

      <div className="flex flex-col gap-1.5 px-1.5 pb-1.5 pt-2.5">
        {/* 标题放在纸面上而不是压在封面里：浅色封面上的白字经常读不清，
            而挑模板时第一眼要找的就是名字。 */}
        <div className="flex min-w-0 items-center justify-between gap-2">
          <div
            className="min-w-0 flex-1 truncate text-body font-medium text-ink"
            title={item.name}
          >
            {item.name}
          </div>
          <span
            className="shrink-0 max-w-[45%] truncate text-micro leading-6 text-ink-mute"
            title={`作者：${item.ownerName || item.ownerId || '未知'}`}
          >
            作者 · {item.ownerName || item.ownerId || '未知'}
          </span>
        </div>
        {/* 卡片下方只摆模板标签，不再摆插槽状态（待填 N / 纯提示词 / 图片·视频）：
            那些说的是「这张表要填什么」，只有点进去才用得上；标签说的是
            「这张模板归哪几档」，才是挑模板时该看的。样式与素材库卡片一致，
            最多 4 枚，超出用 +N —— 再多会把卡片撑得参差。没有标签就不占这一行。 */}
        {tagLabels.length > 0 && (
          <div className="flex min-h-[19px] flex-wrap items-center gap-1">
            {tagLabels.slice(0, 4).map((label, index) => (
              <span
                key={`${label}-${index}`}
                title={label}
                className="inline-flex max-w-full items-center rounded-pill border border-line-soft bg-panel-soft px-1.5 py-px text-xs leading-tight text-ink-soft"
              >
                <span className="max-w-[110px] truncate">{label}</span>
              </span>
            ))}
            {tagLabels.length > 4 && (
              <span className="shrink-0 text-micro text-ink-mute">
                +{tagLabels.length - 4}
              </span>
            )}
          </div>
        )}
        {/* 禁用态必须说出来**为什么**：只把卡片调暗，用户会以为它在加载。 */}
        {disabled && (
          <span className="text-micro text-ink-mute">仅作者可测试</span>
        )}
        <span
          className="text-micro text-ink"
          title="从模板库提交的生成尝试，含失败与进行中"
        >
          模板使用次数——{item.usageCount}
        </span>
        {/* 固定一行展示两个日期：首次发布为空也显示占位（`—`），
            不隐藏这一行 —— 隐藏会让卡片高度随数据变化而抖动。 */}
        <div className="flex items-center justify-between gap-2 text-micro text-ink-mute">
          <span
            className="min-w-0 truncate"
            title={
              item.firstPublishedAt
                ? `首次发布 ${formatDateTime(item.firstPublishedAt)}`
                : '首次发布 —'
            }
          >
            首次发布 {item.firstPublishedAt ? formatDate(item.firstPublishedAt) : '—'}
          </span>
          <span
            className="shrink-0 tabular-nums"
            title={`最近更新 ${formatDateTime(item.updatedAt)}`}
          >
            更新 {formatDate(item.updatedAt)}
          </span>
        </div>
        {/* `mt-auto`：一行里卡片的 chip 数量不同时会换行成一两行，不推到底的话
            底栏会各自停在不同高度，一排看过去参差。 */}
        <div className="mt-auto flex items-center justify-between gap-2 border-t border-line-soft pt-1.5">
          <span className="min-w-0 truncate text-micro text-ink-mute">
            {/* 模型显示**友好名**而不是裸 id（`libtv-wan3-replacement` 这种
                id 是给编译器看的，使用者看不懂）。拿不到目录条目时退回 id。 */}
            {modelLabel ?? item.latest?.model ?? '—'}
          </span>
          <span
            className={cn(
              'flex shrink-0 items-center rounded-xs px-1.5 py-[1px] text-micro font-medium transition-colors',
              selected
                ? 'bg-primary text-white'
                : 'bg-panel-soft text-ink-soft ring-1 ring-inset ring-line-soft group-hover:bg-primary-soft group-hover:text-primary group-hover:ring-primary-line',
            )}
          >
            v{item.currentVersion}
          </span>
        </div>
      </div>
    </button>
  );
}

/**
 * 右栏那一行预估：`近 30 天预估 ¥12.34（3 次成功任务，跨模型、跨版本，含折算）`。
 *
 * 口径必须写进括号里，读者才知道这个数离「当前选择」有多远：
 *   - model      当前模型 + 当前版本，不需要额外说明；
 *   - model_key  当前模型样本不够，放宽到同模型所有版本 → 跨版本；
 *   - version    当前版本样本不够，放宽到该版本所有模型 → 跨模型；
 *   - key        连版本一起放宽 → 跨模型、跨版本（没指定模型时只有跨版本）。
 * 折算过的金额是积分按比例换算的，带着误差。没有样本、端口没接（mock 环境）
 * 都是同一句话 —— 不编造金额，也不摆 ¥0。
 */
function estimatedCostText(
  estimate: TemplateCostEstimateOut | undefined,
  modelRequested: boolean,
): string {
  if (!estimate || estimate.scope === 'insufficient' || estimate.amountFen == null) {
    return '近 30 天样本不足，暂无预估';
  }
  const scopeText =
    estimate.scope === 'key'
      ? modelRequested
        ? '跨模型、跨版本'
        : '跨版本'
      : estimate.scope === 'version' && modelRequested
        ? '跨模型'
        : estimate.scope === 'model_key'
          ? '跨版本'
          : '';
  const extras = [scopeText, (estimate.convertedShare ?? 0) > 0 ? '含折算' : ''].filter(Boolean);
  return `近 30 天预估 ${formatCny(estimate.amountFen)}（${estimate.samples ?? 0} 次成功任务${
    extras.length > 0 ? `，${extras.join('，')}` : ''
  }）`;
}

/**
 * 多模型模板的右栏文案：`近 30 天预估 ¥12.34–¥20.00（2 个模型，7 次成功任务，含跨版本）`。
 *
 * 每个模型各算一份（后端不做跨模型回退），这里只取覆盖到样本的模型求最小/最大。
 * 有模型样本不足时写「覆盖 N/M 个模型」，不把缺样本的模型算进区间，也不拿
 * 别的模型的价格冒充它。
 */
function estimatedCostRangeText(
  data: TemplateCostModelsOut | undefined,
  totalModels: number,
): string {
  const covered = (data?.models ?? []).filter(item => item.amountFen != null);
  if (covered.length === 0) return '近 30 天样本不足，暂无预估';
  const amounts = covered.map(item => item.amountFen as number);
  const min = Math.min(...amounts);
  const max = Math.max(...amounts);
  const amountText = min === max ? formatCny(min) : `${formatCny(min)}–${formatCny(max)}`;
  const samples = covered.reduce((sum, item) => sum + (item.samples ?? 0), 0);
  const coverage =
    covered.length === totalModels
      ? `${totalModels} 个模型`
      : `覆盖 ${covered.length}/${totalModels} 个模型`;
  const extras = [
    covered.some(item => item.scope === 'model_key') ? '含跨版本' : '',
    covered.some(item => (item.convertedShare ?? 0) > 0) ? '含折算' : '',
  ].filter(Boolean);
  return `近 30 天预估 ${amountText}（${coverage}，${samples} 次成功任务${
    extras.length > 0 ? `，${extras.join('，')}` : ''
  }）`;
}

/** 右栏分区：标题一行 + 内容；分区之间用细线，不再套一层边框盒。 */
function PanelSection({
  title,
  extra,
  children,
}: {
  title: string;
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-2.5 border-t border-line-soft pt-3.5 first:border-t-0 first:pt-0">
      <div className="flex items-center justify-between gap-2">
        {/* 3px 色标与封装页的分区标题同源：整页只有「标题栏 / 分区」这两级用彩色，
            其余一律灰阶 —— 层次靠这个对比撑起来，不靠更多颜色。 */}
        <h2 className="flex items-center gap-1.5 text-lead font-semibold tracking-[.2px] text-ink">
          <span className="h-2.5 w-[3px] rounded-full bg-primary" />
          {title}
        </h2>
        {extra}
      </div>
      {children}
    </section>
  );
}

export function SpecLibrary() {
  /* 标签筛选留在组件 state（不进 URL）：模板库是填表入口，筛选只是这次浏览的
     视角，不该变成可以分享/回退的页面状态。 */
  const [selectedTagIds, setSelectedTagIds] = useState<string[]>([]);
  /* 已发布 / 测试中：两个**集合**，不是同一次查询的过滤条件。默认已发布 ——
     使用者真正能用的只有这一档；测试中是作者自己试用的入口。 */
  const [libraryStatus, setLibraryStatus] = useState<LibraryStatus>('published');
  /* 只看自己的：已发布 / 测试中两个档位共用；服务端按 owner 过滤（一页上限 100 条，
     前端筛会漏掉排在后面的本人模板）。 */
  const [onlyMine, setOnlyMine] = useState(false);
  /* 排序与时间筛选：状态留在组件里（同标签筛选，不进 URL）。 */
  const [sort, setSort] = useState<SpecSortKey>('-updatedAt');
  const [dateField, setDateField] = useState<SpecDateField>('updatedAt');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  /* 分页：模板多时避免一次渲染全部卡片（每张卡都带案例封面与悬停取流）。 */
  const [pageSize, setPageSize] = useState(12);
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState('');
  const [ownerKeyword, setOwnerKeyword] = useState('');
  const dateRange = useMemo(
    () => localDateRangeToUtc(dateFrom, dateTo),
    [dateFrom, dateTo],
  );
  /* 起止颠倒/非法串时不发日期参数（页面提示，不撞后端 400）。 */
  const dateParams = dateRange.invalid
    ? {}
    : {dateField, dateFrom: dateRange.dateFrom, dateTo: dateRange.dateTo};
  const currentUserId = useSessionStore(s => s.subject.id);
  const tagsQuery = useTemplateTags('published', libraryStatus);
  const tags = useMemo(() => tagsQuery.data ?? [], [tagsQuery.data]);
  /* 界面上可以「维度 + 取值」同时高亮，但请求只发二级取值。 */
  const effectiveTagIds = useMemo(
    () => tagRequestIds(tags, selectedTagIds),
    [tags, selectedTagIds],
  );
  /* 筛选与分页都发后端：模板库不再只拉第 1 页 100 条。 */
  const published = usePublishedSpecs(effectiveTagIds, libraryStatus, {
    sort,
    ...dateParams,
    mine: onlyMine,
    keyword,
    ownerKeyword,
    page,
    pageSize,
  });
  /* 测试中的模板只有作者能填：别人的卡片看得见（知道自己有模板在测试），
     但选中它毫无意义 —— 后端对非所有者也不给详情，填表填不出东西。 */
  const canUse = useCallback(
    (item: TemplateSpecOut) =>
      item.status !== 'testing' || item.ownerId === currentUserId,
    [currentUserId],
  );
  const compile = useSpecCompile();
  const {publish} = useSpecMutations();
  const createTask = useCreateTask();
  const navigate = useNavigate();
  const generateImage = useGenerateImage();
  const videoModels = useModels('video');
  const imageModels = useModels('image');

  /* 窄屏：标签筛选收进弹层（见下面那个 Modal）。测试环境没有 matchMedia，
     这里传 fallback=false —— 按桌面布局算，用例里的标签行才还在 DOM 里。 */
  const isNarrow = useMediaQuery('(max-width: 639px)', false);
  const [filterOpen, setFilterOpen] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  /* 使用者手动挑的素材。值的 `undefined` = 「没动过这个槽位」；
     `[]` = 明确挑空。两种状态不能混（清空操作要能盖掉旧值）。 */
  const [values, setValues] = useState<ManualSlotValues>({});
  /* 使用者对「运行时参数」的选择（计费模式等）。跟素材选择分开存：
     素材是这次填的，计费模式是这次选的 —— 换模板时两者都要重来。 */
  const [userChoices, setUserChoices] = useState<Record<string, ParamValue>>({});
  /* 可选槽位的「填法」：挑素材，还是直接改写提示词里那一格。
     两张表分开存：切回「选素材」时原来挑的素材要还在（只是不提交），
     改过的文案也不清空 —— 想退回作者原话只能靠自己改回去，
     这里偷偷清掉等于让「我刚才写的话」凭空消失。 */
  const [slotModes, setSlotModes] = useState<Record<string, SlotFillMode>>({});
  const [slotTexts, setSlotTexts] = useState<Record<string, string>>({});
  /* 帧替换：选中的候选帧（帧槽 key → 候选 id）与当前批次快照（提交校验/确认框用）。
     用 scope 标记所属模板/版本：切模板时直接派生为空，不靠 effect 回写（effect 会在
     子组件从 sessionStorage 恢复 selections 之后把新值冲掉）。 */
  const [frameState, setFrameState] = useState<{
    scope: string;
    selections: Record<string, string>;
    batch: FrameBatchOut | null;
  }>({scope: '', selections: {}, batch: null});
  const [picker, setPicker] = useState<string | null>(null);
  /* 使用者挑的模型。作者声明了「允许选用的模型」时才有得挑；清单为空 = 只有
     固定模型（老模板），页面上连下拉都不出现。空串 = 还没挑（用固定模型）。 */
  const [chosenModel, setChosenModel] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  /* 一键发布的失败原因：单独存，不覆盖生成按钮上面的错误条。 */
  const [publishError, setPublishError] = useState('');
  /* 随机性三档：随机（模型改写可选槽位的默认描述文案）/ 均衡（作者写好的兜底文案）/
     自定义（使用者自己挑素材或改写那一格）。默认均衡 —— 这是「我只给关键素材」
     的常见用法，而且均衡档下右栏最干净（不摆一堆填不了的槽位）。 */
  const [randomness, setRandomness] = useState<RandomnessMode>(DEFAULT_RANDOMNESS);
  /* 二次确认：生成是要花钱的动作（积分加速更甚），按下之前先把这次会发生
     什么摊开写清楚 —— 「确定吗？」等于让人盲按。 */
  const [confirming, setConfirming] = useState(false);

  const submission = useGenerationSubmit<
    CreateTaskPayload | GenerateImagePayload,
    VideoTask | ImageJob
  >({
    submit: payload =>
      'title' in payload
        ? createTask.mutateAsync(payload)
        : generateImage.mutateAsync(payload),
    onError: message => {
      setError(message);
      setConfirming(false);
      // 错误条在右栏底部，正填着表的人未必看得到；提交失败也要弹一下。
      toast(message, 'error');
    },
  });

  /* 右栏的高度上限：不写死「视口减几」，量它自己站在哪儿。
     页面刚打开时它还没吸住（上面顶着「模板库」标题），自然位置比吸顶位置低，
     只按吸顶位置算上限就会把底边顶出视口 —— 用户看到的正是「滚动到顶部右栏被遮一点」。
     右栏是数据回来才挂的，所以上限交给回调 ref：面板一挂上就量一次。 */
  const {ref: asideRef, maxHeight: asideMaxHeight} = useStickyFitHeight();
  /* 窄屏才渲染底栏：桌面右栏已经有同一个按钮，不能同时出现两份。 */
  const isDesktop = useMediaQuery('(min-width: 1280px)');

  /* 服务端分页：items 已是当前页；关键词 / 封装人 / 标签 / 日期 / mine 全部由后端过滤，
     前端不再对前 100 条做本地筛选或切片。 */
  const items = useMemo(() => published.data?.items ?? [], [published.data]);
  const total = published.data?.total ?? items.length;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages);
  /* 筛选/状态/排序变化回到第一页；总数变少时页码跟着回收。 */
  useEffect(() => {
    setPage(1);
  }, [keyword, ownerKeyword, onlyMine, selectedTagIds, dateFrom, dateTo, libraryStatus, dateField, sort]);
  useEffect(() => {
    setPage(current => Math.min(current, totalPages));
  }, [totalPages]);
  /* 词表 id → 全路径显示名。卡片只拿映射结果，不各自查词表。 */
  const tagLabelById = useMemo(
    () => new Map(tags.map(tag => [tag.id, templateTagLabel(tag)])),
    [tags],
  );
  const hasActiveFilter =
    keyword.trim().length > 0 ||
    ownerKeyword.trim().length > 0 ||
    onlyMine ||
    selectedTagIds.length > 0 ||
    Boolean(dateRange.dateFrom || dateRange.dateTo);
  /* 已选标签的全路径名：窄屏筛选收进弹层后，按钮上得写清楚筛了什么 ——
     收起也要看得见自己筛了什么（与资产库 C4 同一口径）。 */
  const selectedTagSummary = useMemo(
    () =>
      selectedTagIds
        .map(id => tagLabelById.get(id))
        .filter((label): label is string => !!label)
        .join(' / '),
    [selectedTagIds, tagLabelById],
  );

  /* 选中的模板被筛选隐藏时**保留右栏**：回退到 `items[0]` 会把正在填的表
     换成另一个模板（effect 依赖 focused），用户只是搜了一下就丢了填写。
     记住最后一次展示的 key，筛选暂时隐身时仍用它。
     自动选中只挑**能用**的：测试中且不是自己的卡片挑进去也填不了。 */
  const allItems = items;
  const lastShownKey = useRef<string | null>(null);
  /* 服务端分页后选中的模板可能不在当前页、筛选也可能让当前页为空：记住最后一次展示的那一份，
     翻页或筛选时右栏不跟着跳走（清空筛选后仍可回到它）。 */
  const lastShownSpec = useRef<{
    spec: TemplateSpecOut;
    status: LibraryStatus;
    mine: boolean;
  } | null>(null);
  const snapshot = lastShownSpec.current;
  const spec =
    (selectedKey !== null
      ? allItems.find(item => item.key === selectedKey && canUse(item))
      : undefined) ??
    allItems.find(canUse) ??
    allItems.find(item => item.key === lastShownKey.current && canUse(item)) ??
    (snapshot !== null &&
    snapshot.spec.key === lastShownKey.current &&
    snapshot.status === libraryStatus &&
    snapshot.mine === onlyMine &&
    canUse(snapshot.spec)
      ? snapshot.spec
      : undefined);
  const specHiddenByFilter =
    spec !== undefined && hasActiveFilter && !items.some(item => item.key === spec.key);
  useEffect(() => {
    if (spec) {
      lastShownKey.current = spec.key;
      lastShownSpec.current = {spec, status: libraryStatus, mine: onlyMine};
    }
  }, [spec, libraryStatus, onlyMine]);
  const version = spec?.latest;
  const focused = spec?.key ?? null;
  /* 模板/版本作用域：只在**切换**时清空填写状态；首次挂载不清空（否则会把
     帧候选面板从 sessionStorage 恢复回来的 selections 立即抹掉）。 */
  const scopeKey = `${focused ?? ''}:${version?.version ?? ''}`;
  const scopeRef = useRef(scopeKey);
  const frameScope = scopeKey;
  const frameSelections =
    frameState.scope === frameScope ? frameState.selections : NO_FRAME_SELECTIONS;
  const frameBatch = frameState.scope === frameScope ? frameState.batch : null;
  const setFrameSelections = useCallback(
    (next: Record<string, string>) => {
      setFrameState(current => {
        const base =
          current.scope === frameScope
            ? current
            : {scope: frameScope, selections: {}, batch: null};
        return {scope: frameScope, selections: next, batch: base.batch};
      });
    },
    [frameScope],
  );
  const setFrameBatch = useCallback(
    (batch: FrameBatchOut | null) => {
      setFrameState(current => {
        const base =
          current.scope === frameScope
            ? current
            : {scope: frameScope, selections: {}, batch: null};
        return {scope: frameScope, selections: base.selections, batch};
      });
    },
    [frameScope],
  );
  /* 所有派生值一次算完：可见槽位、最低数量、文案格、缺料、提交值、确认行。
     页面只消费 plan，不再在 state 之间各自重算。 */
  const plan = useMemo(
    () =>
      buildFillPlan({
        version,
        mode: randomness,
        values,
        slotModes,
        slotTexts,
        frameSelections,
      }),
    [version, randomness, values, slotModes, slotTexts, frameSelections],
  );
  const {
    slots,
    mode: effectiveRandomness,
    randomAvailable,
    customAvailable,
    fillSlots,
    authorTexts,
    textOf: textOfKey,
    canEditText,
    requiredCounts,
    missing,
    missingHasText,
    filledCount,
    progress,
    confirmSlots,
    frameSlots,
    frameTemplate,
    frameConfirmLines,
    referenceChips: refChips,
    groupNames,
    allowedModels,
  } = plan;

  /* 换模板就清空上一次的填写：不做"记忆上次填的素材"，
     那会让用户以为新模板也用了同一张图。计费模式这类选择同理 —— 上一张
     模板的计费选择不该跟着带过来（那是上一笔生意的决定）。

     填法与改写的文案一起清：槽位 key 是自动生成的（`image_1`…），
     两个模板重名是常态 —— 留着的话，上一个模板里改成文案的格子会让
     新模板的同一格一打开就是输入框。 */
  useEffect(() => {
    if (scopeRef.current === scopeKey) return;
    scopeRef.current = scopeKey;
    setValues({});
    setUserChoices({});
    setChosenModel('');
    setNote('');
    setError('');
    setSlotModes({});
    setSlotTexts({});
    setPublishError('');
  }, [scopeKey]);

  /** 换模型要清掉上一款的用户选择：两款模型的 `userSelectable` 参数未必相同，
     残留的 `paramOverrides` 会被后端以「模型 X 没有这些参数」拒掉，而界面上那个控件
     已经消失了。 */
  useEffect(() => {
    setUserChoices({});
  }, [chosenModel]);

  /* 模板只声明模型，「提交到哪个接口」由模型能力决定：视频进 /tasks、图片进
     /generations/image。判不出来（模型清单里没有）就按视频处理 —— 那是这条链路
     原本唯一支持的方向，报错信息也比「静默当图片」清楚。

     这三样（接口、参数默认值、参数控件）全都跟着**选中的那款模型**走：
     选了另一款模型却拿固定模型的默认值提交，等于用 A 的参数去跑 B。 */
  const choice = resolveModelChoice(
    version?.model ?? '',
    version?.allowedModels ?? [],
    chosenModel,
    imageModels,
    videoModels,
  );
  const modelId = choice.id;
  const model = choice.model;
  const videoReferenceLimit = referenceSecondsFor(model, 'video');
  /* 单模型：按「模板 + 版本 + 当前模型」算一个数；多模型：一次拿各模型预估，
     由前端展示区间。两个 hook 都无条件调用，靠 enabled 决定谁真正发请求。
     预估是右栏辅助信息，失败也只降级成一句话，不影响填表。 */
  const multiModel = allowedModels.length > 1;
  const estimateQuery = useSpecEstimatedCost(
    focused,
    version?.version ?? null,
    modelId || null,
    !multiModel,
  );
  const modelsEstimateQuery = useSpecEstimatedCostModels(
    focused,
    version?.version ?? null,
    allowedModels,
  );
  const estimateText = multiModel
    ? estimatedCostRangeText(modelsEstimateQuery.data, allowedModels.length)
    : estimatedCostText(estimateQuery.data, Boolean(modelId));
  const estimatePending = multiModel
    ? modelsEstimateQuery.isPending
    : estimateQuery.isPending;
  /* 目录里查不到 = 模型目录未就绪或模板引用了已下线的模型。此时按 kind
     默认成视频会把 image 模型发给 /tasks；宁可禁用生成并说清原因。 */
  const modelMissing = !model;
  const kind = choice.kind;
  const defaults = choice.defaults;

  /** 模型 id → 目录里的友好名。卡片上显示的是这个，不是裸 id。 */
  const modelLabelOf = useCallback(
    (id: string): string | undefined =>
      findModelSpec([...videoModels, ...imageModels], id)?.label,
    [videoModels, imageModels],
  );

  /* 切档位：随机档不传可选素材、由模型改写兜底文案，所以不必「接管/交还」
     素材 —— 使用者在自定义档挑的素材留在 `values` 里，切到随机档时被
     suppressed 不提交，切回自定义档又原样回来。 */
  const changeRandomness = (next: RandomnessMode) => {
    if (next === randomness) return;
    /* 含帧插槽的模板不支持随机档（后端直接 400）；按钮本身也已禁用，这里兜底。 */
    if (next === 'random' && frameTemplate) return;
    setRandomness(next);
  };

  /* ------------------------------------------------------------------
     封装包：在网格里点一个包 = 一次填好几格
     ------------------------------------------------------------------ */

  /** 待拉详情的包 + 它属于哪个容器。点了包就设它，详情回来后分发并清空。 */
  const [pendingPack, setPendingPack] = useState<{packId: string; group: string} | null>(
    null,
  );
  /** 记住这一批格子是哪个包填的：包没了要能精确清回它们，别连手挑的一起清。 */
  const [packFill, setPackFill] = useState<{packId: string; keys: string[]} | null>(null);

  /** 使用者动了某个槽位：写入手动值（随机档的可选槽位不显示，碰不到这里）。 */
  const setSlotValues = (key: string, ids: string[]) => {
    setValues(current => ({...current, [key]: ids}));
    /* 手动改过的格子就不再是「这个包填的」：留着这条记账，包被删时会把
       用户刚手挑的那张一起清掉。其余格子照旧订阅。 */
    setPackFill(current => {
      if (!current || !current.keys.includes(key)) return current;
      const keys = current.keys.filter(item => item !== key);
      return keys.length ? {...current, keys} : null;
    });
  };

  /* 换模板要清掉「这几格是这个包填的」这条记账：槽位 key 是自动生成的
     （`image_1`、`image_2`…），两个模板**重名是常态** —— 留着的话，上一个
     模板用的包在别处被删，会把这个模板里手挑的素材一起清掉。

     `pendingPack` 同样要清：点了包、详情还在路上时换了模板，回来那一笔
     会把上一个模板的包分发进新模板的槽位里。 */
  useEffect(() => {
    setPackFill(null);
    setPendingPack(null);
  }, [focused, version?.version]);

  /* 分发之后仍然订阅这个包的详情：`packFill` 在，就说明「这几格是它填的」，
     包被别处删掉时要能被发现（否则用户看到的是一份再也取不到图的配置）。
     分发那一刻 `pendingPack` 有值、之后 `packFill.packId` 接手，同一个 query 复用。 */
  const activePackId = pendingPack?.packId ?? packFill?.packId ?? null;
  const packQuery = useLibraryPack(activePackId);

  /**
   * 把一个包分发到各槽位。
   *
   * 两道判据：
   * 1. **这一格在同一个容器里**（`group` 相同）。独立槽位不参与 —— 它只从候选
   *    素材里挑，点包不该动它；
   * 2. **成员的标签 ∩ 这个槽位的候选标签**。它同时也是「这个包能不能填这一格」，
   *    列表那边用的是同一个判据（后端按 `tagIds` 过滤），所以这里匹配不到
   *    只可能是成员后来被删了。
   *
   * 容器里的几格由**同一次点包**一起填，这就是「几个插槽的素材来自同一个包」。
   *
   * 三种情况分开处理，**不静默取第一张**：
   * - 恰好 1 张 → 填；
   * - 0 张 → 不动（必填槽位会自己亮起缺料星号）；
   * - 多张 → 也不动，并说出来是哪几格 —— 猜一张进去，生成的图错了也没人知道。
   */
  const distributePack = (
    packId: string,
    group: string,
    members: {id: string; tagIds?: string[]; deleted?: boolean}[],
    packName: string,
  ) => {
    const {patch, ambiguous} = planPackDistribution(plan, group, members);
    const keys = Object.keys(patch);
    if (keys.length) {
      setValues(current => ({...current, ...patch}));
      setPackFill({packId, keys});
    }
    if (ambiguous.length) {
      toast(`「${packName}」里这几格有多张可选，请自己挑：${ambiguous.join('、')}`, 'error');
    } else if (keys.length) {
      toast(`已从「${packName}」填入 ${keys.length} 格`);
    } else {
      toast(`「${packName}」里没有能对上这些槽位的素材`, 'error');
    }
  };

  /* 详情回来就分发，并把待办清掉。 */
  useEffect(() => {
    if (!pendingPack || !packQuery.data) return;
    distributePack(
      pendingPack.packId,
      pendingPack.group,
      packQuery.data.members ?? [],
      packQuery.data.name,
    );
    setPendingPack(null);
    // distributePack 依赖 fillSlots，但它只在这次回调里用一次，不必进依赖
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingPack, packQuery.data]);

  /* 包被删掉（明确的 404）时，把由它填的那几格清回去。
     **只认 404**：网络抖动或服务重启也会让请求失败，那种时候清空等于
     在用户没操作的情况下丢掉已配好的素材。 */
  useEffect(() => {
    if (!packFill || !packQuery.isError) return;
    // 全站错误只有 ApiError.code（业务码，如 40400）；没有 `status` 字段。
    // 读错字段会让这段清理永远不执行，已删包的素材留在表单里直到编译报错。
    if (!(packQuery.error instanceof ApiError)) return;
    if (errorHttpStatus(packQuery.error.code) !== 404) return;
    const keys = packFill.keys;
    setValues(current => {
      const next = {...current};
      for (const key of keys) delete next[key];
      return next;
    });
    setPackFill(null);
    toast('这个封装包已经不在了，相关素材已清空，请重新选', 'error');
  }, [packFill, packQuery.isError, packQuery.error]);

  /* 参数分两类：
     - 作者设的（时长、画幅…）：只读展示，标签与档位文案全部来自模型的
       `paramSchema`（`paramControlsFor`），前端不写死任何一种、也不印英文 key；
     - 使用者选的（`userSelectable`，如计费模式）：**这里能改** —— 写死等于
       模板作者替每个使用者决定了要不要花积分，而积分是用的人的钱。
       改完随 `paramOverrides` 传给 compile，不落进模板版本。 */
  const paramControls = paramControlsFor(model);
  const authorControls = paramControls.filter(
    control => !isUserSelectable(model?.paramSchema?.[control.key]),
  );
  const userControls = paramControls.filter(control =>
    isUserSelectable(model?.paramSchema?.[control.key]),
  );
  const overrides: Record<string, ParamValue> = {};
  for (const [key, value] of Object.entries(version?.params ?? {})) {
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      overrides[key] = value;
    }
  }
  const paramValues = resolveParamValues(paramControls, overrides);
  /* 使用者选的值：以自己选过的为准，没选过的取 schema 默认值。 */
  const userValues = resolveParamValues(userControls, {
    ...Object.fromEntries(
      Object.entries(paramValues).filter(([key]) =>
        userControls.some(control => control.key === key),
      ),
    ),
    ...userChoices,
  });
  const paramChips = authorControls.map(control => {
    const raw = paramValues[control.key];
    return {key: control.key, label: control.label, text: paramDisplayText(control, raw)};
  });

  const [submitting, setSubmitting] = useState(false);
  const confirmedVersion = useRef<number | null>(null);
  const busy = compile.isPending || submission.pending || submitting;

  /* 二次确认框的槽位行由 plan 给出（含固定槽位与兜底/改写文案）；
     参数与计费在页面侧按当前模型拼。 */
  const confirmParams = [
    ...paramChips,
    /* 使用者改的运行时参数（计费模式除外，它单独一行）。 */
    ...userControls
      .filter(control => control.key !== 'billingMode')
      .map(control => ({
        key: control.key,
        label: control.label,
        text: paramDisplayText(control, userValues[control.key]),
      })),
  ];
  const billingMode =
    typeof userValues.billingMode === 'string' ? userValues.billingMode : undefined;
  const confirm = buildGenerateConfirm({
    templateName: spec?.name ?? '',
    version: version?.version ?? 0,
    modelLabel: model?.label ?? modelId,
    slots: confirmSlots,
    params: confirmParams,
    ...(frameConfirmLines.length ? {frames: frameConfirmLines} : {}),
    ...(billingMode ? {billingMode} : {}),
  });

  const pickerSlot = slots.find(slot => slot.key === picker);

  /* 选择器的语义是 `onToggle`（点已选的等于取消），多选槽位不关弹层：
     一次挑三张比反复开关三次省事；单选槽位选一张就替换掉原来的。
     「已选」的基准就是使用者亲手挑的那份；随机/均衡档不显示可选槽位，
     界面上也只有手动值。 */
  const togglePick = (asset: PickedAsset) => {
    if (!pickerSlot) return;
    const key = pickerSlot.key;
    const limit = maxOf(pickerSlot);
    const base = displaySlotValues(key, values);
    const already = base.includes(asset.id);
    if (!already && limit > 1 && base.length >= limit) {
      // 以前是 slice 静默丢掉这次点击：用户以为选上了，提交时却少一张。
      toast(`这个槽位最多选 ${limit} 张，请先取消一张`, 'error');
      return;
    }
    const next = already
      ? base.filter(id => id !== asset.id)
      : limit > 1
        ? [...base, asset.id]
        : [asset.id];
    setSlotValues(key, next);
    /* 单选（含封装）选完就关：留着一个已经选好的弹层，用户只能再去点右上角，
       而这时提示词里的缩略图早就该出来了。多选槽位仍然不关，一次挑三张。 */
    if (limit <= 1) setPicker(null);
  };

  const startGenerate = () => {
    const issue = frameSelectionError(frameSlots, frameSelections, frameBatch);
    if (issue) {
      setError(issue);
      toast(issue, 'error');
      return;
    }
    confirmedVersion.current = version?.version ?? null;
    setConfirming(true);
  };

  /* 测试中模板的作者本人：把当前测试版一键转为正式发布。
     权限（template_pack:publish）与发布前校验都由后端把关，这里只做身份与状态门禁。 */
  const ownTesting = spec?.status === 'testing' && spec.ownerId === currentUserId;
  const publishOwnTesting = async () => {
    if (!spec || publish.isPending) return;
    setPublishError('');
    try {
      const receipt = await publish.mutateAsync({
        key: spec.key,
        expectedRevision: spec.revision,
      });
      toast(`已发布 v${receipt.version}，可在「已发布」查看`, 'success');
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      setPublishError(message);
      toast(message, 'error');
    }
  };

  const submit = async () => {
    if (!spec || submitting) return;
    /* 确认框打开之后，模板可能刷新到新版本、填写也可能被清空：
       提交前重算一次，和打开确认框时不一致就中止，避免 compile 400 或
       同一次点击落两条任务。 */
    if (!confirmStillValid(missing.length, confirmedVersion.current, version?.version)) {
      setConfirming(false);
      setError('模板或填写内容已更新，请重新确认后再提交');
      toast('模板或填写内容已更新，请重新确认', 'error');
      return;
    }
    const frameProblem = frameSelectionError(frameSlots, frameSelections, frameBatch);
    if (frameProblem) {
      setConfirming(false);
      setError(frameProblem);
      toast(frameProblem, 'error');
      return;
    }
    setSubmitting(true);
    try {
    setError('');
    setNote('');
    /* 确认框立刻关：随机档要等模型改写提示词（实测可达一分多钟），
       把弹窗一直盖在页面上等于让用户对着一个不动的框等。进度在右栏按钮上，
       失败也已经在右栏和 toast 里说清楚。 */
    setConfirming(false);

    let compiled: SpecCompileOut;
    try {
      compiled = await compile.mutateAsync({
        key: spec.key,
        // 提交值、随机标记、钉死版本、文案改写都按 plan 算，页面不再手拼。
        payload: buildCompilePayload(plan, {model: modelId, userChoices, frameSelections}),
      });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      setError(message);
      // 错误条在右栏底部，正填着表的人未必看得到；提交失败也要弹一下。
      toast(message, 'error');
      return;
    }

    const submissionPlan = toSubmitPayload(compiled, spec.name, kind, defaults, model, {
      key: spec.key,
      version: compiled.version,
      name: spec.name,
    });
    if (!submissionPlan.ok) {
      setError(submissionPlan.message);
      return;
    }

    const result = await submission.submit(submissionPlan.payload);
    if (!result) return; // 失败已由 submission.onError 收尾

    if (isImageJob(result)) {
      const job = result;
      /* 任务名已在 `toImagePayload` 里随 payload 传模板名（与视频那条对齐）。
         不读 `job.name` 是因为这里只是「这一刻提交成功了吗」的提示，
         用本地的 spec.name 即可，不必等响应字段。 */
      setNote(`已提交生图：${spec.name}（${job.id}）`);
      // 右栏那条提示是「这一刻的状态」，滚下去就看不见了；提交这种一次性动作
      // 还要一条会自己消失的反馈，用户才知道「点到了、东西进去了」。
      toast('已提交生图，稍后到资产库查看', 'success');
    } else {
      const task = result;
      setNote(`已提交：${task.title || task.id}`);
      toast('任务已提交，可在任务中心查看进度', 'success');
    }
    } finally {
      setSubmitting(false);
    }
  };

  if (published.isError) {
    return (
      <ErrorState
        title="模板加载失败"
        error={published.error}
        onRetry={() => void published.refetch()}
        retrying={published.isFetching}
      />
    );
  }

  /* 整页空状态只在「这个状态下一张都没有」时出现：加载中不摆（切档那一刻
     还没回来，说「还没有」是假话），有筛选时也不摆（那是筛选的问题，
     网格里给「没有符合筛选条件的模板」）。 */
  if (items.length === 0 && !hasActiveFilter && !published.isLoading) {
    if (libraryStatus === 'testing') {
      return (
        <EmptyState
          title="还没有测试中的模板"
          action={
            <Button size="sm" variant="secondary" onClick={() => setLibraryStatus('published')}>
              看已发布模板
            </Button>
          }
        />
      );
    }
    return (
      /* 空状态是一次邀请，不是段说明：按钮里直接写「去哪儿做」，
         就不用在下面再补一句「先在模板封装里定一张表并发布」。

         两个出口：去新建（主要的），以及**去看自己正在测试的模板**。
         后一个不是可有可无 —— 状态切换器（已发布 / 测试中）长在工具栏上，
         而工具栏在整页空态里不渲染（见下面工具栏那段），于是作者刚
         「测试发布」完回到模板库，只剩这一句空态，他那份测试中的模板
         就此没有任何入口能看到。 */
      <EmptyState
        title="还没有已发布的模板"
        action={
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Button size="sm" variant="primary" onClick={() => navigate('/templates/specs')}>
              去模板封装新建
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setLibraryStatus('testing')}>
              看测试中的模板
            </Button>
          </div>
        }
      />
    );
  }

  return (
    <div className="grid items-start gap-4 pb-24 xl:grid-cols-[minmax(0,1fr)_400px] xl:pb-0">
      <div className="flex flex-col gap-3">
        {/* 工具栏吸顶：模板多到要滚的时候，筛选框不该跟着滚走。
            偏移 54px 是顶栏高度（那条 `sticky top-0` 的 header 在最上层，不躲开会被盖住）；
            底部用渐变淡出而不是一条硬线 —— 内容从工具栏底下"化"进去，
            看起来是浮在上层，而不是被一刀切开。 */}
        <div className="sticky top-[59px] z-10 -mx-1 flex flex-wrap items-center gap-2.5 bg-gradient-to-b from-panel from-0% via-panel via-[72%] to-panel/0 px-1 pb-3 pt-2">
          <SearchInput
            value={keyword}
            onChange={event => setKeyword(event.target.value)}
            aria-label="搜索模板"
            placeholder="按名称筛选"
            wrapperClassName="w-56"
          />
          <SearchInput
            value={ownerKeyword}
            onChange={event => setOwnerKeyword(event.target.value)}
            aria-label="搜索封装人"
            placeholder="按封装人筛选"
            wrapperClassName="w-48"
          />
          {/* 状态是**换集合**，不是再加一个筛选条件：所以它比标签更高一层，
              就摆在搜索框旁边。窄屏靠工具栏的 flex-wrap 换行，不把数量挤出去。 */}
          <Segmented
            options={[
              {value: 'published', label: '已发布'},
              {value: 'testing', label: '测试中'},
            ]}
            value={libraryStatus}
            onChange={setLibraryStatus}
            aria-label="模板状态"
          />
          {/* 排序 / 时间口径 / 起止日期：固定宽度，换行时各自成一格，不把计数挤出去。 */}
          <span className="inline-flex w-[120px]">
            <Select
              aria-label="排序"
              options={SPEC_SORT_OPTIONS.map(o => ({value: o.value, label: o.label}))}
              value={sort}
              onChange={event => setSort(event.target.value as SpecSortKey)}
              className="h-[30px] w-full"
            />
          </span>
          <span className="inline-flex w-[120px]">
            <Select
              aria-label="日期字段"
              options={SPEC_DATE_FIELD_OPTIONS.map(o => ({
                value: o.value,
                label: o.label,
              }))}
              value={dateField}
              onChange={event => setDateField(event.target.value as SpecDateField)}
              className="h-[30px] w-full"
            />
          </span>
          <TextInput
            type="date"
            aria-label="起始日期"
            value={dateFrom}
            onChange={event => setDateFrom(event.target.value)}
            className="h-[30px] w-[136px]"
          />
          <TextInput
            type="date"
            aria-label="结束日期"
            value={dateTo}
            onChange={event => setDateTo(event.target.value)}
            className="h-[30px] w-[136px]"
          />
          <span className="rounded-xs bg-panel-soft px-2 py-[2px] text-micro text-ink-soft ring-1 ring-inset ring-line-soft">
            {total} 个模板
          </span>
          <label className="inline-flex cursor-pointer select-none items-center gap-1.5 text-meta text-ink-soft">
            <input
              type="checkbox"
              className="h-3.5 w-3.5 accent-primary"
              checked={onlyMine}
              onChange={event => setOnlyMine(event.target.checked)}
            />
            只看自己的
          </label>
          {isNarrow && (
            /* 窄屏：筛选收进弹层。390px 里平铺两行标签筛选会把作品区整个挤出屏幕，
               而这页的主角是模板卡，不是筛选器。 */
            <button
              type="button"
              onClick={() => setFilterOpen(true)}
              className="inline-flex h-[30px] items-center gap-1.5 rounded-xs border border-line-strong bg-panel px-2.5 text-body text-ink transition-colors hover:border-primary-line"
            >
              筛选
              {selectedTagIds.length > 0 ? (
                <span className="max-w-[9rem] truncate font-mono text-micro text-ink-soft">
                  {selectedTagSummary}
                </span>
              ) : (
                <span className="text-micro text-ink-mute">未选</span>
              )}
            </button>
          )}
          {specHiddenByFilter && spec && (
            <span className="text-micro text-warn-deep">
              当前模板被筛选隐藏（右栏保留，清空筛选可见）
            </span>
          )}
        </div>
        {dateRange.invalid && (
          <p role="alert" className="text-micro text-warn-deep">
            起始日期不能晚于结束日期
          </p>
        )}
        {/* 两行标签筛选（维度 / 取值）放在工具栏下方，跟搜索框同属「挑模板」的
            前置动作；选中项发后端筛选，关键词仍在本地滤。 */}
        {tagsQuery.isError ? (
          <p role="alert" className="text-meta text-danger">
            模板标签加载失败：模板列表仍可用，请稍后刷新页面重试
          </p>
        ) : isNarrow ? null : (
          <SpecTagBar
            tags={tags}
            selected={selectedTagIds}
            busy={tagsQuery.isPending || tagsQuery.isFetching}
            onChange={setSelectedTagIds}
          />
        )}
        {/* 网格放在一层很淡的"托盘"上：卡片本身是白的，如果页面也是白的，
            就只能靠 1px 描边区分，看一眼全是线。给托盘一点底色，卡片立刻浮起来
            —— 比给每张卡加更重的阴影更省、也更不会脏。 */}
        <div className="rounded-2xl bg-canvas/40 p-2.5 shadow-well ring-1 ring-inset ring-line">
          {published.isLoading ? (
            /* 骨架只在**网格里**：切「已发布 / 测试中」时工具栏、筛选和标签栏
               留在原地，变的只有右边这一块 —— 整页闪骨架会让人以为跳了页。 */
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {Array.from({length: 6}).map((_, index) => (
                <Skeleton key={index} className="h-[360px] rounded-2xl" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              title="没有符合筛选条件的模板"
              action={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setKeyword('');
                    setOwnerKeyword('');
                    setOnlyMine(false);
                    setSelectedTagIds([]);
                    setDateFrom('');
                    setDateTo('');
                  }}
                >
                  清除筛选
                </Button>
              }
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {items.map(item => {
                const disabled = !canUse(item);
                return (
                  <TemplateCard
                    key={item.key}
                    item={item}
                    disabled={disabled}
                    selected={item.key === spec?.key}
                    onSelect={() => {
                      /* 别人的测试中模板：卡片在、但点不进去 —— 说一句原因，
                         比点了没反应好。 */
                      if (disabled) {
                        toast('测试中模板仅作者可测试', 'info');
                        return;
                      }
                      setSelectedKey(item.key);
                    }}
                    modelLabel={modelLabelOf(item.latest?.model ?? '')}
                    tagLabels={(item.tagIds ?? [])
                      .map(id => tagLabelById.get(id))
                      .filter((label): label is string => !!label)}
                  />
                );
              })}
            </div>
          )}
          {items.length > 0 && (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft px-1.5 pt-2.5 text-meta text-ink-mute">
              <label className="flex items-center gap-1.5">
                每页
                <select
                  aria-label="每页条数"
                  value={pageSize}
                  onChange={event => {
                    setPageSize(Number(event.target.value));
                    setPage(1);
                  }}
                  className="h-7 rounded-lg border border-line bg-panel px-1.5 text-meta text-ink outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
                >
                  {[12, 24, 48].map(size => (
                    <option key={size} value={size}>
                      {size}
                    </option>
                  ))}
                </select>
                条
              </label>
              <Pager
                page={safePage}
                totalPages={totalPages}
                onChange={setPage}
                className="border-t-0 px-0 py-0"
              />
            </div>
          )}
        </div>
      </div>

      {/* 右栏固定（`xl` 以上吸顶），中间那一段自己滚：槽位多的时候整块会比视口还高，
          不自己滚的话「生成」按钮就永久停在屏幕下面，填到最后还得滚页面去找它。
          头（模板名/版本）和脚（提交按钮）留在滚动区外，滚的只有中间的素材区。

          高度上限交给 `useStickyFitHeight` 量：以前写死 `100vh - 91px`，
          那个数只对「吸住之后」成立 —— 页面刚打开时它还顶着「模板库」标题，
          自然位置比吸顶位置低 39px，底边就被视口切掉 11px。 */}
      <aside
        id="template-form"
        ref={asideRef}
        style={{maxHeight: asideMaxHeight}}
        className="relative flex flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-float xl:sticky xl:top-[71px]"
      >
        {/* 一条从顶到底的渐变细线：右栏是「干活的地方」，左侧网格是「挑东西的地方」，
            给干活的那一侧一条自己的脊线，视线落在整页右侧时不会跟卡片混在一起。 */}
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-5 left-[1px] w-[2px] rounded-full bg-gradient-to-b from-primary/45 via-brand/25 to-transparent"
        />
        {spec && version ? (
          <>
            <header className="shrink-0 border-b border-line-soft bg-gradient-to-b from-panel-soft via-panel-soft/60 to-panel px-4 pb-3.5 pt-4">
              {/* 这里**不放「改模板」入口**（2026-11-22 用户要求去掉）：这一栏是
                  「填」的地方，跳到规格页是另一件事；改模板走左侧导航。
                  别因为「顺手」再加回来。 */}
              <div className="min-w-0">
                <div className="truncate text-lead font-semibold leading-tight tracking-[.1px] text-ink">
                  {spec.name}
                </div>
                <div className="mt-1.5 flex min-w-0 items-center gap-1.5 text-meta text-ink-mute">
                  <span className="shrink-0 rounded-xs bg-primary-soft px-1.5 py-[1px] text-micro font-medium text-primary-deep ring-1 ring-inset ring-primary-line/60">
                    v{version.version}
                  </span>
                  <span className="truncate text-ink-soft">{model?.label ?? modelId}</span>
                </div>
              </div>
            </header>

            {/* 预估花费贴在头下面、滚动区外面：它是「选这个模板大概要花多少」，
                属于挑模板的一部分，不能随素材区滚走。高度写死（31px = 15 行高 +
                8×2 内边距）：加载中换成「计算中…」时右栏不会跳；长了就截断，
                完整口径放在 title 里。 */}
            {focused ? (
              <p
                className="h-[31px] shrink-0 truncate border-b border-line-soft px-4 py-2 text-micro text-ink-mute"
                title={estimatePending ? undefined : estimateText}
              >
                {estimatePending ? '预估花费计算中…' : estimateText}
              </p>
            ) : null}

            {/* 滚动条用细的（`scroll-thin`，见 index.css）：这栏只有 400px 宽，
                8px 的全局滚动条会把槽位块挤窄。"stable" 让有没有滚动条两种情况等宽，
                切模板时内容不会左右跳。 */}
            <div className="scroll-thin flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto overscroll-contain px-4 py-3.5 [scrollbar-gutter:stable]">
              {/* 随机性三档：**决定可选槽位的素材由谁给**。
                  放在素材区之前，因为它是这一栏的**前提** —— 先定「谁说了算」，
                  再看下面要填哪几格。
                  **无条件出现**（2026-11-18 用户拍板：「全是必填也显示」）——
                  三档是这一栏的前提，全是必填的模板也该让人看见这个选择。 */}
              {/* 控件与下面那行说明是**一个整体**（外面这层 div 就是为它包的）：
                  外层容器的 `gap-3.5` 是给「区块之间」用的，说明跟控件之间只该
                  差 6px，否则那行字看起来像另一个区块的标题。 */}
              <div>
                <div className="flex items-center gap-2">
                  {/* 没有可改写槽位的模板：随机档**显示但点不动** —— 直接不渲染
                      等于这个能力不存在，用户不会想到去问；显示了才需要对一句原因。 */}
                  <Segmented
                    aria-label="随机性"
                    value={effectiveRandomness}
                    onChange={changeRandomness}
                    options={[
                      {value: 'random', label: RANDOMNESS_LABEL.random},
                      {value: 'balanced', label: RANDOMNESS_LABEL.balanced},
                      {value: 'custom', label: RANDOMNESS_LABEL.custom},
                    ]}
                    hints={{
                      random: randomAvailable
                        ? '模型改写未选素材时的默认描述，不换素材'
                        : frameTemplate
                          ? '含帧插槽的模板不支持随机档'
                          : '该模板没有可改写的可选槽位',
                      balanced: '可选的那张不传素材，用固定文案',
                      custom: customAvailable
                        ? '每张素材都由你亲自挑'
                        : '该模板没有可选槽位',
                    }}
                    disabledValues={[
                      ...(randomAvailable ? [] : ['random']),
                      ...(customAvailable ? [] : ['custom']),
                    ] as RandomnessMode[]}
                    className="flex-1"
                  />
                </div>
                {/* 这一行是**唯一**允许挂在控件下面的说明，两件事值得写出来：
                    ① 三档的差别在**生成结果**上（人物变不变、台词变不变），
                       哪几格能填是布局在说，「结果长什么样」布局说不出来；
                    ② 它随档位切换而变，读的人不用逐个试。
                    `aria-live`：切档时读屏要念出新的一句话，否则只有视觉有效。 */}
                <p className="mt-1.5 text-meta text-ink-soft" aria-live="polite">
                  {RANDOMNESS_DESCRIPTION[effectiveRandomness]}
                </p>
              </div>
              {!randomAvailable && (
                <p className="mt-1 text-micro text-ink-mute">
                  {frameTemplate
                    ? '含帧插槽的模板不支持随机档'
                    : '该模板没有可改写的可选槽位，随机档不可用'}
                </p>
              )}
              {!customAvailable && (
                <p className="mt-1 text-micro text-ink-mute">
                  该模板没有可选槽位，自定义档不可用
                </p>
              )}
              {/* 作者声明了「允许选用的模型」才出现这个下拉：使用模板的人从
                  清单里挑一款，而不是只能用一个写死的模型。只有一款时不出
                  现（老模板的样子）。 */}
              {allowedModels.length > 1 && (
                <PanelSection title="模型">
                  <Select
                    block
                    value={modelId}
                    options={modelChoiceOptions(allowedModels, imageModels, videoModels)}
                    onChange={event => setChosenModel(event.target.value)}
                  />
                </PanelSection>
              )}
              {fillSlots.length > 0 ? (
                <PanelSection
                  title="填入素材"
                  extra={
                    /* 进度放在它衡量的东西旁边：放在标题栏里会变成一条压在名字下的
                       粗线，看着像分隔符，而不是"填了几项"。 */
                    <span className="flex items-center gap-1.5">
                      <span className="h-1 w-16 overflow-hidden rounded-full bg-line-soft">
                        <span
                          className={cn(
                            'block h-full rounded-full transition-all duration-300 ease-smooth',
                            filledCount === fillSlots.length ? 'bg-ok' : 'bg-primary',
                          )}
                          style={{width: `${progress}%`}}
                        />
                      </span>
                      <span className="text-micro tabular-nums text-ink-mute">
                        {filledCount}/{fillSlots.length}
                      </span>
                    </span>
                  }
                >
                  <div className="flex flex-col gap-2">
                    {fillSlots.map((slot, index) => {
                      /* 帧槽走候选帧面板（所有帧共用一个批次面板，只在第一个帧槽处渲染）。 */
                      if (slot.frame) {
                        if (slot.key !== frameSlots[0]?.key) return null;
                        return (
                          <FrameSlotPanel
                            key={`${spec?.key ?? ''}:${version.version}:${frameSlots
                              .map(item => item.key)
                              .join(',')}`}
                            specKey={spec?.key ?? ''}
                            version={version}
                            frameSlots={frameSlots}
                            values={values}
                            missing={missing}
                            frameSelections={frameSelections}
                            onFrameSelectionsChange={setFrameSelections}
                            onBatchChange={setFrameBatch}
                            imageModelLabel={
                              modelLabelOf(version.frameImageModel ?? '') ??
                              (version.frameImageModel || '')
                            }
                          />
                        );
                      }
                      /* 界面上显示的素材：只有使用者亲手挑的（随机/均衡档的
                         可选槽位不出现在这里，由文案接管）。 */
                      const filled = displaySlotValues(slot.key, values);

                      /* 封装容器整段由**第一个成员**画出来（一个选包入口），
                         其余成员跳过 —— 各画一次就回到「点了只一次、显示还是两个」。 */
                      const group = (slot.group ?? '').trim();
                      if (group) {
                        const members = fillSlots.filter(
                          item => (item.group ?? '').trim() === group,
                        );
                        if (members[0].key !== slot.key) return null;
                        return (
                          <PackGroupPicker
                            key={group}
                            label={groupNames.get(group) ?? ''}
                            resetKey={`${spec?.key}:${spec?.currentVersion}`}
                            members={members}
                            values={values}
                            requiredCounts={requiredCounts}
                            canEditText={members
                              .filter(canEditText)
                              .map(member => member.key)}
                            slotModes={slotModes}
                            textOf={textOfKey}
                            authorTexts={authorTexts}
                            onMode={(key, mode) =>
                              setSlotModes(current => ({...current, [key]: mode}))
                            }
                            onText={(key, value) =>
                              setSlotTexts(current => ({...current, [key]: value}))
                            }
                            chips={refChips}
                            onPickPack={packId => setPendingPack({packId, group})}
                            onClear={key => setSlotValues(key, [])}
                          />
                        );
                      }
                      /* 图片/视频：一格一个选择器，里面是「素材 + 封装包」同一个网格，
                         上面一行标签用来在候选范围里再筛。其余（文本/音频）保留行式写法。 */
                      if (slot.type === 'image' || slot.type === 'video') {
                        const editable = canEditText(slot);
                        return (
                          <SlotMediaPicker
                            key={slot.key}
                            slot={slot}
                            selected={filled}
                            onChange={ids => setSlotValues(slot.key, ids)}
                            requiredCount={requiredCounts[slot.key]}
                            mode={slotModes[slot.key] === 'text' ? 'text' : 'pick'}
                            canEditText={editable}
                            text={textOfKey(slot.key)}
                            authorText={authorTexts[slot.key]}
                            onModeChange={mode =>
                              setSlotModes(current => ({...current, [slot.key]: mode}))
                            }
                            chips={refChips}
                            referenceLimit={videoReferenceLimit}
                            onTextChange={value =>
                              setSlotTexts(current => ({...current, [slot.key]: value}))
                            }
                          />
                        );
                      }
                      return (
                        <div key={slot.key} className="flex gap-2">
                          <div className="flex w-24 shrink-0 flex-col gap-0.5">
                            <span className="flex items-baseline gap-1 text-xs leading-tight text-ink">
                              <span className="shrink-0 text-ink-mute">{index + 1}.</span>
                              <span className="line-clamp-2">{slot.label || slot.key}</span>
                              {/* 星号标的是「**还没填够**」，不是「有下限」。
                                  之前标的是「有下限」—— 结果一个已经填好的必填槽位
                                  和一个空着的必填槽位长得一模一样，用户只能自己
                                  逐格核对，或点了提交再吃一个错误。 */}
                              {(requiredCounts[slot.key] ?? 0) > filled.length && (
                                <span className="text-warn-deep">*</span>
                              )}
                            </span>
                            <span className="text-micro text-ink-mute">
                              {TYPE_LABEL[slot.type] ?? slot.type}
                              {maxOf(slot) > 1 ? ` · 最多 ${maxOf(slot)}` : ''}
                            </span>
                          </div>

                          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                            {filled.map(assetId => (
                              <AssetChip
                                key={assetId}
                                assetId={assetId}
                                onRemove={() =>
                                  setSlotValues(
                                    slot.key,
                                    filled.filter(id => id !== assetId),
                                  )
                                }
                              />
                            ))}
                            <button
                              type="button"
                              onClick={() => setPicker(slot.key)}
                              className="flex items-center gap-1 rounded-lg border border-line-soft bg-panel-soft px-2 py-1 text-meta text-ink-soft transition-colors hover:border-primary-line hover:bg-primary-soft hover:text-primary"
                            >
                              <Plus size={11} />
                              {filled.length > 0
                                ? '再选'
                                : `选择${TYPE_LABEL[slot.type] ?? '素材'}`}
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </PanelSection>
              ) : (
                /* 没有要填的槽位 → **什么都不说**。

                   原来这里有三句散文（纯提示词 / 均衡模式 / 素材已固定，
                   每句后面都跟着「直接生成即可」）。三处都在替**已经看得见
                   的东西**说话：

                   - 「直接生成即可」= 下面那个可点的主按钮；
                   - 「纯提示词」/「素材已固定」这类插槽状态已从卡片上移除
                     （卡片下方只摆模板标签），再讲一遍等于复活旧信息；
                   - 「均衡模式：可选素材交给模型」= 上方那个分段控件
                     （均衡档时可选槽位整个不出现，这本身就是解释）。

                   曾经担心的是「说错会让使用者以为某张图参与了生成」——
                   但那种误读的前提是**右栏没给出正确信号**。现在信号在控件上。
                   留一段散文反而是在替控件说话（且说的是旧词「均衡模式」）。 */
                null
              )}

              {paramChips.length > 0 && (
                <PanelSection title="参数">
                  <div className="flex flex-wrap gap-1.5">
                    {paramChips.map(item => (
                      <Chip key={item.key}>
                        <span className="text-ink-mute">{item.label}</span>
                        <span className="ml-1 text-ink-soft">{item.text}</span>
                      </Chip>
                    ))}
                  </div>
                </PanelSection>
              )}

              {/* 使用者能选的参数（计费模式）。**不写死在模板里** ——
                  积分是用的人的钱，作者替别人决定要不要花积分不对。 */}
              {userControls.length > 0 && (
                <PanelSection title="生成选项">
                  <div className="flex flex-col gap-2.5">
                    {userControls.map(control => (
                      <ParamFields
                        key={control.key}
                        className="grid-cols-1"
                        idPrefix={`user-param-${control.key}`}
                        controls={[control]}
                        values={userValues}
                        onChange={(key, value) =>
                          setUserChoices(current => ({...current, [key]: value}))
                        }
                      />
                    ))}
                  </div>
                </PanelSection>
              )}
            </div>

            {/* 窄屏由底部操作条负责同一个动作：两份主按钮会同时出现，
                读屏也会读到两个同名按钮。 */}
            {isDesktop && (
            <div className="flex shrink-0 flex-col gap-2 border-t border-line-soft bg-gradient-to-b from-panel to-panel-soft px-4 py-3">
              {error && <p className="text-meta text-danger">{error}</p>}
              {note && (
                <p className="flex items-center gap-2 text-meta text-ink-soft">
                  <span className="truncate">{note}</span>
                  <Link to="/tasks" className="shrink-0 text-primary hover:underline">
                    去任务中心
                  </Link>
                </p>
              )}
              {/* 只有"真的能点"的时候才是实心：缺素材时它退成灰按钮 —— 半透明的
                  蓝底白字既不像能点、也读不清，是最差的一种禁用态。 */}
              <Button
                block
                size="lg"
                variant={missing.length > 0 ? 'secondary' : 'primary'}
                disabled={busy || missing.length > 0 || modelMissing}
                onClick={startGenerate}
              >
                <Play size={13} />
                {busy
                  ? compile.isPending
                    ? '生成提示词中…'
                    : '提交中…'
                  : modelMissing
                    ? '模型目录未就绪'
                  : missing.length > 0
                    ? /* 缺的是素材就说素材；有格子是「改成文案但还空着」时
                         去掉这个后缀 —— 写「还缺 1 项素材」会让人去素材里找，
                         而那里什么都没有（空的是输入框）。 */
                      `还缺 ${missing.length} 项${
                        missingHasText ? '' : '素材'
                      }`
                    : kind === 'image'
                      ? '生成图片'
                      : '生成视频'}
              </Button>
              {ownTesting && (
                <Button
                  block
                  size="lg"
                  variant="secondary"
                  disabled={publish.isPending}
                  onClick={() => void publishOwnTesting()}
                  icon={<Rocket size={13} />}
                >
                  {publish.isPending ? '发布中…' : '一键发布'}
                </Button>
              )}
              {ownTesting && publishError && (
                <p role="alert" className="text-meta text-danger">
                  {publishError}
                </p>
              )}
            </div>
            )}
          </>
        ) : published.isLoading ? (
          /* 切档时右栏先占住位置：不留空白，也不把上一档的表单留在那里 ——
             那样看起来能填，其实填的是另一批模板。 */
          <div className="p-6">
            <Skeleton className="h-[420px] rounded-2xl" />
          </div>
        ) : libraryStatus === 'testing' && !hasActiveFilter ? (
          /* 测试中档、一张能用的都没有（列表里的都是别人的测试中模板）：
             不再渲染空表单，也就没有一批选不了的控件排在 Tab 顺序里。 */
          <div className="p-6">
            <EmptyState
              title="这些模板正在测试中"
              description="只有作者可以填表和生成。"
            />
          </div>
        ) : (
          /* 已发布档，或搜索/标签把列表筛空了：兜底文案不能再说「正在测试中」，
             否则用户会以为整批模板都在测试，而不是自己筛得太窄。 */
          <div className="p-6">
            <EmptyState
              title="左侧选一个模板"
              description="用搜索和标签缩小范围，或切换状态。"
            />
          </div>
        )}
      </aside>

      {/* 移动端操作条：右栏在窄屏会落到卡片流底部，挑完模板要滚完整页才能生成。
          这里只留「当前模板 + 下一步」：缺素材就带去填写，齐全就直接确认。 */}
      {!isDesktop && spec && version && (
        <BottomActionBar>
          <div className="flex flex-col gap-2">
          <div className="flex items-center gap-3">
            <div className="min-w-0 flex-1">
              <div className="truncate text-body font-medium text-ink">{spec.name}</div>
              <div className="truncate text-micro text-ink-mute">
                v{version.version} · {model?.label ?? modelId}
              </div>
            </div>
            {missing.length > 0 ? (
              <Button
                className="shrink-0"
                variant="secondary"
                onClick={() => document.getElementById('template-form')?.scrollIntoView({ behavior: 'smooth' })}
              >
                填写 {missing.length} 项
              </Button>
            ) : (
              <Button
                className="shrink-0"
                variant="primary"
                disabled={busy || modelMissing}
                onClick={startGenerate}
              >
                <Play size={13} />
                {busy
                  ? compile.isPending
                    ? '生成提示词中…'
                    : '提交中…'
                  : kind === 'image'
                    ? '生成图片'
                    : '生成视频'}
              </Button>
            )}
          </div>
          {ownTesting && (
            <>
              <Button
                block
                variant="secondary"
                disabled={publish.isPending}
                onClick={() => void publishOwnTesting()}
                icon={<Rocket size={13} />}
              >
                {publish.isPending ? '发布中…' : '一键发布'}
              </Button>
              {publishError && (
                <p role="alert" className="text-meta text-danger">
                  {publishError}
                </p>
              )}
            </>
          )}
          </div>
        </BottomActionBar>
      )}

      {/* 窄屏的标签筛选弹层：用共享 Modal —— 焦点陷阱、Esc 关闭、关闭后归还焦点
          都在那个组件里验过，不另造一个底部抽屉（另造就要再验一遍键盘路径）。 */}
      <Modal
        open={filterOpen}
        onClose={() => setFilterOpen(false)}
        title="标签筛选"
        width={520}
      >
        <div className="p-4">
          <SpecTagBar
            tags={tags}
            selected={selectedTagIds}
            busy={tagsQuery.isPending || tagsQuery.isFetching}
            onChange={setSelectedTagIds}
          />
        </div>
      </Modal>

      <AssetPicker
        open={picker !== null}
        kind={slotTypeOf(pickerSlot?.type ?? 'image')}
        /* 槽位的标签决定候选集：这里与封装页的固定选择器看的是同一批素材。 */
        tagIds={pickerSlot?.tagIds ?? []}
        selected={pickerSlot ? displaySlotValues(pickerSlot.key, values) : []}
        onClose={() => setPicker(null)}
        onToggle={togglePick}
      />

      {/* 二次确认：生成会提交一条真实的任务（可能扣积分），按下之前把这次
          会发生什么摊开。素材还缺时按钮本来就是灰的，所以这个框只在
          「确实要提交」的时候出现。 */}
      <ConfirmDialog
        open={confirming}
        title={kind === 'image' ? '确认生成图片？' : '确认生成视频？'}
        description="提交后会排队生成，可在任务中心查看进度。"
        details={confirm.rows.map(row => ({label: row.label, value: row.value}))}
        {...(confirm.notice ? {notice: confirm.notice} : {})}
        noticeTone={confirm.noticeTone}
        confirmLabel={kind === 'image' ? '生成图片' : '生成视频'}
        busy={busy}
        onCancel={() => setConfirming(false)}
        onConfirm={() => void submit()}
      />
    </div>
  );
}
