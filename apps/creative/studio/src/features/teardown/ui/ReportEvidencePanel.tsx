import { useState } from 'react';
import { ChevronRight } from 'lucide-react';
import { Notice, Panel, Skeleton } from '@/shared/ui';
import { useReportEvidence } from '@app/entities/teardown/api/teardown.queries';
import { formatRange } from '@app/entities/teardown/model/format';

function fmt(value: number | undefined, digits = 2): string {
  const n = Number(value);
  return Number.isFinite(n) ? n.toFixed(digits) : '0';
}

/** 报告页底部「证据包」（拆细）：默认折叠，首次展开才请求；展示逐镜头多帧拼图、词级时间、语速与停顿。 */
export function ReportEvidencePanel({ reportId }: { reportId: string }) {
  const [opened, setOpened] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const evidenceQ = useReportEvidence(reportId, loaded);
  const data = evidenceQ.data;
  const shots = data?.shots ?? [];
  const asr = data?.asr ?? {};
  const video = data?.video ?? {};
  const audio = data?.audio ?? {};
  const timingUnit = asr.timingLevel === 'segment' ? '句' : '词';
  const timingLabel =
    asr.timingLevel === 'word'
      ? asr.wordsSource === 'local_whisper'
        ? '词级时间（本地转写补齐）'
        : '词级时间'
      : asr.timingLevel === 'segment'
        ? '句级时间（ASR 未返回词级）'
        : '';

  const toggle = () => {
    if (!opened) setLoaded(true);
    setOpened((v) => !v);
  };

  return (
    <Panel className="p-0">
      <button
        type="button"
        aria-expanded={opened}
        onClick={toggle}
        className="flex w-full items-center gap-1.5 px-4.5 py-3 text-left text-xs font-medium text-ink"
      >
        <ChevronRight
          size={13}
          className={'text-ink-mute transition-transform ' + (opened ? 'rotate-90' : '')}
        />
        证据包
        <span className="min-w-0 truncate font-normal text-meta text-ink-mute">
          逐镜头多帧拼图、词级时间、语速与停顿（拆细原始信号）
        </span>
      </button>
      {opened && (
        <div className="border-t border-line-soft p-4">
          {evidenceQ.isLoading ? (
            <Skeleton className="h-32 w-full" />
          ) : evidenceQ.isError ? (
            <Notice tone="error">证据包加载失败</Notice>
          ) : !data || !data.available ? (
            <Notice tone="info">
              这条报告生成于证据包上线前（或尚未完成），重新拆解一次即可带证据包。
            </Notice>
          ) : (
            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-mute">
                <span>
                  视频 {video.width ?? 0}×{video.height ?? 0} · {fmt(video.fps, 1)}fps ·{' '}
                  {fmt(video.durationSec, 1)}s · {video.hasAudio ? '有音轨' : '无音轨'}
                </span>
                <span>
                  口播 {timingUnit} {asr.wordCount ?? 0} · {asr.speechChars ?? 0} 字 · 语速{' '}
                  {fmt(asr.speechRate, 2)} 字/秒 · 停顿 {asr.pauseCount ?? 0} 次
                  {timingLabel ? ' · ' + timingLabel : ''}
                </span>
                {audio.hasAudio ? (
                  <span>
                    音频{' '}
                    {audio.analyzed === false
                      ? '检测未完成'
                      : `平均 ${fmt(audio.meanVolumeDb ?? undefined, 1)}dB · 峰值 ${fmt(audio.maxVolumeDb ?? undefined, 1)}dB · 静音 ${audio.silenceCount ?? 0} 处（${fmt(audio.silenceSec, 1)}s，${Math.round((audio.silenceRatio ?? 0) * 100)}%）${audio.continuousAudio ? ' · 全程基本连续有声' : ''}`}
                  </span>
                ) : (
                  <span>音频 无音轨</span>
                )}
                {asr.status && asr.status !== 'ok' && (
                  <span className="text-warn-deep">转写状态：{asr.status}</span>
                )}
                <span>证据版本 v{data.version}</span>
              </div>
              {shots.length === 0 ? (
                <p className="text-meta text-ink-mute">没有逐镜头证据</p>
              ) : (
                <div className="scroll-thin flex max-h-[420px] flex-col gap-2 overflow-y-auto pr-1">
                  {shots.map((shot) => {
                    const frames = shot.frames ?? {};
                    const words = shot.words ?? [];
                    return (
                      <div
                        key={shot.index}
                        className="flex flex-col gap-2 rounded-lg border border-line-soft bg-panel-soft/50 p-2.5 sm:flex-row sm:items-start"
                      >
                        {frames.stripUrl ? (
                          <img
                            src={frames.stripUrl}
                            alt={'镜头 ' + shot.index + ' 多帧拼图'}
                            loading="lazy"
                            className="h-16 w-auto max-w-full shrink-0 rounded-md border border-line-soft bg-black/5 object-contain sm:max-w-[260px]"
                          />
                        ) : (
                          <div className="flex h-16 w-28 shrink-0 items-center justify-center rounded-md border border-dashed border-line-soft text-micro text-ink-mute">
                            无拼图
                          </div>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                            <span className="font-mono text-ink">镜 {shot.index}</span>
                            <span className="font-mono tabular-nums">
                              {formatRange(shot.startSec, shot.endSec)}
                            </span>
                            <span>
                              {frames.count ?? 0} 帧 × {frames.width ?? 0}px
                            </span>
                            <span>语速 {fmt(shot.speechRate, 2)} 字/秒</span>
                            {(shot.pauseCount ?? 0) > 0 && (
                              <span>
                                停顿 {shot.pauseCount} 次（{fmt(shot.pauseSec, 2)}s）
                              </span>
                            )}
                            {(shot.audio?.silenceRatio ?? 0) > 0.005 && (
                              <span>静音 {Math.round((shot.audio?.silenceRatio ?? 0) * 100)}%</span>
                            )}
                            {shot.audio?.hasSound === false && <span>无声</span>}
                          </div>
                          <p className="mt-1 break-words text-meta leading-relaxed text-ink-soft">
                            {words.length > 0 ? (
                              words.map((w) => w.text).join(' ')
                            ) : (
                              <span className="text-ink-mute">—</span>
                            )}
                          </p>
                          {(shot.ocr ?? []).length > 0 && (
                            <p className="mt-1 break-words text-meta leading-relaxed text-ink-mute">
                              <span className="text-ink-mute">画面文字 OCR </span>
                              {(shot.ocr ?? []).map((item) => item.text).join(' · ')}
                            </p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}
