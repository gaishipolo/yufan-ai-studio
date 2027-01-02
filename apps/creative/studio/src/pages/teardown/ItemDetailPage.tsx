import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import type { MouseEvent as ReactMouseEvent } from 'react';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  ArrowLeft,
  ArrowUp,
  ChevronRight,
  Copy,
  Download,
  ExternalLink,
  GitCompareArrows,
  Layers,
  Link2,
  NotebookPen,
  Pause,
  Pencil,
  Play,
  RotateCcw,
  Smartphone,
  Sparkles,
  Upload,
  Wand2,
} from 'lucide-react';
import {
  Button,
  Chip,
  CoverImage,
  ErrorState,
  FormField,
  Modal,
  Notice,
  Panel,
  PanelHeader,
  Select,
  Skeleton,
} from '@/shared/ui';
import { HoverPreview } from '@/shared/ui/HoverPreview';
import { useHoverPreviewArmed } from '@/shared/ui/useHoverPreview';
import { useCan } from '@/shared/access';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { saveBlob } from '@/shared/lib/download';
import { useMediaQuery } from '@/shared/hooks/useMediaQuery';
import type { ContentScriptBenchmarkIn, ContentScriptSegmentIn } from '@/shared/api/schema';
import { teardownApi } from '@app/entities/teardown/api/teardown.api';
import { MAX_BENCHMARKS_PER_SEGMENT } from '@app/features/teardown/content-scripts/meta';
import {
  teardownKeys,
  useBackfillCreative,
  useClassifyCreative,
  useCompetitors,
  useCreateContentScript,
  useCreateReport,
  useResumeReport,
  useRetryFailedShots,
  useRuleBindings,
  useCreativeItem,
  useItemReports,
  useProducts,
  useReport,
  useReportOriginals,
  useRestoreReport,
  useReviseReport,
  useTemplates,
  useTagGroups,
  useUpdateReportTags,
} from '@app/entities/teardown/api/teardown.queries';
import {
  STAGE_LABEL,
  badgeLabel,
  exportReportCsv,
  exportReportXls,
  formatClock,
  formatDateTime,
  formatRange,
  groupShotsBySegmentLabel,
  mergeAdjacentSegments,
  stageBlockClass,
} from '@app/entities/teardown/model/format';
import { awaitsCreativeSource, creativeDownloadState } from '@app/entities/teardown/model/selectors';
import {
  isConsecutiveShotSelection,
  normalizeShotSelection,
  shotClipFileName,
} from '@app/entities/teardown/model/shotClip';
import {
  MAX_SHOT_SECONDS,
  isContiguousShotIndexes,
  round2,
  shotSeconds,
} from '@app/entities/teardown/model/shotRange';
import type {
  OwnershipKind,
  ReportRestoreInput,
  ReportShot,
  ReportStage,
  StructureSegment,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import type { DetailLocationState, LibraryLocationState } from './libraryViewSnapshot';
import { TagEditModal } from '@app/features/teardown/ui/TagEditModal';
import { ReportReviseModal } from '@app/features/teardown/ui/ReportReviseModal';
import { ShotEditModal } from '@app/features/teardown/ui/ShotEditModal';
import { ShotTranscriptLines } from '@app/features/teardown/ui/ShotTranscriptLines';
import { MixcutDraftModal } from '@app/features/teardown/ui/MixcutDraftModal';
import { ScriptModal } from '@app/features/teardown/ui/ScriptModal';
import { QrAddressModal } from '@app/features/teardown/ui/QrAddressModal';
import { ReportFeedbackPanel } from '@app/features/teardown/ui/ReportFeedbackPanel';
import { ReportMetricsPanel } from '@app/features/teardown/ui/ReportMetricsPanel';
import { ReportRawArchive } from '@app/features/teardown/ui/ReportRawArchive';
import { ReportEvidencePanel } from '@app/features/teardown/ui/ReportEvidencePanel';

const STEP_LABELS = ['分段', '转写', '翻译', '逐镜头', '综合'];

/** 复刻弹窗未打开时的空选区（保持引用稳定，避免弹窗副作用重复触发）。 */
const NO_SHOT_INDICES: number[] = [];

const STAGE_STEP: Record<ReportStage, number> = {
  preflight: 0,
  probing: 0,
  segmenting: 0,
  transcribing: 1,
  translating: 2,
  visual: 3,
  audio: 4,
  macro: 4,
  resplit: 3,
  done: 5,
};

function formatTokens(value: number): string {
  return value.toLocaleString('zh-CN');
}

function formatCost(value: number): string {
  if (value === 0) return '0';
  return value >= 0.01 ? value.toFixed(4) : value.toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
}

const USAGE_STAGE_LABELS: Record<string, string> = {
  translate: '翻译',
  visual: '视觉',
  macro: '综合',
};

function langLabel(language: string): string {
  if (language === 'zh') return '中文（自动识别）';
  if (language === 'ja') return '日语（自动识别）';
  if (language === 'en') return '英语（自动识别）';
  return language.toUpperCase() + '（自动识别）';
}

function asrUsageLabel(
  asr?: {
    status?: string;
    provider?: string;
    model?: string;
    degraded?: boolean;
    error?: string;
  } | null,
): string {
  if (!asr || !asr.status || asr.status === 'unknown') return '未记录（旧版拆解结果）';
  if (asr.status === 'skipped') return '未转写（视频无音轨）';
  if (asr.status === 'failed') return `转写失败${asr.error ? `：${asr.error}` : ''}`;
  if (!asr.provider) return '未记录（旧版拆解结果）';
  const provider =
    asr.provider === 'local' || asr.provider === 'faster-whisper'
      ? '本地 faster-whisper'
      : asr.provider;
  const model = asr.model ? `（${asr.model}）` : '';
  return `${provider}${model}${asr.degraded ? ' · 已降级' : ''}`;
}

const chipForm = 'inline-flex items-center rounded-xs border border-gold-line bg-warn-soft px-1.5 py-px text-meta leading-[16px] text-warn-deep';
const chipTech = 'inline-flex items-center rounded-xs border border-primary-line bg-primary-soft px-1.5 py-px text-meta leading-[16px] text-primary-deep';
const chipCustom = 'inline-flex items-center rounded-xs border border-line bg-panel-soft px-1.5 py-px text-meta leading-[16px] text-ink-soft';

function OriginalHint({
  text,
  busy,
  onRestore,
}: {
  text: string;
  busy: boolean;
  onRestore: () => void;
}) {
  return (
    <div className="mt-1 flex max-w-full items-center gap-1.5 text-meta leading-relaxed text-ink-mute">
      <span className="min-w-0 truncate" title={'AI 原值：' + text}>
        AI 原值：{text}
      </span>
      <button
        type="button"
        disabled={busy}
        title="恢复 AI 原值"
        className="inline-flex shrink-0 items-center gap-0.5 rounded-xs px-1 py-0.5 text-meta text-primary transition-colors hover:bg-primary-soft disabled:opacity-40"
        onClick={(e) => {
          e.stopPropagation();
          onRestore();
        }}
      >
        <RotateCcw size={10} />
        恢复
      </button>
    </div>
  );
}

function originalValueText(value: string | string[] | null | undefined): string {
  if (Array.isArray(value)) return value.length > 0 ? value.join('、') : '（空）';
  return value && value.trim() ? value : '（空）';
}

export default function ItemDetailPage() {
  const { itemId } = useParams<{ itemId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const qc = useQueryClient();
  const isDesktop = useMediaQuery('(min-width: 1024px)');

  const itemQ = useCreativeItem(itemId);
  const reportsQ = useItemReports(itemId);
  const templatesQ = useTemplates();
  const ruleBindingsQ = useRuleBindings();
  const tagGroupsQ = useTagGroups();
  const productsQ = useProducts();
  const competitorsQ = useCompetitors();
  const canManage = useCan('teardown:manage');
  const canAnalyze = useCan('teardown:analyze');
  const canWriteScript = useCan('teardown:script_write');
  const canWriteFramework = useCan('mixcut:framework:write');
  const createReport = useCreateReport();
  const resumeReport = useResumeReport();
  const retryFailedShots = useRetryFailedShots();
  const classify = useClassifyCreative();
  const backfill = useBackfillCreative();
  const backfillInputRef = useRef<HTMLInputElement | null>(null);
  const updateTags = useUpdateReportTags();
  const restoreReport = useRestoreReport();
  const reviseReport = useReviseReport();
  const createScript = useCreateContentScript();

  const item = itemQ.data;
  const awaitsSource = Boolean(item && awaitsCreativeSource(item));
  const downloadState = item ? creativeDownloadState(item) : '';
  const linkDownloading =
    awaitsSource && (downloadState === 'queued' || downloadState === 'downloading');
  const linkDownloadFailed = awaitsSource && downloadState === 'failed';
  const linkDownloadNote = item?.origin === 'link'
    ? linkDownloading
      ? '正在后台下载抖音视频，完成后自动可预览和拆解。'
      : linkDownloadFailed
        ? `自动下载失败：${item.importError || '请稍后重试'}。可重新粘贴链接重试，或上传视频补片。`
        : '链接条目还没有视频，上传视频补片后即可预览和拆解。'
    : '采集条目还没有视频，上传视频补片后即可预览和拆解。';
  const reports = reportsQ.data ?? [];
  const [selectedReportId, setSelectedReportId] = useState<string | null>(() => searchParams.get('report'));
  const activeReportId = selectedReportId && reports.some((r) => r.id === selectedReportId)
    ? selectedReportId
    : item?.latestReportId ?? reports[0]?.id ?? null;
  const reportQ = useReport(activeReportId ?? undefined);
  const activeReport = reportQ.data ?? null;

  /* 报告进入终态时，刷新视频与历史报告列表 */
  const lastStatusRef = useRef<string | undefined>(undefined);
  useEffect(() => {
    const st = reportQ.data?.status;
    if (st && lastStatusRef.current && lastStatusRef.current !== st && (st === 'succeeded' || st === 'failed')) {
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(itemId ?? '') });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(itemId ?? '') });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    }
    lastStatusRef.current = st;
  }, [reportQ.data?.status, itemId, qc]);

  /* 播放器：真实接口带签名 videoUrl 时用 <video> 播放，纯 mock 仍走原模拟播放 */
  const duration = item?.durationSec ?? 0;
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const hasVideo = Boolean(item?.videoUrl);
  useEffect(() => {
    setCurrentTime(0);
    setPlaying(false);
  }, [itemId]);
  useEffect(() => {
    if (hasVideo || !playing || duration <= 0) return;
    const timer = window.setInterval(() => {
      setCurrentTime((prev) => Math.min(duration, prev + 0.1));
    }, 100);
    return () => window.clearInterval(timer);
  }, [hasVideo, playing, duration]);
  useEffect(() => {
    if (!hasVideo && playing && duration > 0 && currentTime >= duration) setPlaying(false);
  }, [hasVideo, playing, currentTime, duration]);
  const togglePlay = () => {
    const video = videoRef.current;
    if (!video) {
      setPlaying((prev) => !prev);
      return;
    }
    if (video.paused) void video.play().catch(() => setPlaying(false));
    else video.pause();
  };
  const seek = (sec: number) => {
    const limit = duration || videoRef.current?.duration || 0;
    const next = Math.max(0, Math.min(limit, sec));
    const video = videoRef.current;
    if (video) {
      video.currentTime = next;
      setCurrentTime(next);
      void video.play().catch(() => setPlaying(false));
      return;
    }
    setCurrentTime(next);
    setPlaying(true);
  };

  /* 从拆片对比按段落块跳转时，?t=秒 定位到对应时间点 */
  const pendingSeekRef = useRef<number | null>(null);
  const applyPendingSeek = () => {
    const t = pendingSeekRef.current;
    const video = videoRef.current;
    if (t === null || !video || video.readyState < 1) return;
    pendingSeekRef.current = null;
    const limit = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : duration;
    const next = Math.max(0, limit > 0 ? Math.min(limit, t) : t);
    video.currentTime = next;
    setCurrentTime(next);
  };
  useEffect(() => {
    const raw = Number(searchParams.get('t'));
    if (!Number.isFinite(raw) || raw <= 0) {
      pendingSeekRef.current = null;
      return;
    }
    pendingSeekRef.current = raw;
    if (!hasVideo) {
      const limit = item?.durationSec ?? 0;
      const next = Math.max(0, limit > 0 ? Math.min(limit, raw) : raw);
      setCurrentTime(next);
      pendingSeekRef.current = null;
      return;
    }
    applyPendingSeek();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [itemId, hasVideo, item?.durationSec, searchParams]);

  /* 弹窗状态 */
  const [analyzeOpen, setAnalyzeOpen] = useState(false);
  const [templateId, setTemplateId] = useState('');
  const [shotPreview, setShotPreview] = useState<{
    shot: ReportShot;
    pointer: { x: number; y: number };
    width: number | null;
    height: number | null;
  } | null>(null);
  const shotPreviewArmed = useHoverPreviewArmed(shotPreview ? String(shotPreview.shot.index) : null);
  const [selectedShotIndexes, setSelectedShotIndexes] = useState<number[]>([]);
  const [shotClipBusy, setShotClipBusy] = useState('');
  const [sellingOpen, setSellingOpen] = useState(false);
  const [highlightShot, setHighlightShot] = useState<number | null>(null);
  useEffect(() => {
    setSelectedShotIndexes([]);
    setSellingOpen(false);
    setEditingShotIndex(null);
    setScriptShotIds([]);
  }, [activeReportId]);
  const [analyzeError, setAnalyzeError] = useState('');
  const [classifyOpen, setClassifyOpen] = useState(false);
  const [cProductId, setCProductId] = useState('');
  const [cOwnership, setCOwnership] = useState<OwnershipKind>('');
  const [cCompetitorId, setCCompetitorId] = useState('');
  const [classifyError, setClassifyError] = useState('');
  const [tagOpen, setTagOpen] = useState(false);
  const [reviseOpen, setReviseOpen] = useState(false);
  const [editingShotIndex, setEditingShotIndex] = useState<number | null>(null);
  const [scriptShotIndices, setScriptShotIndices] = useState<number[] | null>(null);
  const [scriptShotIds, setScriptShotIds] = useState<string[]>([]);
  const [mixcutOpen, setMixcutOpen] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportXlsxBusy, setExportXlsxBusy] = useState(false);
  const [editingShotTags, setEditingShotTags] = useState<number | null>(null);
  const [shotTagDraft, setShotTagDraft] = useState<string[]>([]);
  const [restoringKey, setRestoringKey] = useState<string | null>(null);
  const [segmentBusy, setSegmentBusy] = useState<number | null>(null);
  const wasAnalyzingRef = useRef(false);

  const completed = Boolean(activeReport && activeReport.status === 'succeeded' && activeReport.result);
  const originalsQ = useReportOriginals(activeReportId ?? undefined, completed && canManage);
  const originals = originalsQ.data;
  const shotParam = searchParams.get('shot') ?? '';
  /* ?shot=<index> 深链：定位到对应镜头（滚动高亮 + 跳到该镜头时间） */
  useEffect(() => {
    if (!shotParam) {
      setHighlightShot(null);
      return;
    }
    const index = Number(shotParam);
    const shots = completed && activeReport?.result ? activeReport.result.shots : [];
    if (!Number.isInteger(index) || shots.length === 0) return;
    const shot = shots.find((s) => s.index === index);
    if (!shot) return;
    setHighlightShot(index);
    pendingSeekRef.current = shot.startSec;
    if (!hasVideo) {
      const limit = item?.durationSec ?? 0;
      setCurrentTime(Math.max(0, limit > 0 ? Math.min(limit, shot.startSec) : shot.startSec));
      pendingSeekRef.current = null;
    } else {
      applyPendingSeek();
    }
    const timer = window.setTimeout(() => {
      const el = document.getElementById('shot-' + index);
      el?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
    }, 80);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shotParam, activeReport?.result, completed, hasVideo, item?.durationSec]);

  const doRestore = async (key: string, body: ReportRestoreInput) => {
    if (!activeReport) return;
    setRestoringKey(key);
    try {
      await restoreReport.mutateAsync({ reportId: activeReport.id, restore: body });
      toast('已恢复 AI 原值', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '恢复 AI 原值失败', 'error');
    } finally {
      setRestoringKey(null);
    }
  };
  const changeTranscriptSpeaker = async (
    shot: ReportShot,
    lineIndex: number,
    speaker: string,
  ) => {
    if (!activeReport) return;
    try {
      await reviseReport.mutateAsync({
        reportId: activeReport.id,
        revision: {
          shots: [
            {
              shotIndex: shot.index,
              transcriptSpeakers: [{ lineIndex, speaker }],
            },
          ],
        },
      });
      toast('说话人已更新', 'success');
    } catch (e) {
      toast(e instanceof Error && e.message ? e.message : '修改说话人失败', 'error');
      throw e;
    }
  };
  const restoreTranscriptSpeaker = async (shotIndex: number, lineIndex: number) => {
    if (!activeReport) return;
    const key = 'speaker:' + shotIndex + ':' + lineIndex;
    setRestoringKey(key);
    try {
      await restoreReport.mutateAsync({
        reportId: activeReport.id,
        restore: { shots: [{ shotIndex, transcriptSpeakers: [lineIndex] }] },
      });
      toast('已恢复 AI 原值', 'success');
    } catch (e) {
      toast(e instanceof Error && e.message ? e.message : '恢复 AI 原值失败', 'error');
    } finally {
      setRestoringKey(null);
    }
  };
  const changeShotSegment = (shot: ReportShot, nextSegmentIndex: number) => {
    if (!activeReport || nextSegmentIndex === shot.segmentIndex || segmentBusy !== null) return;
    setSegmentBusy(shot.index);
    void reviseReport
      .mutateAsync({
        reportId: activeReport.id,
        revision: { shots: [{ shotIndex: shot.index, segmentIndex: nextSegmentIndex }] },
      })
      .then(() => toast('段落已更新', 'success'))
      .catch((e) => toast(e instanceof Error && e.message ? e.message : '修改段落失败', 'error'))
      .finally(() => setSegmentBusy(null));
  };
  const isAnalyzing = activeReport
    ? activeReport.status === 'queued' || activeReport.status === 'running'
    : item?.status === 'analyzing';
  const isFailed = activeReport ? activeReport.status === 'failed' : item?.status === 'failed';
  useEffect(() => {
    if (isAnalyzing) {
      wasAnalyzingRef.current = true;
      return;
    }
    if (!wasAnalyzingRef.current) return;
    wasAnalyzingRef.current = false;
    if (!activeReportId) return;
    void qc.invalidateQueries({ queryKey: teardownKeys.reportOriginals(activeReportId) });
    void qc.invalidateQueries({ queryKey: teardownKeys.reportEvidence(activeReportId) });
    void qc.invalidateQueries({ queryKey: teardownKeys.reportRaw(activeReportId) });
    void qc.invalidateQueries({ queryKey: teardownKeys.scriptTasks });
    void qc.invalidateQueries({ queryKey: teardownKeys.scriptsByReport(activeReportId) });
  }, [isAnalyzing, activeReportId, qc]);

  const templates = templatesQ.data ?? [];
  const products = productsQ.data ?? [];
  const competitors = (competitorsQ.data ?? []).filter((c) => c.status === 'active' || c.id === item?.competitorId);
  const product = products.find((p) => p.id === item?.productId);
  const ruleBindings = ruleBindingsQ.data;
  const defaultRule = (() => {
    if (!item) return null;
    const productId = item.productId ?? '';
    const productBinding = productId
      ? ruleBindings?.products.find((b) => b.productId === productId && b.templateId)
      : undefined;
    const companyBinding =
      ruleBindings?.company && ruleBindings.company.templateId ? ruleBindings.company : null;
    const binding = productBinding ?? companyBinding;
    const source = productBinding ? '商品默认' : companyBinding ? '公司默认' : '内置模板';
    const resolvedId = binding?.templateId || 'builtin';
    const templateName =
      templates.find((t) => t.id === resolvedId)?.name || binding?.templateName || resolvedId;
    return { source, templateName };
  })();

  const functionGroup = useMemo(() => {
    if (!tagGroupsQ.data || !activeReport) return undefined;
    return (
      tagGroupsQ.data.find((g) => g.id === activeReport.templateSnapshot.shotTagGroupId) ??
      tagGroupsQ.data.find((g) => g.purpose === 'shot')
    );
  }, [tagGroupsQ.data, activeReport]);

  if (itemQ.isLoading) {
    return (
      <TeardownShell>
        <div className="flex flex-col gap-3">
          <Skeleton className="h-20 w-full" />
          <div className="flex gap-4">
            <Skeleton className="hidden h-[420px] w-[300px] lg:block" />
            <Skeleton className="h-[420px] flex-1" />
          </div>
        </div>
      </TeardownShell>
    );
  }
  if (itemQ.isError || !item) {
    return (
      <TeardownShell>
        <ErrorState title="视频加载失败" error={itemQ.error ?? new Error('创意视频不存在')} onRetry={() => void itemQ.refetch()} />
      </TeardownShell>
    );
  }

  const startShotPreview =
    (shot: ReportShot) => (e: ReactMouseEvent<HTMLImageElement>) => {
      if (!shot.keyframeUrl) return;
      setShotPreview({
        shot,
        pointer: { x: e.clientX, y: e.clientY },
        width: e.currentTarget.naturalWidth || null,
        height: e.currentTarget.naturalHeight || null,
      });
    };
  const moveShotPreview =
    (shot: ReportShot) => (e: ReactMouseEvent<HTMLImageElement>) => {
      setShotPreview((prev) =>
        prev && prev.shot.index === shot.index
          ? { ...prev, pointer: { x: e.clientX, y: e.clientY } }
          : prev,
      );
    };
  const endShotPreview = (shot: ReportShot) => () => {
    setShotPreview((prev) => (prev?.shot.index === shot.index ? null : prev));
  };

  const copyPageLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast('已复制当前页面链接', 'success');
    } catch {
      toast('复制失败，请手动复制地址栏链接', 'error');
    }
  };

  const openAnalyze = () => {
    setTemplateId('');
    setAnalyzeError('');
    setAnalyzeOpen(true);
  };

  /* 补跑失败镜头：仅已完成且有 vision_failed 镜头的报告可用（原地更新） */
  const retryFailedShotsNow = () => {
    if (!activeReport) return;
    retryFailedShots.mutate(activeReport.id, {
      onSuccess: () => {
        setPlaying(false);
        toast('已开始补跑失败镜头', 'success');
      },
      onError: (e) => toast(e instanceof Error ? e.message : '补跑失败镜头失败', 'error'),
    });
  };

  /* 继续拆解：仅失败报告可用，原地续跑（复用已完成的转写与逐镜头结果） */
  const resumeAnalyze = () => {
    if (!activeReport) return;
    resumeReport.mutate(activeReport.id, {
      onSuccess: () => {
        setPlaying(false);
        toast('已继续拆解', 'success');
      },
      onError: (e) => toast(e instanceof Error ? e.message : '继续拆解失败', 'error'),
    });
  };

  const submitAnalyze = () => {
    setAnalyzeError('');
    createReport.mutate(
      { itemId: item.id, templateId },
      {
        onSuccess: (data) => {
          setSelectedReportId(data.id);
          setAnalyzeOpen(false);
          setPlaying(false);
          toast(data.status === 'succeeded' ? '已复用同条件的历史拆解结果' : '已开始拆解', 'success');
        },
        onError: (e) => setAnalyzeError(e instanceof Error ? e.message : '发起拆解失败'),
      },
    );
  };

  const openClassify = () => {
    setCProductId(item.productId ?? '');
    setCOwnership(item.ownershipKind);
    setCCompetitorId(item.competitorId ?? '');
    setClassifyError('');
    setClassifyOpen(true);
  };

  const submitClassify = () => {
    setClassifyError('');
    if (cOwnership === 'competitor' && !cCompetitorId) {
      setClassifyError('请选择归属竞品');
      return;
    }
    classify.mutate(
      {
        id: item.id,
        productId: cProductId || null,
        ownershipKind: cOwnership,
        competitorId: cOwnership === 'competitor' ? cCompetitorId : null,
      },
      {
        onSuccess: () => {
          toast('分类已保存', 'success');
          setClassifyOpen(false);
        },
        onError: (e) => setClassifyError(e instanceof Error ? e.message : '保存失败'),
      },
    );
  };

  const startEditShotTags = (shot: ReportShot) => {
    if (!functionGroup) return;
    setEditingShotTags(shot.index);
    setShotTagDraft(shot.functionTags.map((t) => t.tagId));
  };

  const toggleShotTag = (tagId: string) => {
    setShotTagDraft((prev) => {
      if (functionGroup?.selectionMode === 'single') return prev.includes(tagId) ? [] : [tagId];
      return prev.includes(tagId) ? prev.filter((x) => x !== tagId) : [...prev, tagId];
    });
  };

  const saveShotTags = (shotIndex: number) => {
    if (!activeReport) return;
    updateTags.mutate(
      { reportId: activeReport.id, update: { shotFunctionTags: [{ shotIndex, tagIds: shotTagDraft }] } },
      {
        onSuccess: (updated) => {
          qc.setQueryData(teardownKeys.report(updated.id), updated);
          setEditingShotTags(null);
          toast('功能标签已更新', 'success');
        },
        onError: (e) => toast(e instanceof Error ? e.message : '保存功能标签失败', 'error'),
      },
    );
  };

  const doBackfill = (file: File) => {
    if (!item || !awaitsSource) return;
    backfill.mutate(
      { itemId: item.id, file },
      {
        onSuccess: () => toast('视频已补片，正在自动拆解', 'success'),
        onError: (err) =>
          toast(err instanceof Error && err.message ? err.message : '补片失败，请稍后重试', 'error'),
      },
    );
  };

  const totalPct = activeReport?.progressPct ?? 0;
  const stepIdx = activeReport ? STAGE_STEP[activeReport.stage] ?? 0 : 0;

  const res = completed && activeReport?.result ? activeReport.result : null;
  const transcriptCopyText = res
    ? res.transcriptSegments
        .map((seg) => {
          const both = seg.original !== seg.zh;
          const time = formatClock(seg.startSec);
          if (both) return `${time} 原文：${seg.original}\n译文：${seg.zh || seg.original}`;
          return `${time} ${seg.zh || seg.original}`;
        })
        .join('\n')
    : '';
  const copyTranscript = async () => {
    if (!transcriptCopyText) return;
    try {
      await navigator.clipboard.writeText(transcriptCopyText);
      toast('已复制口播文案', 'success');
    } catch {
      toast('复制失败，请手动选中文案复制', 'error');
    }
  };
  const failedShotCount = res ? res.shots.filter((shot) => shot.visionFailed).length : 0;
  const isResplitting = Boolean(
    activeReport && activeReport.result && isAnalyzing && activeReport.stage === 'resplit',
  );
  const isRepairing = Boolean(activeReport && activeReport.result && isAnalyzing && !isResplitting);
  const usageDetail = activeReport?.usageDetail;
  const reportSegs: StructureSegment[] = res?.structureSegments ?? [];
  /* 显示层合并：相邻同名段落合成一段、连续同标签镜头并成色带组；底层镜头与段落数据不变 */
  const displaySegs = mergeAdjacentSegments(reportSegs);
  const shotGroups = res ? groupShotsBySegmentLabel(res.shots, reportSegs) : [];
  const sellingPoints = (() => {
    if (!res) return [] as { text: string; shots: { index: number; startSec: number }[] }[];
    const byText = new Map<string, { text: string; shots: { index: number; startSec: number }[] }>();
    for (const shot of res.shots) {
      const text = (shot.provenSellingPoints || '').trim();
      if (!text) continue;
      const hit = byText.get(text);
      if (hit) {
        if (!hit.shots.some((s) => s.index === shot.index)) {
          hit.shots.push({ index: shot.index, startSec: shot.startSec });
        }
      } else {
        byText.set(text, { text, shots: [{ index: shot.index, startSec: shot.startSec }] });
      }
    }
    return Array.from(byText.values());
  })();
  const segmentSelectOptions = [...reportSegs]
    .sort((a, b) => a.index - b.index)
    .map((seg) => ({ value: String(seg.index), label: seg.label || '未命名' }));
  const shotFields = activeReport?.templateSnapshot.shotFields ?? [];
  const activeShot = (() => {
    if (!res) return null;
    const hit = res.shots.find((s) => currentTime >= s.startSec && currentTime < s.endSec);
    if (hit) return hit;
    const last = res.shots[res.shots.length - 1];
    return last && currentTime >= last.startSec ? last : res.shots[0] ?? null;
  })();
  const activeShotVisual = (() => {
    if (!activeShot) return '';
    const key =
      shotFields.find((f) => f.key === 'visual' || f.label.includes('画面'))?.key ?? 'visual';
    return activeShot.fields[key] || activeShot.fields.visual || '';
  })();
  const shotSegmentGroups = (() => {
    const map = new Map<number, { label: string; start: number; end: number; count: number }>();
    for (const shot of res?.shots ?? []) {
      let g = map.get(shot.segmentIndex);
      if (!g) {
        g = {
          label: reportSegs.find((s) => s.index === shot.segmentIndex)?.label || '未命名',
          start: shot.startSec,
          end: shot.endSec,
          count: 0,
        };
        map.set(shot.segmentIndex, g);
      }
      g.start = Math.min(g.start, shot.startSec);
      g.end = Math.max(g.end, shot.endSec);
      g.count += 1;
    }
    return map;
  })();
  const shotEdited = (index: number) =>
    Boolean(
      res?.manualEdits?.shots.some((s) => s.index === index) ||
        (originals &&
          (Object.prototype.hasOwnProperty.call(originals.shots, String(index)) ||
            Object.prototype.hasOwnProperty.call(originals.shotFunctionTags, String(index)))),
    );
  const selectedShotsConsecutive = isConsecutiveShotSelection(selectedShotIndexes);
  const selectedShotsContiguous = isContiguousShotIndexes(selectedShotIndexes);
  const selectedShotSeconds = res
    ? round2(
        normalizeShotSelection(selectedShotIndexes).reduce((sum, index) => {
          const shot = res.shots.find((each) => each.index === index);
          return sum + (shot ? shotSeconds(shot) : 0);
        }, 0),
      )
    : 0;
  const remakeDisabledReason = !selectedShotsContiguous
    ? '只能复刻连续的镜头'
    : selectedShotSeconds > MAX_SHOT_SECONDS + 0.001
      ? `所选镜头合计 ${selectedShotSeconds} 秒，超过 ${MAX_SHOT_SECONDS} 秒上限`
      : '';
  const singleShotRemakeTitle = (shot: ReportShot): string => {
    const seconds = shotSeconds(shot);
    return seconds > MAX_SHOT_SECONDS + 0.001
      ? `这个镜头 ${seconds} 秒，超过 ${MAX_SHOT_SECONDS} 秒上限`
      : '复刻这个镜头';
  };
  const downloadShotClip = (indexes: number[]) => {
    if (!activeReport || !itemId || indexes.length === 0 || shotClipBusy) return;
    const wanted = normalizeShotSelection(indexes);
    if (wanted.length > 1 && !isConsecutiveShotSelection(wanted)) {
      toast('只能合并连续的镜头', 'error');
      return;
    }
    const busyKey = wanted.length > 1 ? 'merge' : String(wanted[0]);
    setShotClipBusy(busyKey);
    void teardownApi.creative
      .shotClip(itemId, activeReport.id, wanted)
      .then((blob) => {
        saveBlob(blob, shotClipFileName(item.title, wanted));
        if (wanted.length > 1) setSelectedShotIndexes([]);
      })
      .catch((err) =>
        toast(err instanceof Error && err.message ? err.message : '镜头下载失败，请稍后重试', 'error'),
      )
      .finally(() => setShotClipBusy(''));
  };
  const toggleShotSelected = (index: number, checked: boolean) => {
    setSelectedShotIndexes((prev) =>
      checked ? normalizeShotSelection([...prev, index]) : prev.filter((each) => each !== index),
    );
  };
  const openScriptForIndexes = (indexes: number[]) => {
    setScriptShotIndices(indexes);
    setScriptShotIds(
      indexes
        .map((idx) => res?.shots.find((shot) => shot.index === idx)?.shotId ?? '')
        .filter(Boolean),
    );
  };
  const segmentExcerptFor = (seg: StructureSegment): string => {
    const shots = (res?.shots ?? []).filter((shot) => shot.segmentIndex === seg.index);
    const joined = shots
      .map((shot) => (shot.transcriptZh || shot.transcriptOriginal || '').trim())
      .filter(Boolean)
      .join(' ');
    return (joined || seg.label || '未命名段落').slice(0, 180);
  };
  const benchmarkForSegment = (
    seg: StructureSegment,
    report: TeardownReportView,
  ): ContentScriptBenchmarkIn => ({
    reportId: report.id,
    itemId: itemId ?? '',
    segmentIndex: seg.index,
    shotId: '',
    label: (seg.label ?? '').slice(0, 80),
    itemTitle: (item?.title ?? '').slice(0, 160),
    startSec: seg.startSec,
    endSec: seg.endSec,
    excerpt: segmentExcerptFor(seg),
  });
  const createSkeletonFromReport = async () => {
    if (!res || !activeReport) return;
    const segs = [...reportSegs].sort((a, b) => a.index - b.index);
    if (segs.length === 0) {
      toast('这份报告没有结构段落，无法生成骨架', 'error');
      return;
    }
    const grouped = new Map<'A' | 'B' | 'C' | 'D', ContentScriptBenchmarkIn[]>();
    let openingSeen = false;
    for (const seg of segs) {
      const stage = (seg.stage ?? '').toLowerCase();
      let key: 'A' | 'B' | 'C' | 'D';
      if (stage === 'opening') {
        key = openingSeen ? 'B' : 'A';
        openingSeen = true;
      } else if (stage === 'ending') {
        key = 'D';
      } else {
        key = 'C';
      }
      const list = grouped.get(key) ?? [];
      if (list.length < MAX_BENCHMARKS_PER_SEGMENT) {
        list.push(benchmarkForSegment(seg, activeReport));
        grouped.set(key, list);
      }
    }
    const order: ('A' | 'B' | 'C' | 'D')[] = ['A', 'B', 'C', 'D'];
    const segments: ContentScriptSegmentIn[] = order
      .filter((key) => grouped.has(key))
      .map((key) => ({
        key,
        benchmark: grouped.get(key) ?? [],
        content: '',
        visual: '',
        subtitle: '',
        assign: { mode: '' },
      }));
    try {
      const created = await createScript.mutateAsync({
        title: `${item?.title ?? '未命名'} · 骨架`.slice(0, 160),
        segments,
      });
      toast('已按结构段落生成骨架草稿', 'success');
      navigate(`/teardown/scripts/${encodeURIComponent(created.id)}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : '生成骨架失败', 'error');
    }
  };
  const quoteSelectedShots = async () => {
    if (!res || !activeReport || selectedShotIndexes.length === 0) return;
    const chosen = (res.shots ?? []).filter((shot) => selectedShotIndexes.includes(shot.index));
    if (chosen.length === 0) return;
    if (chosen.length > MAX_BENCHMARKS_PER_SEGMENT) {
      toast(`每段最多引用 ${MAX_BENCHMARKS_PER_SEGMENT} 条对标`, 'error');
      return;
    }
    const benchmarks: ContentScriptBenchmarkIn[] = chosen.map((shot) => ({
      reportId: activeReport.id,
      itemId: itemId ?? '',
      segmentIndex: shot.segmentIndex ?? 0,
      shotId: shot.shotId ?? '',
      label: `镜 ${shot.index}`,
      itemTitle: (item?.title ?? '').slice(0, 160),
      startSec: shot.startSec,
      endSec: shot.endSec,
      excerpt: (shot.transcriptZh || shot.transcriptOriginal || '').trim().slice(0, 180),
    }));
    const segments: ContentScriptSegmentIn[] = [
      {
        key: 'A',
        benchmark: benchmarks,
        content: '',
        visual: '',
        subtitle: '',
        assign: { mode: '' },
      },
    ];
    try {
      const created = await createScript.mutateAsync({
        title: `${item?.title ?? '未命名'} · 引用`.slice(0, 160),
        segments,
      });
      toast('已新建脚本并引用', 'success');
      setSelectedShotIndexes([]);
      navigate(`/teardown/scripts/${encodeURIComponent(created.id)}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : '引用失败', 'error');
    }
  };
  const editingShot =
    editingShotIndex !== null && res
      ? res.shots.find((shot) => shot.index === editingShotIndex) ?? null
      : null;

  /*
   * 报告级动作：按整份报告的结构段落生成骨架草稿（台词留空）。
   * 桌面端放顶部操作行（与「生成混剪框架 / 修订报告」同级）；
   * 窄屏没有顶部操作行，退回逐镜头标题栏，避免手机端丢入口。
   */
  const skeletonButton = (
    <Button
      size="sm"
      icon={<NotebookPen size={13} />}
      loading={createScript.isPending}
      disabled={!canWriteScript || reportSegs.length === 0}
      title={
        !canWriteScript
          ? '需要创意脚本编辑权限'
          : reportSegs.length === 0
            ? '这份报告没有结构段落'
            : '按结构段落顺序生成一条草稿骨架（台词留空）'
      }
      onClick={() => void createSkeletonFromReport()}
    >
      按报告生成骨架
    </Button>
  );

  return (
    <TeardownShell>
      <input
        ref={backfillInputRef}
        type="file"
        accept="video/*"
        aria-label="选择补片视频文件"
        className="sr-only"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) doBackfill(file);
          e.target.value = '';
        }}
      />
      {/* 顶部标题与信息行 */}
      <div className="rounded-card border border-line bg-panel p-4">
        <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
          {isDesktop && (
            <Button
              size="sm"
              variant="ghost"
              icon={<ArrowLeft size={14} />}
              onClick={() => {
                const state = location.state as DetailLocationState | null;
                if (state?.fromLibrary) {
                  const next: LibraryLocationState = { librarySnapshot: state.fromLibrary };
                  navigate('/teardown/library', { state: next });
                } else {
                  navigate('/teardown/library');
                }
              }}
            >
              创意库
            </Button>
          )}
          <h1 className="min-w-0 flex-1 font-serif text-title font-medium leading-snug text-ink">{item.title}</h1>

          {isDesktop && (
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              <Button
                size="sm"
                icon={<GitCompareArrows size={13} />}
                disabled={!completed || !activeReport || !canAnalyze}
                title={!canAnalyze ? '需要拆解权限' : !completed ? '需先完成拆解' : undefined}
                onClick={() => {
                  if (activeReport) navigate('/teardown/compare?left=' + encodeURIComponent(activeReport.id));
                }}
              >
                拆片对比
              </Button>
              {completed && activeReport && (
                <Button
                  size="sm"
                  icon={<Layers size={13} />}
                  onClick={() => setMixcutOpen(true)}
                  title={!canWriteFramework ? '需要混剪框架写权限' : undefined}
                >
                  生成混剪框架
                </Button>
              )}
              {completed && activeReport && skeletonButton}
              {canManage && (
                <Button
                  size="sm"
                  icon={<Pencil size={13} />}
                  disabled={!completed}
                  title={!completed ? '需先完成拆解' : undefined}
                  onClick={() => setReviseOpen(true)}
                >
                  修订报告
                </Button>
              )}
              <Button size="sm" icon={<Smartphone size={13} />} onClick={() => setQrOpen(true)}>
                手机看片
              </Button>
              <Button size="sm" variant="ghost" icon={<Activity size={13} />} onClick={() => navigate('/teardown/jobs')}>
                任务进度
              </Button>
              <div className="relative">
                <Button size="sm" icon={<Download size={13} />} disabled={!completed} onClick={() => setExportOpen((v) => !v)} aria-haspopup="menu" aria-expanded={exportOpen}>
                  导出表格
                </Button>
                {exportOpen && activeReport && (
                  <>
                    <div className="fixed inset-0 z-overlay" onClick={() => setExportOpen(false)} aria-hidden />
                    <div role="menu" className="absolute right-0 top-full z-popover mt-1 w-48 rounded-lg border border-line bg-panel p-1 shadow-pop">
                      <button
                        type="button"
                        role="menuitem"
                        disabled={exportXlsxBusy}
                        className="block w-full rounded-md px-2.5 py-1.5 text-left text-xs text-ink-soft hover:bg-panel-soft disabled:opacity-50"
                        onClick={() => {
                          if (!activeReport) return;
                          setExportXlsxBusy(true);
                          void teardownApi.exports
                            .reportXlsx(activeReport.id)
                            .then((blob) => {
                              const url = URL.createObjectURL(blob);
                              const link = document.createElement('a');
                              link.href = url;
                              link.download = (item.title || '拆解报告') + '-四表.xlsx';
                              document.body.appendChild(link);
                              link.click();
                              link.remove();
                              URL.revokeObjectURL(url);
                              setExportOpen(false);
                            })
                            .catch((err) => {
                              toast(err instanceof Error && err.message ? err.message : '导出失败，请稍后重试', 'error');
                            })
                            .finally(() => setExportXlsxBusy(false));
                        }}
                      >
                        四表 Excel (.xlsx)
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="block w-full rounded-md px-2.5 py-1.5 text-left text-xs text-ink-soft hover:bg-panel-soft"
                        onClick={() => {
                          exportReportXls(activeReport, item);
                          setExportOpen(false);
                        }}
                      >
                        Excel (.xls)
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="block w-full rounded-md px-2.5 py-1.5 text-left text-xs text-ink-soft hover:bg-panel-soft"
                        onClick={() => {
                          exportReportCsv(activeReport, item);
                          setExportOpen(false);
                        }}
                      >
                        CSV (.csv)
                      </button>
                    </div>
                  </>
                )}
              </div>
              {reports.length > 1 && (
                <Select
                  aria-label="历史报告"
                  value={activeReportId ?? ''}
                  options={reports.map((r) => ({
                    value: r.id,
                    label: r.templateName + ' · ' + formatDateTime(r.createdAt),
                  }))}
                  onChange={(e) => {
                    setSelectedReportId(e.target.value);
                    setEditingShotTags(null);
                    setPlaying(false);
                  }}
                />
              )}
              <Button
                size="sm"
                variant="ghost"
                icon={<Link2 size={13} />}
                onClick={() => void copyPageLink()}
              >
                复制链接
              </Button>
              {completed && (
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Sparkles size={13} />}
                  onClick={() =>
                    navigate('/teardown/ai-insight?items=' + encodeURIComponent(item.id))
                  }
                >
                  交给 AI 洞察
                </Button>
              )}
              {canManage && awaitsSource && (
                <Button
                  size="sm"
                  variant="primary"
                  icon={<Upload size={13} />}
                  loading={backfill.isPending}
                  onClick={() => backfillInputRef.current?.click()}
                >
                  上传视频补片
                </Button>
              )}
              {canAnalyze && !awaitsSource && (
                <>
                  {item.status === 'pending' ? (
                    <Button size="sm" variant="primary" icon={<Play size={13} />} onClick={openAnalyze}>
                      一键拆解
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      icon={<RotateCcw size={13} />}
                      disabled={isAnalyzing || item.status === 'importing'}
                      onClick={openAnalyze}
                    >
                      {isAnalyzing ? '拆解中…' : '重新拆解'}
                    </Button>
                  )}
                  {completed && failedShotCount > 0 && (
                    <Button
                      size="sm"
                      icon={<Play size={13} />}
                      disabled={isAnalyzing || retryFailedShots.isPending}
                      onClick={retryFailedShotsNow}
                    >
                      {retryFailedShots.isPending ? '提交中…' : '补跑失败镜头（' + failedShotCount + '）'}
                    </Button>
                  )}
                </>
              )}
            </div>
          )}
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-x-2.5 gap-y-1.5 text-meta text-ink-mute">
          <span>{item.sourceLabel}</span>
          {item.authorName && <span>· 作者 {item.authorName}</span>}
          {item.platform && <span>· 平台 {item.platform}</span>}
          {item.keyword && <span>· 关键词 {item.keyword}</span>}
          {item.sourceMeta.metrics && <span>· {item.sourceMeta.metrics}</span>}
          {item.sourceMeta.ranking && <span>· {item.sourceMeta.ranking}</span>}
          {item.sourceMeta.capturedAt && (
            <span>· 采集 {formatDateTime(item.sourceMeta.capturedAt)}</span>
          )}
          <span>· 导入 {formatDateTime(item.createdAt)}</span>
          <span>· 仅作拆解参考</span>
          {item.sourceUrl && (
            <a
              href={item.sourceUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-primary/40 px-3 text-xs font-semibold text-primary transition-colors duration-200 ease-smooth hover:border-primary hover:bg-primary-soft hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 focus-visible:ring-offset-1 focus-visible:ring-offset-panel"
            >
              <ExternalLink size={13} />
              查看采集来源
            </a>
          )}
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-meta text-ink-soft">
          <span className="inline-flex items-center gap-1.5">
            产品 <Chip>{product?.name ?? '未标产品'}</Chip>
          </span>
          {isDesktop && canManage && (
            <Button size="sm" icon={<Pencil size={13} />} onClick={openClassify}>
              编辑分类
            </Button>
          )}
          <span>
            归属 <span className="font-medium text-ink">{item.competitorName}</span>
          </span>
          <span>
            归属用户 <span className="font-medium text-ink">{item.ownerName || '未知用户'}</span>
          </span>
          <span className="font-mono tabular-nums">时长 {formatClock(item.durationSec)}</span>
          <span>
            镜头 <span className="font-mono tabular-nums">{activeReport?.result?.shots.length ?? item.shotCount}</span>
          </span>
          <span>
            字数 <span className="font-mono tabular-nums">{item.wordCount}</span>
          </span>
          <span>
            节奏 {item.rhythmLabel}
            <span className="text-ink-mute">（平均 {item.rhythmAvgSec} 秒一个镜头）</span>
          </span>
          {usageDetail && (
            <span className="inline-flex flex-wrap items-center gap-x-2 tabular-nums">
              用量 {formatTokens(usageDetail.totalTokens ?? 0)} tokens
              {(usageDetail.stages ?? []).map((stage) => (
                <span key={stage.stage} className="text-ink-mute">
                  {USAGE_STAGE_LABELS[stage.stage] ?? stage.stage} {formatTokens(stage.totalTokens ?? 0)}
                </span>
              ))}
              {usageDetail.cost != null && (
                <span className="text-ink-mute">费用 {formatCost(usageDetail.cost)}</span>
              )}
              {(usageDetail.unpricedCalls ?? 0) > 0 && (
                <span className="text-ink-mute">（{usageDetail.unpricedCalls} 次调用未配置单价）</span>
              )}
            </span>
          )}
        </div>
        {/* 窄屏没有顶部操作行：报告级动作仍留在报告信息卡里，不落进逐镜头标题栏 */}
        {!isDesktop && completed && activeReport && (
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">{skeletonButton}</div>
        )}
      </div>

      <div className="mt-4 flex flex-col gap-4 lg:flex-row lg:items-start">
        {/* 左栏：播放器 + 口播对照。桌面端限高在视口内并独立滚动，不用先滚完右侧报告 */}
        <div className="scroll-thin flex w-full shrink-0 flex-col gap-4 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:w-[300px] lg:overflow-y-auto lg:overscroll-contain lg:pr-1">
          <Panel className="p-3">
            {awaitsSource && (
              <p
                className={cn(
                  'mb-2 text-meta leading-relaxed',
                  linkDownloadFailed ? 'text-danger-deep' : 'text-ink-mute',
                )}
              >
                {linkDownloadNote}
              </p>
            )}
            {(item.playbackStatus === 'pending' || item.playbackStatus === 'processing') && (
              <p className="mb-2 text-meta leading-relaxed text-ink-mute">
                视频转码中，完成后可在线播放；不影响拆解。
              </p>
            )}
            {item.playbackStatus === 'failed' && (
              <p className="mb-2 text-meta leading-relaxed text-warn-deep">
                视频转码失败，暂无法在线预览；不影响拆解。
              </p>
            )}
            <div className={cn(
              'relative aspect-[9/16] max-h-[430px] w-full overflow-hidden rounded-xl border border-line',
              hasVideo ? 'bg-black' : 'bg-panel-soft',
            )}>
              {hasVideo ? (
                <video
                  ref={videoRef}
                  src={item.videoUrl}
                  controls
                  playsInline
                  preload="metadata"
                  className="h-full w-full object-contain"
                  onLoadedMetadata={applyPendingSeek}
                  onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
                  onPlay={() => setPlaying(true)}
                  onPause={() => setPlaying(false)}
                  onEnded={() => setPlaying(false)}
                >
                  <track kind="captions" />
                </video>
              ) : (
                <>
                  <CoverImage seed={item.coverSeed} className="absolute inset-0 h-full w-full" />
                  <div className="absolute inset-0 bg-cover-shade" />
                  <button
                    type="button"
                    aria-label={playing ? '暂停' : '播放'}
                    onClick={togglePlay}
                    className="absolute inset-0 flex items-center justify-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                  >
                    {!playing && (
                      <span className="flex h-14 w-14 items-center justify-center rounded-full bg-cta text-cta-ink shadow-float">
                        <Play size={22} />
                      </span>
                    )}
                  </button>
                </>
              )}
              <span className="pointer-events-none absolute left-2 top-2 rounded-xs border border-line bg-panel/90 px-1.5 py-0.5 font-mono text-meta tabular-nums text-ink">
                {formatClock(currentTime)} / {formatClock(duration)}
              </span>
            </div>
            <div className="mt-2.5 flex items-center gap-2">
              <Button size="sm" variant="ghost" icon={playing ? <Pause size={13} /> : <Play size={13} />} onClick={togglePlay}>
                {playing ? '暂停' : '播放'}
              </Button>
              <input
                type="range"
                aria-label="播放进度"
                min={0}
                max={Math.max(duration, 1)}
                step={0.1}
                value={Math.min(currentTime, duration)}
                onChange={(e) => seek(Number(e.target.value))}
                className="min-w-0 flex-1 accent-cta"
              />
            </div>
            <p className="mt-1.5 text-meta text-ink-mute">
              识别语言：{res ? langLabel(res.transcriptLanguage) : item.language === 'zh' ? '中文（自动识别）' : langLabel(item.language)}
              {res && res.transcriptSegments.length > 0 ? ' · 部分词级时间' : ''}
            </p>
            {res && (
              <p
                className={
                  res.asr?.status === 'failed'
                    ? 'mt-1 text-meta text-danger-deep'
                    : 'mt-1 text-meta text-ink-soft'
                }
              >
                语音识别：{asrUsageLabel(res.asr)}
              </p>
            )}
          </Panel>

          {activeShot && (
            <Panel className="p-3">
              <PanelHeader
                title="当前镜头"
                meta={formatRange(activeShot.startSec, activeShot.endSec)}
              />
              <div className="flex gap-3">
                {activeShot.keyframeUrl ? (
                  <img
                    src={activeShot.keyframeUrl}
                    alt={'镜头 ' + activeShot.index + ' 关键帧'}
                    className="h-24 w-16 shrink-0 rounded-md border border-line-soft object-cover"
                  />
                ) : (
                  <CoverImage seed={activeShot.keyframeSeed} className="h-24 w-16 shrink-0 rounded-md" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1">
                    <Chip>镜 {activeShot.index}</Chip>
                    {activeShot.functionTags.map((t) => (
                      <Chip key={t.tagId}>{t.name}</Chip>
                    ))}
                    {activeShot.visionFailed && <Chip tone="danger">画面未解读</Chip>}
                  </div>
                  <p className="mt-1 text-meta leading-relaxed text-ink-soft">
                    <span className="text-ink-mute">卖点 </span>
                    {activeShot.provenSellingPoints || '—'}
                  </p>
                  <div className="mt-1 line-clamp-2 text-meta leading-relaxed text-ink-mute">
                    <span className="text-ink-mute">口播 </span>
                    <ShotTranscriptLines shot={activeShot} compact />
                  </div>
                  {activeShotVisual && (
                    <p className="mt-1 line-clamp-2 text-meta leading-relaxed text-ink-mute">
                      <span className="text-ink-mute">画面 </span>
                      {activeShotVisual}
                    </p>
                  )}
                  {activeShot.evidenceRefs && activeShot.evidenceRefs.length > 0 && (
                    <div className="mt-1.5 flex flex-col gap-0.5">
                      {activeShot.evidenceRefs.slice(0, 4).map((ref, idx) => (
                        <p key={idx} className="text-meta leading-relaxed text-ink-mute">
                          <span className="text-ink-mute">依据 </span>
                          {ref.claim ? <span className="text-ink-soft">{ref.claim}：</span> : null}
                          「{ref.quote}」
                          <span className="ml-1 font-mono text-micro">
                            {ref.source === 'ocr'
                              ? '画面文字'
                              : ref.source === 'transcript'
                                ? '口播'
                                : '画面'}
                          </span>
                          {ref.verified && (
                            <span className="ml-1 text-micro text-ok-deep">已核对</span>
                          )}
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <Button
                className="mt-2.5"
                size="sm"
                icon={<Play size={12} />}
                onClick={() => seek(activeShot.startSec)}
              >
                从此镜播放
              </Button>
            </Panel>
          )}

          <Panel className="p-3.5">
            <PanelHeader
              title="口播原文 / 中文对照"
              actions={
                res && res.transcriptSegments.length > 0 ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    icon={<Copy size={13} />}
                    onClick={() => void copyTranscript()}
                  >
                    复制文案
                  </Button>
                ) : undefined
              }
            />
            {res ? (
              <>
                {res.transcriptSegments.length === 0 ? (
                  <p className="mb-2 text-meta text-ink-mute">未识别到口播内容</p>
                ) : res.transcriptLanguage === 'zh' || !res.translated ? (
                  <p className="mb-2 text-meta text-ink-mute">中文原文，无需翻译</p>
                ) : (
                  <p className="mb-2 text-meta text-ink-mute">已自动翻译为中文，原文保留对照</p>
                )}
                <div className="scroll-thin flex max-h-[360px] flex-col gap-1 overflow-y-auto pr-0.5 lg:max-h-none lg:overflow-visible">
                  {res.transcriptSegments.map((seg, idx) => {
                    const on = currentTime >= seg.startSec && currentTime < seg.endSec;
                    const both = seg.original !== seg.zh;
                    return (
                      <div
                        key={idx}
                        role="button"
                        tabIndex={0}
                        title="点击从这句播放；可拖动选中复制文案"
                        onClick={() => {
                          // 划词复制时不触发跳转
                          if (window.getSelection()?.toString()) return;
                          seek(seg.startSec);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            seek(seg.startSec);
                          }
                        }}
                        className={cn(
                          'cursor-pointer select-text rounded-lg px-2 py-1.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
                          on ? 'bg-primary-soft/60' : 'hover:bg-panel-soft',
                        )}
                      >
                        <span className="block font-mono text-meta tabular-nums text-ink-mute">{formatClock(seg.startSec)}</span>
                        {both && (
                          <span className="mt-0.5 block text-meta leading-relaxed text-ink-mute">
                            <span className="mr-1 font-mono text-micro">原文</span>
                            {seg.original}
                          </span>
                        )}
                        <span className={cn('mt-0.5 block leading-relaxed', both ? 'text-meta text-ink' : 'text-xs text-ink-soft')}>
                          {both && <span className="mr-1 font-mono text-micro text-ink-mute">译文</span>}
                          {seg.zh || seg.original}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              <p className="py-4 text-center text-meta text-ink-mute">拆解完成后显示口播原文与中文对照</p>
            )}
          </Panel>
        </div>

        {/* 右栏：状态与报告 */}
        <div className="flex min-w-0 flex-1 flex-col gap-4">
          <ReportMetricsPanel itemId={item.id} itemPeriod={item.period} canManage={canManage} />
          {reportQ.isLoading && activeReportId ? (
            <Panel className="flex flex-col gap-3 p-4">
              <Skeleton className="h-6 w-40" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-32 w-full" />
            </Panel>
          ) : isAnalyzing ? (
            <Panel>
              <PanelHeader
                title={
                  isResplitting ? '重新拆解镜头中' : isRepairing ? '补跑失败镜头中' : '拆解中'
                }
                meta={totalPct + '%'}
              />
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel-soft">
                <div className="h-full rounded-full bg-cta transition-all duration-500" style={{ width: Math.max(4, totalPct) + '%' }} />
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
                {!isRepairing && !isResplitting && STEP_LABELS.map((label, i) => {
                  const done = i < stepIdx;
                  const on = i === stepIdx;
                  return (
                    <span key={label} className={cn('inline-flex items-center gap-1.5 text-meta', done ? 'text-ok-deep' : on ? 'font-medium text-brand-deep' : 'text-ink-mute')}>
                      <span className={cn('h-1.5 w-1.5 rounded-full', done ? 'bg-ok' : on ? 'animate-pulse bg-brand' : 'bg-line-strong')} />
                      {label}
                    </span>
                  );
                })}
              </div>
              <p className="mt-3 text-meta text-ink-mute">
                {isResplitting
                  ? '正在重新拆解镜头 ' + (activeReport?.shotsDone ?? 0) + ' / ' + (activeReport?.shotsTotal ?? 0) + ' · 完成后自动更新报告'
                  : isRepairing
                    ? '正在补跑失败镜头 ' + (activeReport?.shotsDone ?? 0) + ' / ' + (activeReport?.shotsTotal ?? 0) + ' · 完成后自动更新报告'
                    : activeReport
                      ? '逐镜头 ' + activeReport.shotsDone + ' / ' + activeReport.shotsTotal + ' · 完成后自动显示报告'
                      : '正在准备拆解…'}
              </p>
            </Panel>
          ) : isFailed ? (
            <Panel>
              <PanelHeader title="拆解失败" />
              <Notice tone="error" title="拆解没有完成">
                {activeReport?.errorMessage || '拆解过程中出现错误，请重新拆解。'}
              </Notice>
              {isDesktop && canAnalyze && (
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="primary"
                    icon={<Play size={13} />}
                    disabled={resumeReport.isPending}
                    onClick={resumeAnalyze}
                  >
                    {resumeReport.isPending ? '继续中…' : '继续拆解'}
                  </Button>
                  <Button size="sm" icon={<RotateCcw size={13} />} onClick={openAnalyze}>
                    重新拆解
                  </Button>
                </div>
              )}
            </Panel>
          ) : !res ? (
            <Panel>
              <div className="flex flex-col items-center justify-center px-4 py-14 text-center">
                <p className="font-serif text-title text-ink">
                  {linkDownloading ? '下载中' : linkDownloadFailed ? '下载失败' : awaitsSource ? '待补片' : '待拆解'}
                </p>
                {awaitsSource ? (
                  <>
                    <p className={cn('mt-1.5 text-meta', linkDownloadFailed ? 'text-danger-deep' : 'text-ink-mute')}>
                      {item.origin === 'link'
                        ? linkDownloading
                          ? '正在后台下载抖音视频，完成后自动拆解'
                          : linkDownloadFailed
                            ? `自动下载失败：${item.importError || '请稍后重试'}。可重新粘贴链接重试，或上传视频补片`
                            : '链接条目需先上传视频补片，再开始拆解'
                        : '采集条目需先上传视频补片，再开始拆解'}
                    </p>
                    {!isDesktop && canManage && (
                      <Button
                        className="mt-4"
                        variant="primary"
                        icon={<Upload size={14} />}
                        loading={backfill.isPending}
                        onClick={() => backfillInputRef.current?.click()}
                      >
                        上传视频补片
                      </Button>
                    )}
                  </>
                ) : isDesktop && canAnalyze ? (
                  <>
                    <p className="mt-1.5 text-meta text-ink-mute">选择模板后一键开始拆解</p>
                    <Button className="mt-4" variant="primary" icon={<Play size={14} />} onClick={openAnalyze}>
                      一键拆解
                    </Button>
                  </>
                ) : (
                  <p className="mt-1.5 text-meta text-ink-mute">{isDesktop ? '当前账号无拆解权限' : '请在桌面端开始拆解'}</p>
                )}
              </div>
            </Panel>
          ) : (
            <>
              {/* 整条怎么搭的 */}
              <Panel>
                <PanelHeader
                  title="整条怎么搭的"
                  meta={res.shots.length + ' 个镜头'}
                  actions={
                    res.manualEdits ? (
                      <span
                        title={
                          '人工修订：' +
                          res.manualEdits.by +
                          ' · ' +
                          formatDateTime(res.manualEdits.at)
                        }
                      >
                        <Chip tone="warn">人工修订</Chip>
                      </span>
                    ) : undefined
                  }
                />
                <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                  {displaySegs.map((seg, i) => (
                    <span key={seg.key} className="inline-flex items-center gap-1.5">
                      {i > 0 && <span className="text-meta text-ink-mute" aria-hidden>→</span>}
                      <button
                        type="button"
                        onClick={() => seek(seg.startSec)}
                        className="text-xs font-medium text-ink hover:text-primary-deep hover:underline"
                      >
                        {seg.label}
                        <span className="ml-1 font-mono text-meta font-normal tabular-nums text-ink-mute">
                          ({formatRange(seg.startSec, seg.endSec)})
                        </span>
                      </button>
                    </span>
                  ))}
                </div>

                <div className="mt-3 overflow-x-auto">
                  <div className="flex h-9 min-w-[420px] items-stretch gap-1 rounded-lg border border-line bg-panel-soft/60 p-1">
                    {shotGroups.map((group) => (
                      <div
                        key={group.key}
                        style={{ flexGrow: group.span, flexBasis: 0 }}
                        aria-label={'段落色带 ' + group.label + '（' + group.blocks.length + ' 个镜头）'}
                        className={cn(
                          'relative flex min-w-0 items-stretch overflow-hidden rounded-sm border',
                          stageBlockClass(group.stage),
                        )}
                      >
                        {group.blocks.map((block, i) => {
                          const on =
                            currentTime >= block.shot.startSec &&
                            currentTime < block.shot.endSec;
                          return (
                            <button
                              key={block.shot.index}
                              type="button"
                              onClick={() => seek(block.shot.startSec)}
                              style={{ flexGrow: block.span, flexBasis: 0 }}
                              title={
                                '镜 ' +
                                block.shot.index +
                                ' · ' +
                                formatRange(block.shot.startSec, block.shot.endSec) +
                                ' · ' +
                                block.label +
                                (group.tag ? ' · ' + group.tag : '') +
                                (block.stage ? ' · ' + STAGE_LABEL[block.stage] : '')
                              }
                              aria-label={'跳到镜头 ' + block.shot.index + ' ' + block.label}
                              className={cn(
                                'relative flex min-w-6 items-center justify-center px-0 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
                                i > 0 && 'border-l border-line',
                                on && 'bg-panel/50 ring-2 ring-inset ring-primary/70',
                              )}
                            >
                              <span className="pointer-events-none inline-flex items-center gap-0.5 font-mono text-meta tabular-nums text-ink-soft">
                                {block.shot.index}
                                {shotEdited(block.shot.index) && (
                                  <span
                                    aria-label={'镜头 ' + block.shot.index + ' 已人工改过'}
                                    className="rounded-xs bg-warn-soft px-0.5 text-micro leading-3 text-warn-deep"
                                  >
                                    改
                                  </span>
                                )}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    ))}
                  </div>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-mute">
                  {(['opening', 'middle', 'ending'] as const).map((st) => (
                    <span key={st} className="inline-flex items-center gap-1">
                      <span className={cn('h-2.5 w-3.5 rounded-xs border', stageBlockClass(st))} />
                      {STAGE_LABEL[st]}
                    </span>
                  ))}
                  <span>块宽 = 镜头时长，按段落 + 功能标签合块；悬停看段落与功能标签，点一下跳过去</span>
                </div>

                <div className="mt-4 flex flex-col gap-2.5 border-t border-line-soft pt-3.5">
                  {res.videoFields.map((field) => (
                    <div key={field.key} className="grid grid-cols-1 gap-1 sm:grid-cols-[92px_1fr] sm:gap-3">
                      <p className="text-meta leading-6 text-ink-mute sm:text-xs">{field.label}</p>
                      <div className="min-w-0">
                        {field.value === null ? (
                          <span className="text-meta text-ink-mute">未识别</span>
                        ) : Array.isArray(field.value) ? (
                          <div className="flex flex-wrap gap-1.5">
                            {field.value.map((v, i) => (
                              <span
                                key={i}
                                className="inline-flex items-center gap-1 rounded-lg border border-line bg-panel-soft px-2 py-0.5 text-meta text-ink-soft"
                              >
                                <span className="font-mono text-gold-deep">{i + 1}</span>
                                {v}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink-soft">{field.value}</p>
                        )}
                        {badgeLabel(field.badge) && (
                          <span className="ml-2 inline-flex items-center rounded-xs border border-gold-line bg-warn-soft px-1.5 py-px align-middle text-meta text-warn-deep">
                            {badgeLabel(field.badge)}
                          </span>
                        )}
                        {Array.isArray(field.evidenceShots) && field.evidenceShots.length > 0 && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-1 text-meta text-ink-mute">
                            <span>依据镜头</span>
                            {field.evidenceShots.map((idx) => {
                              const target = res.shots.find((s) => s.index === idx);
                              return (
                                <button
                                  key={idx}
                                  type="button"
                                  disabled={!target}
                                  aria-label={'字段 ' + field.label + ' 依据镜头 ' + idx + ' 跳转'}
                                  onClick={() => {
                                    if (target) seek(target.startSec);
                                  }}
                                  className="rounded-xs border border-line px-1.5 py-px font-mono text-micro tabular-nums text-ink-soft transition-colors hover:border-primary-line hover:text-primary-deep disabled:opacity-40"
                                >
                                  镜 {idx}
                                </button>
                              );
                            })}
                          </div>
                        )}
                        {canManage && originals?.videoFields[field.key] && (
                          <OriginalHint
                            text={originalValueText(originals.videoFields[field.key].value)}
                            busy={restoringKey === 'video:' + field.key}
                            onRestore={() =>
                              void doRestore('video:' + field.key, { videoFields: [field.key] })
                            }
                          />
                        )}
                      </div>
                    </div>
                  ))}
                </div>
                {sellingPoints.length > 0 && (
                  <div className="mt-4 border-t border-line-soft pt-3">
                    <button
                      type="button"
                      aria-expanded={sellingOpen}
                      onClick={() => setSellingOpen((v) => !v)}
                      className="inline-flex items-center gap-1.5 text-xs font-medium text-ink hover:text-primary-deep"
                    >
                      <ChevronRight
                        size={13}
                        className={sellingOpen ? 'rotate-90 transition-transform' : 'transition-transform'}
                      />
                      全片卖点
                      <span className="font-mono text-meta font-normal tabular-nums text-ink-mute">
                        · {sellingPoints.length} 条
                      </span>
                    </button>
                    {sellingOpen && (
                      <ul aria-label="全片卖点列表" className="mt-2 flex flex-col gap-1.5">
                        {sellingPoints.map((sp) => (
                          <li
                            key={sp.text}
                            className="flex flex-wrap items-start gap-x-2 gap-y-1 rounded-lg border border-line-soft bg-panel-soft/40 px-2.5 py-1.5"
                          >
                            <span className="min-w-0 flex-1 text-xs leading-relaxed text-ink-soft">
                              {sp.text}
                            </span>
                            <span className="flex shrink-0 flex-wrap items-center gap-1">
                              {sp.shots.map((s) => (
                                <button
                                  key={s.index}
                                  type="button"
                                  onClick={() => seek(s.startSec)}
                                  aria-label={'全片卖点跳到镜头 ' + s.index}
                                  className="rounded-xs px-1 font-mono text-meta tabular-nums text-primary-deep hover:underline"
                                >
                                  镜{s.index} {formatClock(s.startSec)}
                                </button>
                              ))}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
                {res.warnings.length > 0 && (
                  <Notice tone="warning" className="mt-3">
                    {res.warnings.join('；')}
                  </Notice>
                )}
              </Panel>

              {/* 标签 */}
              <Panel>
                <PanelHeader
                  title="标签"
                  meta="按这些标签在创意库里筛一批"
                  actions={
                    isDesktop && canManage ? (
                      <Button size="sm" onClick={() => setTagOpen(true)}>
                        改标签
                      </Button>
                    ) : undefined
                  }
                />
                <div className="flex flex-col gap-2">
                  <TagRow
                    label="创意形式"
                    empty="—"
                    tags={res.videoTags.filter((g) => g.groupId === 'g-form').flatMap((g) => g.tags)}
                    cls={chipForm}
                  />
                  <div className="grid grid-cols-[68px_1fr] items-start gap-2">
                    <span className="text-meta leading-6 text-ink-mute">手法</span>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                      {(['g-tech-open', 'g-tech-mid', 'g-tech-end'] as const).map((gid) => {
                        const g = res.videoTags.find((x) => x.groupId === gid);
                        const sub = gid === 'g-tech-open' ? '开头' : gid === 'g-tech-mid' ? '中段' : '结尾';
                        return (
                          <span key={gid} className="inline-flex flex-wrap items-center gap-1">
                            <span className="text-meta text-ink-mute">{sub}：</span>
                            {g && g.tags.length > 0 ? (
                              g.tags.map((t) => (
                                <span key={t.tagId} className={chipTech}>
                                  {t.name}
                                </span>
                              ))
                            ) : (
                              <span className="text-meta text-ink-mute">—</span>
                            )}
                          </span>
                        );
                      })}
                    </div>
                  </div>
                  <TagRow
                    label="自定义"
                    empty="没有（在改标签里随手加，比如：这周爆款、要仿）"
                    tags={res.videoTags.filter((g) => g.groupId === 'g-custom').flatMap((g) => g.tags)}
                    cls={chipCustom}
                  />
                </div>
              </Panel>

              {/* 逐镜头 */}
              <Panel>
                <PanelHeader
                  title="逐镜头"
                  meta={isDesktop ? '段落、功能标签拆错了直接改；点一行视频跳到那里' : '点一行跳到对应时间'}
                  actions={
                    <div className="flex flex-wrap items-center gap-1.5">
                      {selectedShotIndexes.length > 0 && (
                        <>
                          <Button
                            size="sm"
                            icon={<NotebookPen size={13} />}
                            loading={createScript.isPending}
                            disabled={
                              !canWriteScript ||
                              selectedShotIndexes.length === 0 ||
                              selectedShotIndexes.length > MAX_BENCHMARKS_PER_SEGMENT
                            }
                            title={
                              !canWriteScript
                                ? '需要创意脚本编辑权限'
                                : selectedShotIndexes.length === 0
                                  ? '先选镜头'
                                  : selectedShotIndexes.length > MAX_BENCHMARKS_PER_SEGMENT
                                    ? `每段最多引用 ${MAX_BENCHMARKS_PER_SEGMENT} 条对标`
                                    : '把所选镜头作为参考引用进新脚本'
                            }
                            onClick={() => void quoteSelectedShots()}
                          >
                            引用到脚本（{selectedShotIndexes.length}）
                          </Button>
                          <Button
                            size="sm"
                            icon={<Wand2 size={13} />}
                            disabled={Boolean(remakeDisabledReason) || !canAnalyze}
                            title={remakeDisabledReason || (!canAnalyze ? '需要拆解权限' : '按所选镜头生成同款脚本')}
                            onClick={() => openScriptForIndexes(selectedShotIndexes)}
                          >
                            生成同款脚本（{selectedShotIndexes.length}）
                          </Button>
                          {selectedShotIndexes.length > 1 && (
                            <Button
                              size="sm"
                              variant="primary"
                              icon={<Download size={13} />}
                              loading={shotClipBusy === 'merge'}
                              disabled={!selectedShotsConsecutive || Boolean(shotClipBusy)}
                              title={selectedShotsConsecutive ? '合并所选连续镜头为一个视频' : '只能合并连续的镜头'}
                              onClick={() => downloadShotClip(selectedShotIndexes)}
                            >
                              合并下载（{selectedShotIndexes.length}）
                            </Button>
                          )}
                          <Button size="sm" variant="ghost" onClick={() => setSelectedShotIndexes([])}>
                            清空
                          </Button>
                        </>
                      )}
                    </div>
                  }
                />
                {isDesktop ? (
                  <div className="overflow-x-auto overscroll-x-contain scroll-thin">
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="border-b border-line bg-panel-soft text-meta text-ink-mute">
                          <th className="sticky left-0 z-media w-11 min-w-11 bg-panel-soft px-2 py-2.5 text-center font-medium">#</th>
                          <th className="sticky left-11 z-media w-10 min-w-10 border-r border-line-soft bg-panel-soft px-1 py-2.5 text-center font-medium">
                            <span className="sr-only">选择镜头</span>
                          </th>
                          <th className="w-32 min-w-32 px-2 py-2.5 font-medium">截图</th>
                          <th className="min-w-24 px-2 py-2.5 font-medium">时间</th>
                          <th className="min-w-28 px-2 py-2.5 font-medium">段落</th>
                          <th className="min-w-40 px-2 py-2.5 font-medium">功能标签</th>
                          <th className="min-w-52 px-2 py-2.5 font-medium">证明的卖点</th>
                          <th className="min-w-60 px-2 py-2.5 font-medium">台词·原文/中文</th>
                          {shotFields.map((f) => (
                            <th key={f.key} className="min-w-60 px-2 py-2.5 font-medium">
                              {f.label}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {res.shots.map((shot, shotIdx) => {
                          const showGroupHeader =
                            shotIdx === 0 ||
                            res.shots[shotIdx - 1].segmentIndex !== shot.segmentIndex;
                          const group = shotSegmentGroups.get(shot.segmentIndex);
                          const seg = reportSegs.find((s) => s.index === shot.segmentIndex);
                          const on = currentTime >= shot.startSec && currentTime < shot.endSec;
                          const shotOrig = originals?.shots[String(shot.index)];
                          const shotFnOrig = originals?.shotFunctionTags[String(shot.index)];
                          const hasShotFnOrig = Boolean(
                            originals &&
                              Object.prototype.hasOwnProperty.call(
                                originals.shotFunctionTags,
                                String(shot.index),
                              ),
                          );
                          const shotOrigSeg = originals?.shots[String(shot.index)]?.segmentIndex;
                          const shotOrigSegLabel =
                            typeof shotOrigSeg === 'number'
                              ? reportSegs.find((s) => s.index === shotOrigSeg)?.label || '未命名'
                              : '';
                          const segOptions = segmentSelectOptions.some(
                            (o) => o.value === String(shot.segmentIndex),
                          )
                            ? segmentSelectOptions
                            : [
                                ...segmentSelectOptions,
                                { value: String(shot.segmentIndex), label: seg?.label || '未命名' },
                              ];
                          return (
                            <Fragment key={shot.index}>
                              {showGroupHeader && group && (
                                <tr className="border-b border-line-soft bg-panel-soft/70">
                                  <td
                                    colSpan={8 + shotFields.length}
                                    className="px-3 py-1.5 text-meta font-medium text-ink-soft"
                                  >
                                    {group.label} · {formatRange(group.start, group.end)} ·{' '}
                                    {group.count} 个镜头
                                  </td>
                                </tr>
                              )}
                              <tr
                                id={'shot-' + shot.index}
                                data-highlighted={highlightShot === shot.index ? 'true' : undefined}
                                onClick={(e) => {
                                  if ((e.target as HTMLElement).closest('button, a, input, select, textarea')) return;
                                  seek(shot.startSec);
                                }}
                                className={cn(
                                  'cursor-pointer border-b border-line-soft align-top transition-colors last:border-b-0',
                                  on ? 'bg-primary-soft/30' : 'hover:bg-panel-soft/40',
                                  highlightShot === shot.index &&
                                    'bg-primary-soft/60 ring-2 ring-inset ring-primary/70',
                                )}
                              >
                              <td className="sticky left-0 z-media w-11 min-w-11 bg-panel px-2 py-3 text-center font-mono text-meta tabular-nums text-ink-soft">{shot.index}</td>
                              <td className="sticky left-11 z-media w-10 min-w-10 border-r border-line-soft bg-panel px-1 py-3 text-center">
                                <input
                                  type="checkbox"
                                  aria-label={'选择镜头 ' + shot.index}
                                  className="h-3.5 w-3.5 cursor-pointer accent-cta"
                                  checked={selectedShotIndexes.includes(shot.index)}
                                  onClick={(e) => e.stopPropagation()}
                                  onChange={(e) => toggleShotSelected(shot.index, e.target.checked)}
                                />
                              </td>
                              <td className="w-32 min-w-32 px-2 py-3">
                                <div className="flex w-full flex-col items-start gap-1.5">
                                  {shot.keyframeUrl ? (
                                    <img
                                      src={shot.keyframeUrl}
                                      alt={'镜头 ' + shot.index + ' 关键帧'}
                                      className="h-20 w-14 max-w-none cursor-zoom-in rounded-md border border-line-soft object-cover"
                                      onMouseEnter={startShotPreview(shot)}
                                      onMouseMove={moveShotPreview(shot)}
                                      onMouseLeave={endShotPreview(shot)}
                                    />
                                  ) : (
                                    <CoverImage seed={shot.keyframeSeed} className="h-20 w-14 rounded-md" />
                                  )}
                                  <div className="flex items-center gap-0.5">
                                    {canManage && (
                                      <button
                                        type="button"
                                        aria-label={'编辑镜头 ' + shot.index}
                                        title="编辑这个镜头"
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          setEditingShotIndex(shot.index);
                                        }}
                                        className="inline-flex h-5 items-center gap-0.5 whitespace-nowrap rounded-xs px-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-primary"
                                      >
                                        <Pencil size={11} />
                                        编辑
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      aria-label={'下载镜头 ' + shot.index}
                                      title="下载这个镜头"
                                      disabled={Boolean(shotClipBusy)}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        downloadShotClip([shot.index]);
                                      }}
                                      className="inline-flex h-5 items-center gap-0.5 whitespace-nowrap rounded-xs px-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-primary disabled:opacity-40"
                                    >
                                      <Download size={11} />
                                      {shotClipBusy === String(shot.index) ? '裁剪中' : '下载'}
                                    </button>
                                    {canAnalyze && (
                                      <button
                                        type="button"
                                        aria-label={'复刻镜头 ' + shot.index}
                                        title={singleShotRemakeTitle(shot)}
                                        disabled={shotSeconds(shot) > MAX_SHOT_SECONDS + 0.001}
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          openScriptForIndexes([shot.index]);
                                        }}
                                        className="inline-flex h-5 items-center gap-0.5 whitespace-nowrap rounded-xs px-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-primary disabled:opacity-40"
                                      >
                                        <Wand2 size={11} />
                                        复刻
                                      </button>
                                    )}
                                  </div>
                                </div>
                              </td>
                              <td className="whitespace-nowrap px-2 py-3 font-mono text-meta tabular-nums text-ink-soft">{formatRange(shot.startSec, shot.endSec)}</td>
                              <td className="px-2 py-3">
                                <div className="flex min-w-0 flex-col items-start gap-1">
                                  {canManage ? (
                                    <>
                                      <Select
                                        block
                                        aria-label={'镜头 ' + shot.index + ' 段落'}
                                        value={String(shot.segmentIndex)}
                                        options={segOptions}
                                        disabled={segmentBusy !== null}
                                        onClick={(e) => e.stopPropagation()}
                                        onChange={(e) => changeShotSegment(shot, Number(e.target.value))}
                                        className="h-7 text-meta"
                                      />
                                      {typeof shotOrigSeg === 'number' && (
                                        <>
                                          <span className="text-micro leading-none text-warn-deep">人工改过</span>
                                          <OriginalHint
                                            text={shotOrigSegLabel}
                                            busy={restoringKey === 'shotseg:' + shot.index}
                                            onRestore={() =>
                                              void doRestore('shotseg:' + shot.index, {
                                                shots: [{ shotIndex: shot.index, segmentIndex: true }],
                                              })
                                            }
                                          />
                                        </>
                                      )}
                                    </>
                                  ) : (
                                    <span className={cn('inline-flex items-center rounded-xs border px-1.5 py-px text-meta', stageBlockClass(seg?.stage ?? null))}>
                                      {seg?.label || '未命名'}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="px-2 py-3">
                                {editingShotTags === shot.index ? (
                                  <div className="flex flex-col gap-1.5">
                                    {functionGroup ? (
                                      <div className="flex flex-wrap gap-1">
                                        {functionGroup.tags.map((t) => {
                                          const onTag = shotTagDraft.includes(t.id);
                                          return (
                                            <button
                                              key={t.id}
                                              type="button"
                                              aria-pressed={onTag}
                                              onClick={() => toggleShotTag(t.id)}
                                              className={cn(
                                                'rounded-xs border px-1.5 py-0.5 text-meta transition-colors',
                                                onTag ? 'border-primary bg-primary text-white' : 'border-line bg-panel text-ink-soft hover:border-primary/50',
                                              )}
                                            >
                                              {t.name}
                                            </button>
                                          );
                                        })}
                                      </div>
                                    ) : (
                                      <span className="text-meta text-ink-mute">模板未启用功能标签组</span>
                                    )}
                                    <div className="flex items-center gap-1">
                                      <Button size="sm" variant="primary" loading={updateTags.isPending} disabled={!functionGroup} onClick={() => saveShotTags(shot.index)}>
                                        确定
                                      </Button>
                                      <Button size="sm" variant="ghost" onClick={() => setEditingShotTags(null)}>
                                        取消
                                      </Button>
                                    </div>
                                  </div>
                                ) : (
                                  <div className="flex flex-wrap items-center gap-1">
                                    {shot.functionTags.length === 0 ? (
                                      <span className="text-meta text-ink-mute">—</span>
                                    ) : (
                                      shot.functionTags.map((t) => <Chip key={t.tagId}>{t.name}</Chip>)
                                    )}
                                    {canManage && (
                                      <button
                                        type="button"
                                        aria-label={'改镜头 ' + shot.index + ' 功能标签'}
                                        disabled={!functionGroup}
                                        title={functionGroup ? '改功能标签' : '模板未启用功能标签组'}
                                        onClick={() => startEditShotTags(shot)}
                                        className="inline-flex h-5 w-5 items-center justify-center rounded-full text-ink-mute hover:bg-panel-soft hover:text-ink disabled:opacity-30"
                                      >
                                        <Pencil size={11} />
                                      </button>
                                    )}
                                  </div>
                                )}
                                {canManage && hasShotFnOrig && (
                                  <OriginalHint
                                    text={
                                      shotFnOrig && shotFnOrig.length > 0
                                        ? shotFnOrig.map((t) => t.name).join('、')
                                        : '（空）'
                                    }
                                    busy={restoringKey === 'shotfn:' + shot.index}
                                    onRestore={() =>
                                      void doRestore('shotfn:' + shot.index, {
                                        shotFunctionTags: [shot.index],
                                      })
                                    }
                                  />
                                )}
                              </td>
                              <td className="break-words px-2 py-3 text-meta leading-relaxed text-ink-soft">
                                {shot.provenSellingPoints || <span className="text-ink-mute">—</span>}
                                {canManage && typeof shotOrig?.provenSellingPoints === 'string' && (
                                  <OriginalHint
                                    text={originalValueText(shotOrig.provenSellingPoints)}
                                    busy={restoringKey === 'shot:' + shot.index + ':proven'}
                                    onRestore={() =>
                                      void doRestore('shot:' + shot.index + ':proven', {
                                        shots: [
                                          { shotIndex: shot.index, provenSellingPoints: true },
                                        ],
                                      })
                                    }
                                  />
                                )}
                              </td>
                              <td className="break-words px-2 py-3 text-meta leading-relaxed">
                                <ShotTranscriptLines
                                  shot={shot}
                                  canManage={canManage}
                                  onSaveSpeaker={(lineIndex, speaker) =>
                                    changeTranscriptSpeaker(shot, lineIndex, speaker)
                                  }
                                  originalSpeakers={
                                    originals?.shots[String(shot.index)]?.transcriptSpeakers
                                  }
                                  onRestoreSpeaker={(lineIndex) =>
                                    restoreTranscriptSpeaker(shot.index, lineIndex)
                                  }
                                  restoringIndex={
                                    restoringKey?.startsWith('speaker:' + shot.index + ':')
                                      ? Number(restoringKey.split(':')[2])
                                      : null
                                  }
                                />
                              </td>
                              {shotFields.map((f) => (
                                <td key={f.key} className="break-words px-2 py-3 text-meta leading-relaxed text-ink-soft">
                                  {shot.fields[f.key] || <span className="text-ink-mute">—</span>}
                                  {canManage && shotOrig?.fields?.[f.key] !== undefined && (
                                    <OriginalHint
                                      text={originalValueText(shotOrig.fields[f.key])}
                                      busy={restoringKey === 'shot:' + shot.index + ':' + f.key}
                                      onRestore={() =>
                                        void doRestore('shot:' + shot.index + ':' + f.key, {
                                          shots: [{ shotIndex: shot.index, fields: [f.key] }],
                                        })
                                      }
                                    />
                                  )}
                                </td>
                              ))}
                              </tr>
                            </Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2.5">
                    {res.shots.map((shot, shotIdx) => {
                      const showGroupHeader =
                        shotIdx === 0 ||
                        res.shots[shotIdx - 1].segmentIndex !== shot.segmentIndex;
                      const group = shotSegmentGroups.get(shot.segmentIndex);
                      const seg = reportSegs.find((s) => s.index === shot.segmentIndex);
                      const on = currentTime >= shot.startSec && currentTime < shot.endSec;
                      const shotOrig = originals?.shots[String(shot.index)];
                      const shotFnOrig = originals?.shotFunctionTags[String(shot.index)];
                      const hasShotFnOrig = Boolean(
                        originals &&
                          Object.prototype.hasOwnProperty.call(
                            originals.shotFunctionTags,
                            String(shot.index),
                          ),
                      );
                      const shotOrigSeg = originals?.shots[String(shot.index)]?.segmentIndex;
                      const shotOrigSegLabel =
                        typeof shotOrigSeg === 'number'
                          ? reportSegs.find((s) => s.index === shotOrigSeg)?.label || '未命名'
                          : '';
                      const segOptions = segmentSelectOptions.some(
                        (o) => o.value === String(shot.segmentIndex),
                      )
                        ? segmentSelectOptions
                        : [
                            ...segmentSelectOptions,
                            { value: String(shot.segmentIndex), label: seg?.label || '未命名' },
                          ];
                      return (
                        <Fragment key={shot.index}>
                          {showGroupHeader && group && (
                            <div className="rounded-lg border border-line-soft bg-panel-soft/50 px-2.5 py-1.5 text-meta font-medium text-ink-soft">
                              {group.label} · {formatRange(group.start, group.end)} · {group.count}{' '}
                              个镜头
                            </div>
                          )}
                          <div
                            id={'shot-' + shot.index}
                            data-highlighted={highlightShot === shot.index ? 'true' : undefined}
                            role="button"
                            tabIndex={0}
                            onClick={() => seek(shot.startSec)}
                          onKeyDown={(e) => {
                            if (e.target !== e.currentTarget) return;
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              seek(shot.startSec);
                            }
                          }}
                          className={cn(
                            'rounded-xl border p-3 text-left transition-colors',
                            on ? 'border-primary-line bg-primary-soft/30' : 'border-line-soft bg-panel hover:bg-panel-soft/50',
                            highlightShot === shot.index && 'border-primary ring-2 ring-primary/70',
                          )}
                        >
                          <div className="flex items-center gap-2.5">
                            <input
                              type="checkbox"
                              aria-label={'选择镜头 ' + shot.index}
                              className="h-3.5 w-3.5 shrink-0 cursor-pointer accent-cta"
                              checked={selectedShotIndexes.includes(shot.index)}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => toggleShotSelected(shot.index, e.target.checked)}
                            />
                            {shot.keyframeUrl ? (
                              <img
                                src={shot.keyframeUrl}
                                alt={'镜头 ' + shot.index + ' 关键帧'}
                                className="h-20 w-14 max-w-none shrink-0 cursor-zoom-in rounded-md border border-line-soft object-cover"
                                onMouseEnter={startShotPreview(shot)}
                                onMouseMove={moveShotPreview(shot)}
                                onMouseLeave={endShotPreview(shot)}
                              />
                            ) : (
                              <CoverImage seed={shot.keyframeSeed} className="h-20 w-14 shrink-0 rounded-md" />
                            )}
                            <div className="min-w-0 flex-1">
                              <p className="font-mono text-meta tabular-nums text-ink-mute">
                                镜 {shot.index} · {formatRange(shot.startSec, shot.endSec)}
                              </p>
                              {canManage ? (
                                <div className="mt-1 flex max-w-40 flex-col items-start gap-0.5">
                                  <Select
                                    block
                                    aria-label={'镜头 ' + shot.index + ' 段落'}
                                    value={String(shot.segmentIndex)}
                                    options={segOptions}
                                    disabled={segmentBusy !== null}
                                    onClick={(e) => e.stopPropagation()}
                                    onChange={(e) => changeShotSegment(shot, Number(e.target.value))}
                                    className="h-7 text-meta"
                                  />
                                  {typeof shotOrigSeg === 'number' && (
                                    <>
                                      <span className="text-micro leading-none text-warn-deep">人工改过</span>
                                      <OriginalHint
                                        text={shotOrigSegLabel}
                                        busy={restoringKey === 'shotseg:' + shot.index}
                                        onRestore={() =>
                                          void doRestore('shotseg:' + shot.index, {
                                            shots: [{ shotIndex: shot.index, segmentIndex: true }],
                                          })
                                        }
                                      />
                                    </>
                                  )}
                                </div>
                              ) : (
                                <span className={cn('mt-1 inline-flex items-center rounded-xs border px-1.5 py-px text-meta', stageBlockClass(seg?.stage ?? null))}>
                                  {seg?.label || '未命名'}
                                </span>
                              )}
                            </div>
                            <div className="flex shrink-0 flex-col items-stretch gap-0.5">
                              {canManage && (
                                <button
                                  type="button"
                                  aria-label={'编辑镜头 ' + shot.index}
                                  title="编辑这个镜头"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setEditingShotIndex(shot.index);
                                  }}
                                  className="inline-flex flex-col items-center gap-0.5 rounded-xs px-1.5 py-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-primary"
                                >
                                  <Pencil size={13} />
                                  编辑
                                </button>
                              )}
                              <button
                                type="button"
                                aria-label={'下载镜头 ' + shot.index}
                                title="下载这个镜头"
                                disabled={Boolean(shotClipBusy)}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  downloadShotClip([shot.index]);
                                }}
                                className="inline-flex flex-col items-center gap-0.5 rounded-xs px-1.5 py-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-primary disabled:opacity-40"
                              >
                                <Download size={13} />
                                {shotClipBusy === String(shot.index) ? '裁剪中' : '下载'}
                              </button>
                              {canAnalyze && (
                                <button
                                  type="button"
                                  aria-label={'复刻镜头 ' + shot.index}
                                  title={singleShotRemakeTitle(shot)}
                                  disabled={shotSeconds(shot) > MAX_SHOT_SECONDS + 0.001}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    openScriptForIndexes([shot.index]);
                                  }}
                                  className="inline-flex flex-col items-center gap-0.5 rounded-xs px-1.5 py-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-primary disabled:opacity-40"
                                >
                                  <Wand2 size={13} />
                                  复刻
                                </button>
                              )}
                            </div>
                          </div>
                          <dl className="mt-2.5 flex flex-col gap-1.5 text-meta leading-relaxed">
                            {(shot.functionTags.length > 0 || (canManage && hasShotFnOrig)) && (
                              <div className="flex gap-2">
                                <dt className="w-16 shrink-0 text-ink-mute">功能标签</dt>
                                <dd className="min-w-0 flex-1">
                                  <div className="flex flex-wrap gap-1">
                                    {shot.functionTags.map((t) => (
                                      <Chip key={t.tagId}>{t.name}</Chip>
                                    ))}
                                    {shot.functionTags.length === 0 && (
                                      <span className="text-ink-mute">—</span>
                                    )}
                                  </div>
                                  {canManage && hasShotFnOrig && (
                                    <OriginalHint
                                      text={
                                        shotFnOrig && shotFnOrig.length > 0
                                          ? shotFnOrig.map((t) => t.name).join('、')
                                          : '（空）'
                                      }
                                      busy={restoringKey === 'shotfn:' + shot.index}
                                      onRestore={() =>
                                        void doRestore('shotfn:' + shot.index, {
                                          shotFunctionTags: [shot.index],
                                        })
                                      }
                                    />
                                  )}
                                </dd>
                              </div>
                            )}
                            {(shot.provenSellingPoints ||
                              (canManage && typeof shotOrig?.provenSellingPoints === 'string')) && (
                              <div className="flex gap-2">
                                <dt className="w-16 shrink-0 text-ink-mute">证明卖点</dt>
                                <dd className="min-w-0 flex-1 text-ink-soft">
                                  {shot.provenSellingPoints || <span className="text-ink-mute">—</span>}
                                  {canManage && typeof shotOrig?.provenSellingPoints === 'string' && (
                                    <OriginalHint
                                      text={originalValueText(shotOrig.provenSellingPoints)}
                                      busy={restoringKey === 'shot:' + shot.index + ':proven'}
                                      onRestore={() =>
                                        void doRestore('shot:' + shot.index + ':proven', {
                                          shots: [
                                            { shotIndex: shot.index, provenSellingPoints: true },
                                          ],
                                        })
                                      }
                                    />
                                  )}
                                </dd>
                              </div>
                            )}
                            <div className="flex gap-2">
                              <dt className="w-16 shrink-0 text-ink-mute">台词</dt>
                              <dd className="min-w-0 flex-1">
                                <ShotTranscriptLines
                                  shot={shot}
                                  canManage={canManage}
                                  onSaveSpeaker={(lineIndex, speaker) =>
                                    changeTranscriptSpeaker(shot, lineIndex, speaker)
                                  }
                                  originalSpeakers={
                                    originals?.shots[String(shot.index)]?.transcriptSpeakers
                                  }
                                  onRestoreSpeaker={(lineIndex) =>
                                    restoreTranscriptSpeaker(shot.index, lineIndex)
                                  }
                                  restoringIndex={
                                    restoringKey?.startsWith('speaker:' + shot.index + ':')
                                      ? Number(restoringKey.split(':')[2])
                                      : null
                                  }
                                />
                              </dd>
                            </div>
                            {shotFields.map((f) => {
                              const value = shot.fields[f.key];
                              const origField = shotOrig?.fields?.[f.key];
                              if (!value && origField === undefined) return null;
                              return (
                                <div key={f.key} className="flex gap-2">
                                  <dt className="w-16 shrink-0 text-ink-mute">{f.label}</dt>
                                  <dd className="min-w-0 flex-1 text-ink-soft">
                                    {value || <span className="text-ink-mute">—</span>}
                                    {canManage && origField !== undefined && (
                                      <OriginalHint
                                        text={originalValueText(origField)}
                                        busy={restoringKey === 'shot:' + shot.index + ':' + f.key}
                                        onRestore={() =>
                                          void doRestore('shot:' + shot.index + ':' + f.key, {
                                            shots: [{ shotIndex: shot.index, fields: [f.key] }],
                                          })
                                        }
                                      />
                                    )}
                                  </dd>
                                </div>
                              );
                            })}
                          </dl>
                          </div>
                        </Fragment>
                      );
                    })}
                  </div>
                )}
              </Panel>

              {/* 报告整体结果反馈：点踩 + 评价（每份报告各一份，所有能看结果的用户可见） */}
              {activeReport && <ReportFeedbackPanel key={activeReport.id} reportId={activeReport.id} />}
            </>
          )}
          {activeReport && (
            <ReportEvidencePanel key={'ev-' + activeReport.id} reportId={activeReport.id} />
          )}
          {activeReport && <ReportRawArchive key={activeReport.id} reportId={activeReport.id} />}
        </div>
      </div>

      {shotPreviewArmed && shotPreview?.shot.keyframeUrl && (
        <HoverPreview
          src={shotPreview.shot.keyframeUrl}
          video={
            hasVideo && item?.videoUrl
              ? {
                  src: item.videoUrl,
                  startSec: shotPreview.shot.startSec,
                  endSec: shotPreview.shot.endSec,
                }
              : null
          }
          name={`镜头 ${shotPreview.shot.index} · ${formatRange(shotPreview.shot.startSec, shotPreview.shot.endSec)}`}
          width={shotPreview.width}
          height={shotPreview.height}
          pointer={shotPreview.pointer}
          boxWidth={360}
        />
      )}

      {/* 选择模板 / 开始拆解 */}
      <Modal open={analyzeOpen} onClose={() => setAnalyzeOpen(false)} title="选择拆解模板" width={460}>
        <div className="flex flex-col gap-3 p-4.5">
          <FormField label="拆解模板" htmlFor="analyze-template">
            <Select
              id="analyze-template"
              block
              className="bg-panel"
              value={templateId}
              options={[
                { value: '', label: '按商品/公司默认' },
                ...templates.map((t) => ({ value: t.id, label: t.name + (t.builtIn ? '（内置）' : ' · 第 ' + t.revision + ' 版') })),
              ]}
              onChange={(e) => setTemplateId(e.target.value)}
            />
          </FormField>
          <Notice tone="info">
            {templateId === '' && defaultRule ? '将按' + defaultRule.source + '使用「' + defaultRule.templateName + '」。' : ''}
            会调用模型生成拆解结果并产生费用；完成后在详情页显示报告。
          </Notice>
          {analyzeError && <Notice tone="error">{analyzeError}</Notice>}
          <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
            <Button size="sm" variant="ghost" onClick={() => setAnalyzeOpen(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" loading={createReport.isPending} onClick={submitAnalyze}>
              开始拆解
            </Button>
          </div>
        </div>
      </Modal>

      {/* 编辑分类 */}
      <Modal open={classifyOpen} onClose={() => setClassifyOpen(false)} title="编辑分类" width={460}>
        <div className="flex flex-col gap-3 p-4.5">
          <FormField label="产品标签" htmlFor="classify-product">
            <Select
              id="classify-product"
              block
              className="bg-panel"
              value={cProductId}
              options={[{ value: '', label: '未标产品' }, ...products.map((p) => ({ value: p.id, label: p.name }))]}
              onChange={(e) => setCProductId(e.target.value)}
            />
          </FormField>
          <FormField label="归属" htmlFor="classify-ownership">
            <Select
              id="classify-ownership"
              block
              className="bg-panel"
              value={cOwnership === 'competitor' ? 'competitor' : cOwnership}
              options={[
                { value: '', label: '未设归属' },
                { value: 'self', label: '我方' },
                { value: 'competitor', label: '竞品' },
              ]}
              onChange={(e) => setCOwnership(e.target.value as OwnershipKind)}
            />
          </FormField>
          {cOwnership === 'competitor' && (
            <FormField label="归属竞品" htmlFor="classify-competitor" required>
              <Select
                id="classify-competitor"
                block
                className="bg-panel"
                value={cCompetitorId}
                options={[{ value: '', label: '选择竞品' }, ...competitors.map((c) => ({ value: c.id, label: c.name }))]}
                onChange={(e) => setCCompetitorId(e.target.value)}
              />
            </FormField>
          )}
          {classifyError && <Notice tone="error">{classifyError}</Notice>}
          <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
            <Button size="sm" variant="ghost" onClick={() => setClassifyOpen(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" loading={classify.isPending} onClick={submitClassify}>
              保存
            </Button>
          </div>
        </div>
      </Modal>

      {activeReport && completed && (
        <>
          <TagEditModal
            open={tagOpen}
            onClose={() => setTagOpen(false)}
            report={activeReport}
            onSaved={(updated: TeardownReportView) => {
              qc.setQueryData(teardownKeys.report(updated.id), updated);
            }}
          />
          {reviseOpen && (
            <ReportReviseModal
              open={reviseOpen}
              onClose={() => setReviseOpen(false)}
              report={activeReport}
              onSaved={(updated: TeardownReportView) => {
                qc.setQueryData(teardownKeys.report(updated.id), updated);
              }}
            />
          )}
          {editingShot && (
            <ShotEditModal
              open
              onClose={() => setEditingShotIndex(null)}
              report={activeReport}
              shot={editingShot}
              videoUrl={item?.videoUrl}
              onSaved={(updated: TeardownReportView) => {
                qc.setQueryData(teardownKeys.report(updated.id), updated);
              }}
              onResplitStarted={(updated: TeardownReportView) => {
                qc.setQueryData(teardownKeys.report(updated.id), updated);
                setSelectedShotIndexes([]);
                setEditingShotIndex(null);
              }}
            />
          )}
          <ScriptModal
            open={scriptShotIndices !== null}
            onClose={() => {
              setScriptShotIndices(null);
              setScriptShotIds([]);
            }}
            reportId={activeReport.id}
            shotIndices={scriptShotIndices ?? NO_SHOT_INDICES}
            shotIds={scriptShotIds}
          />
          {mixcutOpen && (
            <MixcutDraftModal
              open={mixcutOpen}
              onClose={() => setMixcutOpen(false)}
              reportId={activeReport.id}
            />
          )}
        </>
      )}

      <QrAddressModal
        open={qrOpen}
        onClose={() => setQrOpen(false)}
        title="手机看片"
        path={'/teardown/items/' + item.id + (activeReportId ? '?report=' + encodeURIComponent(activeReportId) : '')}
      />

      <BackToTop />
    </TeardownShell>
  );
}


/** 报告页悬浮「回到顶部」按钮：页面滚动一段距离后出现，点击平滑滚回顶部。 */
function BackToTop() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const onScroll = () => setShow(window.scrollY > 360);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);
  if (!show) return null;
  return (
    <button
      type="button"
      aria-label="回到顶部"
      title="回到顶部"
      onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
      className="fixed bottom-6 right-6 z-10 inline-flex h-10 w-10 items-center justify-center rounded-full border border-line bg-panel text-ink-soft shadow-float transition-colors hover:border-primary-line hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
    >
      <ArrowUp size={16} />
    </button>
  );
}

function TagRow({
  label,
  tags,
  empty,
  cls,
}: {
  label: string;
  tags: { tagId: string; name: string }[];
  empty: string;
  cls: string;
}) {
  return (
    <div className="grid grid-cols-[68px_1fr] items-start gap-2">
      <span className="text-meta leading-6 text-ink-mute">{label}</span>
      {tags.length === 0 ? (
        <span className="text-meta leading-6 text-ink-mute">{empty}</span>
      ) : (
        <div className="flex flex-wrap gap-1">
          {tags.map((t) => (
            <span key={t.tagId} className={cls}>
              {t.name}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
