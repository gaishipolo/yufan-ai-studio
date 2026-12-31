import { useEffect, useRef, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { Chip, Skeleton } from '@/shared/ui';
import { useCreativeItem, useReport } from '@app/entities/teardown/api/teardown.queries';
import type {
  ReportShot,
  StructureSegment,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import type { ShotReferenceSource } from './shotReference';

function sec(value: number): string {
  const rounded = Math.round(value * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

function transcriptText(shot: ReportShot): string {
  return (shot.transcriptZh || shot.transcriptOriginal || '').trim();
}

function visualText(shot: ReportShot, report: TeardownReportView): string {
  const fields = shot.fields ?? {};
  const specFields = report.templateSnapshot?.shotFields ?? [];
  const key =
    specFields.find((f) => f.key === 'visual' || (f.label ?? '').includes('画面'))?.key ??
    'visual';
  return String(fields[key] || fields.visual || '').trim();
}

const SEGMENT_OVERLAP_MIN_SEC = 0.05;

/**
 * 段落内有哪些镜头：按时间段重叠取（与段落边界交叉的镜头也算），
 * 而不是只看 shot.segmentIndex——结构段落的边界经常落在某个镜头中间，
 * 按中点归段会让某些段没有任何 segmentIndex 匹配的镜头，口播和画面就丢了。
 */
function shotsInSegment(shots: ReportShot[], seg: StructureSegment): ReportShot[] {
  const overlapped = shots.filter((shot) => {
    const overlap = Math.min(shot.endSec, seg.endSec) - Math.max(shot.startSec, seg.startSec);
    return overlap > SEGMENT_OVERLAP_MIN_SEC;
  });
  const picked = overlapped.length
    ? overlapped
    : shots.filter((shot) => shot.segmentIndex === seg.index);
  return picked.slice().sort((a, b) => a.index - b.index);
}

function findShot(shots: ReportShot[], ref: ShotReferenceSource): ReportShot | undefined {
  // shotId 是镜头稳定编号：带了就只认它，重拆后找不到算失效，不能按序号误配到别的镜头
  if (ref.shotId) return shots.find((shot) => shot.shotId === ref.shotId);
  if (ref.shotIndex > 0) return shots.find((shot) => shot.index === ref.shotIndex);
  return undefined;
}

const SKIP_CHAR_RE = /[\s，,。！？!?；;：:、\u3000“”"'（）()《》<>…—\-~～]/;

/** 忽略空白与标点找句子：返回原文起止下标（含标点原样高亮），找不到返回 null */
function looseRange(text: string, needle: string): { start: number; end: number } | null {
  let normText = '';
  const map: number[] = [];
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (SKIP_CHAR_RE.test(ch)) continue;
    normText += ch.toLowerCase();
    map.push(i);
  }
  let normNeedle = '';
  for (const ch of needle) {
    if (SKIP_CHAR_RE.test(ch)) continue;
    normNeedle += ch.toLowerCase();
  }
  if (!normNeedle) return null;
  const at = normText.indexOf(normNeedle);
  if (at < 0) return null;
  return { start: map[at], end: map[at + normNeedle.length - 1] + 1 };
}

function Transcript({ text, highlight }: { text: string; highlight?: string }) {
  const needle = (highlight ?? '').trim();
  if (!needle) return <>{text}</>;
  const exact = text.indexOf(needle);
  const range =
    exact >= 0 ? { start: exact, end: exact + needle.length } : looseRange(text, needle);
  if (!range) {
    // 报告修订后索引没同步等极端情况：原文照常显示，参考句单独标出来，不静默丢掉
    return (
      <>
        {text}
        <span className="mt-1 block text-ink-soft">
          <span className="text-ink-mute">参考句 </span>
          <mark className="rounded-sm bg-warn-soft px-0.5 text-ink">{needle}</mark>
        </span>
      </>
    );
  }
  return (
    <>
      {text.slice(0, range.start)}
      <mark className="rounded-sm bg-warn-soft px-0.5 text-ink">
        {text.slice(range.start, range.end)}
      </mark>
      {text.slice(range.end)}
    </>
  );
}

/** 镜头片段播放器：用来源成片的签名地址，只播 startSec ~ endSec，播到终点回到起点循环。 */
function ClipPlayer({
  videoUrl,
  poster,
  startSec,
  endSec,
}: {
  videoUrl: string;
  poster?: string;
  startSec: number;
  endSec: number;
}) {
  const ref = useRef<HTMLVideoElement | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const start = Math.max(0, startSec);
    const end = endSec > start ? endSec : null;
    const jump = () => {
      try {
        el.currentTime = start;
      } catch {
        /* 元数据未就绪时赋值可能失败，等 loadedmetadata 再跳 */
      }
    };
    const replay = () => {
      jump();
      try {
        const played = el.play();
        if (played && typeof played.catch === 'function') played.catch(() => {});
      } catch {
        /* jsdom / 自动播放被拦截：停在起点即可 */
      }
    };
    const onTime = () => {
      if (end !== null && el.currentTime >= end - 0.03) jump();
    };
    el.addEventListener('loadedmetadata', jump);
    el.addEventListener('timeupdate', onTime);
    el.addEventListener('ended', replay);
    if (el.readyState >= 1) jump();
    return () => {
      el.removeEventListener('loadedmetadata', jump);
      el.removeEventListener('timeupdate', onTime);
      el.removeEventListener('ended', replay);
      try {
        el.pause();
      } catch {
        /* 卸载瞬间暂停失败可忽略 */
      }
    };
  }, [videoUrl, startSec, endSec]);

  if (!videoUrl) {
    return (
      <div className="flex flex-col gap-1">
        {poster ? (
          <img
            src={poster}
            alt="参考镜头关键帧"
            className="block max-h-80 w-full rounded-lg border border-line-soft bg-black object-contain"
          />
        ) : (
          <div className="grid h-40 w-full place-items-center rounded-lg border border-dashed border-line-soft bg-panel-soft/40 text-meta text-ink-mute">
            原视频暂不可播放
          </div>
        )}
        {poster && <span className="text-meta text-ink-mute">原视频暂不可播放</span>}
      </div>
    );
  }
  return (
    <video
      ref={ref}
      src={videoUrl}
      poster={poster}
      controls
      playsInline
      preload="metadata"
      aria-label="参考镜头播放器"
      className="block max-h-80 w-full rounded-lg border border-line-soft bg-black object-contain"
    >
      <track kind="captions" />
    </video>
  );
}

export default function ShotReferencePanel({
  shotIndex,
  reference,
  dragActive = false,
}: {
  /** 写作台里的分镜行号（1 起），只用于无障碍标签 */
  shotIndex: number;
  reference: ShotReferenceSource | null;
  dragActive?: boolean;
}) {
  const navigate = useNavigate();
  const reportQ = useReport(reference?.reportId || undefined);
  const itemQ = useCreativeItem(reference?.itemId || undefined);

  if (!reference) {
    return (
      <section
        aria-label={'第 ' + shotIndex + ' 镜参考'}
        className={
          'flex h-full min-h-24 flex-col items-center justify-center gap-1 rounded-lg border border-dashed px-3 py-4 text-center transition-colors ' +
          (dragActive ? 'border-primary bg-primary-soft/40' : 'border-line-soft bg-panel-soft/30')
        }
      >
        <span className="text-meta font-medium text-ink-soft">暂无参考</span>
        <span className="text-meta text-ink-mute">
          {dragActive ? '松开鼠标，设为这一镜的参考' : '从左侧「找参考」拖一条句子到这里'}
        </span>
      </section>
    );
  }

  const report = reportQ.data;
  const res = report?.result ?? null;
  const itemTitle = itemQ.data?.title ?? '';
  const openReport =
    reference.itemId && reference.reportId ? (
      <button
        type="button"
        className="shrink-0 text-primary-deep underline underline-offset-2"
        onClick={() =>
          navigate(
            '/teardown/items/' +
              encodeURIComponent(reference.itemId) +
              '?report=' +
              encodeURIComponent(reference.reportId),
          )
        }
      >
        原报告
      </button>
    ) : null;

  const shell = (children: ReactNode) => (
    <section
      aria-label={'第 ' + shotIndex + ' 镜参考'}
      className="flex h-full min-w-0 flex-col gap-2 rounded-lg border border-line-soft bg-panel p-2.5"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-meta font-medium text-ink-soft">参考来源</span>
        <span className="flex min-w-0 items-center gap-1.5 text-meta text-ink-mute">
          <span className="truncate">{itemTitle || '来源视频'}</span>
          {openReport}
        </span>
      </div>
      {children}
    </section>
  );

  if (reportQ.isLoading) {
    return shell(<Skeleton className="h-24 w-full" />);
  }
  if (reportQ.isError) {
    return shell(<p className="text-meta text-ink-mute">参考加载失败，原报告可能已删除</p>);
  }
  if (!report) {
    return shell(<p className="text-meta text-ink-mute">参考暂不可用</p>);
  }
  if (report.status !== 'succeeded' || !res) {
    return shell(<p className="text-meta text-ink-mute">原报告还没完成拆解，暂时看不了参考</p>);
  }

  const shots = res.shots ?? [];
  const segs = res.structureSegments ?? [];
  let range: { startSec: number; endSec: number } | null = null;
  let sourceShots: ReportShot[] = [];
  let segmentLabel = '';

  if (reference.kind === 'segment') {
    const seg = segs.find((item) => item.index === reference.segmentIndex);
    if (seg) {
      range = { startSec: seg.startSec, endSec: seg.endSec };
      segmentLabel = seg.label || reference.label || '段落';
      sourceShots = shotsInSegment(shots, seg);
    }
  } else {
    const shot = findShot(shots, reference);
    if (shot) {
      range = { startSec: shot.startSec, endSec: shot.endSec };
      sourceShots = [shot];
    }
  }

  if (!range) {
    return shell(
      <p className="text-meta text-ink-mute">
        {reference.kind === 'segment'
          ? '参考已失效：原报告里找不到这个段落'
          : '参考已失效：原报告里找不到这个镜头'}
      </p>,
    );
  }

  const videoUrl = itemQ.data?.videoUrl ?? '';
  const poster = sourceShots[0]?.keyframeUrl;
  const onlyShot = reference.kind === 'shot' ? sourceShots[0] : undefined;

  return shell(
    <>
      {onlyShot ? (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-1.5 text-meta text-ink-mute">
            <Chip>镜 {onlyShot.index}</Chip>
            <span>
              {sec(onlyShot.startSec)}–{sec(onlyShot.endSec)} 秒
            </span>
          </div>
          <div>
            <span className="text-meta text-ink-mute">口播原文</span>
            <p className="whitespace-pre-wrap text-meta leading-relaxed text-ink">
              {transcriptText(onlyShot) ? (
                <Transcript
                  text={transcriptText(onlyShot)}
                  highlight={reference.excerpt}
                />
              ) : (
                <span className="text-ink-mute">（无口播）</span>
              )}
            </p>
          </div>
          <div>
            <span className="text-meta text-ink-mute">画面</span>
            <p className="whitespace-pre-wrap text-meta leading-relaxed text-ink-soft">
              {visualText(onlyShot, report) || <span className="text-ink-mute">（无画面描述）</span>}
            </p>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-1.5 text-meta text-ink-mute">
            <Chip>{segmentLabel}</Chip>
            <span>
              {sec(range.startSec)}–{sec(range.endSec)} 秒
            </span>
          </div>
          {sourceShots.map((shot) => (
            <div
              key={shot.shotId || shot.index}
              className="flex flex-col gap-1 border-t border-line-soft pt-2 first:border-t-0 first:pt-0"
            >
              <span className="text-meta font-medium text-ink-soft">镜 {shot.index}</span>
              <div>
                <span className="text-meta text-ink-mute">口播原文</span>
                <p className="whitespace-pre-wrap text-meta leading-relaxed text-ink">
                  {transcriptText(shot) || <span className="text-ink-mute">（无口播）</span>}
                </p>
              </div>
              <div>
                <span className="text-meta text-ink-mute">画面</span>
                <p className="whitespace-pre-wrap text-meta leading-relaxed text-ink-soft">
                  {visualText(shot, report) || (
                    <span className="text-ink-mute">（无画面描述）</span>
                  )}
                </p>
              </div>
            </div>
          ))}
          {sourceShots.length === 0 && (
            <p className="text-meta text-ink-mute">这一段没有镜头口播与画面</p>
          )}
        </div>
      )}
      <ClipPlayer
        videoUrl={videoUrl}
        poster={poster}
        startSec={range.startSec}
        endSec={range.endSec}
      />
    </>,
  );
}
