import { db } from '@/mocks/db';
import type { MockContext, MockRoute } from '@/mocks/kernel';

/**
 * 用量看板的 mock。
 *
 * 口径与后端一致（`core/ports/usage_metrics.py` 的 `aggregate_rows`）：
 * - `total` 是尝试次数（所有行）；
 * - `quantity`（已产出数量）与 `durationSec`（已产出时长）**只计成功行**；
 * - 时间一律 UTC，桶边界按自然日 / 自然周（周一起点）。
 *
 * 数据源复用 `mocks/db.ts` 里的任务与生图作业，所以 mock 模式下看板和任务中心
 * 看到的是同一批记录 —— 改一条任务状态，两处一起变，不会出现「看板说 12 条、
 * 任务中心说 13 条」。
 */

/** mock 里「我」的账号 id（与 `mocks/db.ts` 里任务的作者一致）。 */
const ME = 'u_001';

type Bucket = 'succeeded' | 'failed' | 'pending';

const BUCKET_LABELS: Record<Bucket, string> = {
  succeeded: '已产出',
  failed: '失败',
  pending: '进行中',
};

interface MockRow {
  id: string;
  source: string;
  title: string;
  /** 原始状态词（视频 `completed`，生图 `succeeded`） */
  status: string;
  modelId: string;
  modelName: string;
  quantity: number;
  durationSec: number;
  createdAt: string;
  ownerId: string;
  ownerName: string;
  kind: string;
  detailUrl: string;
  /** 模板快照；直接生成（生图 mock）为 null，与后端 `UsageRecordOut` 同形状 */
  templateKey: string | null;
  templateName: string | null;
}

/** 模板快照：mock 的任务本身没有模板，按序号稳定地挂几个，好让「按模板」不是空的。 */
const MOCK_TEMPLATES = [
  {key: 'product-replace', name: '商品替换'},
  {key: 'person-swap', name: '人物替换'},
  {key: 'scene-restyle', name: '场景重绘'},
] as const;

/** 每 4 条里留 1 条「直接生成」（没有模板快照），与真实数据同形状。 */
function templateOf(index: number): {key: string; name: string} | null {
  return index % 4 === 3 ? null : MOCK_TEMPLATES[index % MOCK_TEMPLATES.length];
}

/** 状态词 → 三桶。与后端 `classify_status` 同义。 */
function classify(status: string): Bucket {
  const normalized = (status || '').trim().toLowerCase();
  if (['succeeded', 'completed', 'success', 'done'].includes(normalized)) return 'succeeded';
  if (['failed', 'error', 'cancelled', 'canceled'].includes(normalized)) return 'failed';
  return 'pending';
}

function slug(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

/** 视频 + 生图两路记录。 */
function buildRows(): MockRow[] {
  const video: MockRow[] = db.tasks.map((task, index) => {
    const template = templateOf(index);
    return {
      id: task.id,
      source: 'video',
      title: task.title,
      status: task.status,
      modelId: slug(task.model),
      modelName: task.model,
      quantity: 1,
      durationSec: task.durationSec,
      createdAt: task.createdAt,
      ownerId: task.authorId,
      ownerName: task.authorName,
      // mock 的任务没有参考图，一律算文生视频
      kind: '文生视频',
      detailUrl: `/tasks?source=video&keyword=${task.id}`,
      templateKey: template?.key ?? null,
      templateName: template?.name ?? null,
    };
  });

  const image: MockRow[] = db.imageJobs.map((job) => ({
    id: job.id,
    source: 'image',
    title: job.name,
    status: job.status,
    modelId: job.modelId ?? '',
    modelName: job.model ?? '',
    quantity: job.count ?? 1,
    durationSec: 0,
    createdAt: job.createdAt,
    ownerId: ME,
    ownerName: '',
    kind: '生图',
    detailUrl: `/image?job=${job.id}`,
    // 生图是直接生成：没有模板快照，看板把它归到「未使用模板」
    templateKey: null,
    templateName: null,
  }));

  return [...video, ...image];
}

/** UTC 日期串。 */
function dayKey(iso: string): string {
  return iso.slice(0, 10);
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

function shiftDays(day: string, delta: number): string {
  const moment = new Date(`${day}T00:00:00Z`);
  return new Date(moment.getTime() + delta * 86_400_000).toISOString().slice(0, 10);
}

interface Range {
  start: string;
  end: string;
}

function resolveRange(ctx: MockContext): Range {
  const end = String(ctx.params.end ?? today()).slice(0, 10);
  const start = String(ctx.params.start ?? shiftDays(end, -29)).slice(0, 10);
  return { start, end };
}

/** 区间 + 数据范围过滤后的行。 */
function selectRows(ctx: MockContext, range: Range): MockRow[] {
  const scope = ctx.params.scope === 'all' ? 'all' : 'mine';
  return buildRows().filter((row) => {
    const key = dayKey(row.createdAt);
    if (key < range.start || key > range.end) return false;
    if (scope === 'mine' && row.ownerId !== ME) return false;
    return true;
  });
}

/** 区间内应有的全部桶（空的天也要出现，否则折线会「跳过」那天）。 */
function bucketKeys(range: Range, granularity: string): string[] {
  const keys: string[] = [];
  let cursor = range.start;
  if (granularity === 'week') {
    // 对齐到周一（ISO 周起点），与后端 `bucket_key` 一致
    const weekday = new Date(`${cursor}T00:00:00Z`).getUTCDay();
    cursor = shiftDays(cursor, weekday === 0 ? -6 : 1 - weekday);
  }
  const step = granularity === 'week' ? 7 : 1;
  while (cursor <= range.end) {
    keys.push(cursor);
    cursor = shiftDays(cursor, step);
  }
  return keys;
}

/** 一条记录落在哪个趋势桶：按日是当天，按周对齐到周一（与后端 `bucket_key` 一致）。 */
function bucketOf(row: MockRow, granularity: string): string {
  if (granularity !== 'week') return dayKey(row.createdAt);
  const weekday = new Date(row.createdAt).getUTCDay();
  return shiftDays(dayKey(row.createdAt), weekday === 0 ? -6 : 1 - weekday);
}

/** 一条记录的花费。形状与 `UsageCostItemOut` 一致。 */
interface MockCost {
  amountFen: number | null;
  state: 'settled' | 'unknown' | 'free';
  kind: 'money' | 'credits' | null;
  converted: boolean;
  refundedFen: number;
  occurredAt: string | null;
}

/**
 * 演示用的两种特殊账：有退款的一条、免费队列的一条。
 *
 * 写死在稳定的夹具 id 上，不用 `seed % n`：夹具改一条标题就会让取模结果整体
 * 平移，退款样例悄悄消失，而「明细里看不见退款」只会在人肉点开 mock 时才发现。
 */
const REFUNDED_IDS = new Set([
  /* 产品开箱特写 4K 精修版 */
  'T202611051006',
  /* 厨房烹饪特写 手部细节 */
  'T202611051015',
]);
const FREE_ID = 'T202611051011'; /* 直播间口播开场 30s 成片 */

/**
 * mock 的花费有三种状态：
 * - 失败 / 进行中：没有计费数据（`unknown`，金额为 null 而不是 0）；
 * - 成功：已结算，金额由 id 稳定推出 —— 刷新页面数字不会变，否则每次都对不上
 *   自己刚看到的数；
 * - 演示用的 1 条免费队列 + 2 条有退款：明细的「免费不摆金额」「退款要标注」
 *   两条写法在 mock 模式下否则永远看不到。
 * `amountFen` 是**净额**（毛额 − 退款），`refundedFen` 只是给读者看的退款明细。
 */
function costOf(row: MockRow): MockCost {
  if (classify(row.status) !== 'succeeded') {
    return {
      amountFen: null,
      state: 'unknown',
      kind: null,
      converted: false,
      refundedFen: 0,
      occurredAt: null,
    };
  }
  if (row.id === FREE_ID) {
    /* 免费队列：净额 0，且没有可退的账 */
    return {
      amountFen: 0,
      state: 'free',
      kind: null,
      converted: false,
      refundedFen: 0,
      occurredAt: null,
    };
  }
  const seed = [...row.id].reduce((acc, ch) => acc + ch.charCodeAt(0), 0);
  const base = row.source === 'image' ? 30 : 120;
  const gross = base + (seed % 7) * 15;
  const refundedFen = REFUNDED_IDS.has(row.id) ? Math.min(45, gross) : 0;
  /* 每 5 条里 1 条走积分折算：看板据此把金额拆进「折算」而不是「实付」。 */
  const converted = seed % 5 === 0;
  return {
    amountFen: gross - refundedFen,
    state: 'settled',
    kind: converted ? 'credits' : 'money',
    converted,
    refundedFen,
    occurredAt: row.createdAt,
  };
}

/** 花费分解的一行（趋势、按人、按模板共用）。 */
interface CostTally {
  label: string;
  amountFen: number;
  actualFen: number;
  convertedFen: number;
  tasks: number;
}

function emptyTally(label: string): CostTally {
  return { label, amountFen: 0, actualFen: 0, convertedFen: 0, tasks: 0 };
}

/** 把一条花费记进一格。未知金额贡献「没有」而不是 0 元 —— 与后端同一个口径。 */
function accumulate(tally: CostTally, cost: MockCost): void {
  const value = cost.amountFen ?? 0;
  tally.amountFen += value;
  if (cost.converted) tally.convertedFen += value;
  else tally.actualFen += value;
  tally.tasks += 1;
}

/** 按金额从高到低：表的顺序应当先给「花得最多的那一格」。 */
function tallyRows(map: Map<string, CostTally>) {
  return [...map.entries()]
    .sort((a, b) => b[1].amountFen - a[1].amountFen)
    .map(([key, tally]) => ({
      key,
      label: tally.label,
      amountFen: tally.amountFen,
      actualFen: tally.actualFen,
      convertedFen: tally.convertedFen,
      tasks: tally.tasks,
    }));
}

/** 计数块：来源汇总与趋势点共用同一组字段。 */
interface Counts {
  total: number;
  succeeded: number;
  failed: number;
  pending: number;
  quantity: number;
  durationSec: number;
}

function emptyCounts(): Counts {
  return { total: 0, succeeded: 0, failed: 0, pending: 0, quantity: 0, durationSec: 0 };
}

interface MockTemplateUsage {
  templateKey: string;
  templateName: string;
  status: string;
  currentVersion: number;
  firstPublishedAt: string;
  total: number;
  succeeded: number;
  failed: number;
  pending: number;
  successRate: number;
  sources: Array<{
    source: string;
    total: number;
    succeeded: number;
    failed: number;
    pending: number;
    successRate: number;
    quantity: number;
    durationSec: number;
  }>;
}

interface MockTemplateAuthor {
  ownerId: string;
  ownerName: string;
  templateCount: number;
  templates: MockTemplateUsage[];
}

interface MockTemplateSpec {
  key: string;
  name: string;
  ownerId: string;
  ownerName: string;
  status: string;
  currentVersion: number;
  firstPublishedAt: string;
}

/** 封装页签的 mock 模板目录：首发时间相对「今天」往前推，保证落在默认 30 天区间内。 */
function mockTemplateSpecs(): MockTemplateSpec[] {
  const base = today();
  return [
    {
      key: 'product-replace',
      name: '商品替换',
      ownerId: ME,
      ownerName: '我',
      status: 'published',
      currentVersion: 2,
      firstPublishedAt: `${shiftDays(base, -5)}T09:00:00Z`,
    },
    {
      key: 'person-swap',
      name: '人物替换',
      ownerId: ME,
      ownerName: '我',
      status: 'testing',
      currentVersion: 1,
      firstPublishedAt: `${shiftDays(base, -11)}T09:00:00Z`,
    },
    {
      key: 'scene-restyle',
      name: '场景重绘',
      ownerId: 'u_002',
      ownerName: '同事',
      status: 'published',
      currentVersion: 1,
      firstPublishedAt: `${shiftDays(base, -17)}T09:00:00Z`,
    },
  ];
}

export const routes: MockRoute[] = [
  {
    method: 'GET',
    pattern: /^\/usage\/overview$/,
    handler: (ctx: MockContext) => {
      const range = resolveRange(ctx);
      const granularity = ctx.params.granularity === 'week' ? 'week' : 'day';
      const rows = selectRows(ctx, range);

      /* ---- 汇总 ---- */
      let total = 0;
      let succeeded = 0;
      let failed = 0;
      let pending = 0;
      let quantity = 0;
      let durationSec = 0;

      const bySource = new Map<string, Counts>();
      const trend = new Map<string, Counts>();
      const breakdown = new Map<string, { key: string; label: string; total: number; quantity: number; durationSec: number }>();

      const bump = (
        dimension: string,
        key: string,
        label: string,
        bucket: Bucket,
        row: MockRow,
      ) => {
        const slotKey = `${dimension}::${key}`;
        let item = breakdown.get(slotKey);
        if (!item) {
          item = { key, label, total: 0, quantity: 0, durationSec: 0 };
          breakdown.set(slotKey, item);
        }
        item.total += 1;
        if (bucket === 'succeeded') {
          item.quantity += row.quantity;
          item.durationSec += row.durationSec;
        }
      };

      rows.forEach((row) => {
        const bucket = classify(row.status);
        total += 1;
        if (bucket === 'succeeded') {
          succeeded += 1;
          quantity += row.quantity;
          durationSec += row.durationSec;
        } else if (bucket === 'failed') {
          failed += 1;
        } else {
          pending += 1;
        }

        const sourceKey = row.source;
        const sourcePoint = bySource.get(sourceKey) ?? emptyCounts();
        sourcePoint.total += 1;
        sourcePoint[bucket] += 1;
        if (bucket === 'succeeded') {
          sourcePoint.quantity += row.quantity;
          sourcePoint.durationSec += row.durationSec;
        }
        bySource.set(sourceKey, sourcePoint);

        const bucketDay = bucketOf(row, granularity);
        const point = trend.get(bucketDay) ?? emptyCounts();
        point.total += 1;
        point[bucket] += 1;
        if (bucket === 'succeeded') {
          point.quantity += row.quantity;
          point.durationSec += row.durationSec;
        }
        trend.set(bucketDay, point);

        const modelKey = row.modelId || row.modelName || 'unknown';
        bump('model', modelKey, row.modelName || row.modelId || '未知模型', bucket, row);
        bump('kind', row.kind || 'unknown', row.kind || '未知', bucket, row);
        bump('owner', row.ownerId || 'unknown', row.ownerName || row.ownerId || '未知', bucket, row);
        bump('status', bucket, BUCKET_LABELS[bucket], bucket, row);
      });

      const trendPoints = bucketKeys(range, granularity).map((key) => ({
        bucket: key,
        ...(trend.get(key) ?? emptyCounts()),
      }));

      const breakdownRows = [...breakdown.entries()]
        .map(([slotKey, item]) => {
          const dimension = slotKey.split('::')[0];
          return {
            dimension,
            key: item.key,
            label: item.label,
            total: item.total,
            quantity: item.quantity,
            durationSec: item.durationSec,
            share: total ? item.total / total : 0,
          };
        })
        .sort((a, b) => a.dimension.localeCompare(b.dimension) || b.total - a.total);

      return {
        summary: {
          start: `${range.start}T00:00:00Z`,
          end: `${range.end}T23:59:59Z`,
          granularity,
          scope: ctx.params.scope === 'all' ? 'all' : 'mine',
          total,
          succeeded,
          failed,
          pending,
          successRate: total ? succeeded / total : 0,
          quantity,
          durationSec,
          avgDurationSec: succeeded ? durationSec / succeeded : 0,
          sources: [...bySource.entries()].map(([source, point]) => ({
            source,
            total: point.total,
            succeeded: point.succeeded,
            failed: point.failed,
            pending: point.pending,
            quantity: point.quantity,
            durationSec: point.durationSec,
          })),
        },
        trend: trendPoints,
        breakdown: breakdownRows,
        templateUsers: [],
        sources: [...bySource.keys()],
      };
    },
  },
  {
    method: 'GET',
    pattern: /^\/usage\/cost$/,
    handler: (ctx: MockContext) => {
      const range = resolveRange(ctx);
      const granularity = ctx.params.granularity === 'week' ? 'week' : 'day';
      const rows = selectRows(ctx, range);

      const trend = new Map<string, CostTally>();
      const byUser = new Map<string, CostTally>();
      const byTemplate = new Map<string, CostTally>();
      const summary = {
        totalFen: 0,
        actualFen: 0,
        convertedFen: 0,
        coveredTasks: 0,
        uncoveredTasks: 0,
      };

      rows.forEach((row) => {
        const cost = costOf(row);
        const value = cost.amountFen ?? 0;
        /* 覆盖 = 有净额且金额已知；只有未知/预估的算「未覆盖」。一条事件都没有的
           任务两个数都不计 —— mock 里没有这种行，口径与后端保持一致即可。 */
        if (cost.amountFen === null) summary.uncoveredTasks += 1;
        else summary.coveredTasks += 1;
        summary.totalFen += value;
        if (cost.converted) summary.convertedFen += value;
        else summary.actualFen += value;

        const bucketDay = bucketOf(row, granularity);
        const point = trend.get(bucketDay) ?? emptyTally(bucketDay);
        accumulate(point, cost);
        trend.set(bucketDay, point);

        const ownerKey = row.ownerId || 'unknown';
        const owner = byUser.get(ownerKey) ?? emptyTally(row.ownerName || row.ownerId || '未知');
        accumulate(owner, cost);
        byUser.set(ownerKey, owner);

        const templateKey = row.templateKey || 'untemplated';
        const template =
          byTemplate.get(templateKey) ??
          emptyTally(row.templateName || row.templateKey || '未使用模板');
        accumulate(template, cost);
        byTemplate.set(templateKey, template);
      });

      return {
        summary,
        /* 趋势始终按区间补零：空数组会让折线没有轴，前端只能退化成「这个区间不存在」。 */
        trend: bucketKeys(range, granularity).map((key) => {
          const point = trend.get(key);
          return {
            bucket: key,
            amountFen: point?.amountFen ?? 0,
            actualFen: point?.actualFen ?? 0,
            convertedFen: point?.convertedFen ?? 0,
          };
        }),
        byUser: tallyRows(byUser),
        byTemplate: tallyRows(byTemplate),
      };
    },
  },
  {
    method: 'GET',
    pattern: /^\/usage\/template-authors$/,
    handler: (ctx: MockContext) => {
      const range = resolveRange(ctx);
      const scope = ctx.params.scope === 'all' ? 'all' : 'mine';
      /* 使用数据是模板被所有人使用的总量：行不按发起人筛，只按区间筛。 */
      const rows = buildRows().filter((row) => {
        const day = dayKey(row.createdAt);
        return day >= range.start && day <= range.end;
      });
      const specs = mockTemplateSpecs().filter((spec) => {
        const day = spec.firstPublishedAt.slice(0, 10);
        if (day < range.start || day > range.end) return false;
        return scope === 'all' || spec.ownerId === ME;
      });

      const groups = new Map<string, MockTemplateAuthor>();
      specs.forEach((spec) => {
        const buckets = new Map<string, Counts>();
        rows.forEach((row) => {
          if (row.templateKey !== spec.key) return;
          const bucket = classify(row.status);
          const counts = buckets.get(row.source) ?? emptyCounts();
          counts.total += 1;
          counts[bucket] += 1;
          if (bucket === 'succeeded') {
            counts.quantity += row.quantity;
            counts.durationSec += row.durationSec;
          }
          buckets.set(row.source, counts);
        });
        const sources = [...buckets.entries()]
          .sort(([left], [right]) => left.localeCompare(right))
          .map(([source, counts]) => ({
            source,
            total: counts.total,
            succeeded: counts.succeeded,
            failed: counts.failed,
            pending: counts.pending,
            successRate: counts.total ? counts.succeeded / counts.total : 0,
            quantity: counts.quantity,
            durationSec: counts.durationSec,
          }));
        const total = sources.reduce((sum, row) => sum + row.total, 0);
        const succeeded = sources.reduce((sum, row) => sum + row.succeeded, 0);
        const group = groups.get(spec.ownerId) ?? {
          ownerId: spec.ownerId,
          ownerName: spec.ownerName,
          templateCount: 0,
          templates: [],
        };
        group.templates.push({
          templateKey: spec.key,
          templateName: spec.name,
          status: spec.status,
          currentVersion: spec.currentVersion,
          firstPublishedAt: spec.firstPublishedAt,
          total,
          succeeded,
          failed: sources.reduce((sum, row) => sum + row.failed, 0),
          pending: sources.reduce((sum, row) => sum + row.pending, 0),
          successRate: total ? succeeded / total : 0,
          sources,
        });
        group.templateCount = group.templates.length;
        groups.set(spec.ownerId, group);
      });

      const authors = [...groups.values()].sort(
        (left, right) =>
          right.templateCount - left.templateCount || left.ownerId.localeCompare(right.ownerId),
      );
      const items = authors.flatMap((author) => author.templates);
      const total = items.reduce((sum, item) => sum + item.total, 0);
      const succeeded = items.reduce((sum, item) => sum + item.succeeded, 0);
      return {
        start: `${range.start}T00:00:00Z`,
        end: `${range.end}T23:59:59Z`,
        scope,
        clamped: false,
        templateCount: items.length,
        authorCount: authors.length,
        total,
        succeeded,
        failed: items.reduce((sum, item) => sum + item.failed, 0),
        pending: items.reduce((sum, item) => sum + item.pending, 0),
        successRate: total ? succeeded / total : 0,
        authors,
        sources: [...new Set(rows.map((row) => row.source))].sort(),
      };
    },
  },
  {
    method: 'GET',
    pattern: /^\/usage\/records$/,
    handler: (ctx: MockContext) => {
      const range = resolveRange(ctx);
      const rows = selectRows(ctx, range).sort((a, b) =>
        a.createdAt === b.createdAt ? b.id.localeCompare(a.id) : a.createdAt < b.createdAt ? 1 : -1,
      );

      const page = Math.max(1, Number(ctx.params.page) || 1);
      const pageSize = Math.max(1, Math.min(100, Number(ctx.params.pageSize) || 24));
      const window = rows.slice((page - 1) * pageSize, page * pageSize);

      return {
        items: window.map((row) => ({
          id: row.id,
          source: row.source,
          title: row.title,
          status: row.status,
          modelId: row.modelId,
          modelName: row.modelName,
          quantity: row.quantity,
          durationSec: row.durationSec,
          createdAt: row.createdAt,
          ownerId: row.ownerId,
          ownerName: row.ownerName,
          detailUrl: row.detailUrl,
          templateKey: row.templateKey,
          templateName: row.templateName,
          cost: costOf(row),
        })),
        total: rows.length,
        page,
        pageSize,
      };
    },
  },
];
