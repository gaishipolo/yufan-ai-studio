import { useEffect, useMemo, useRef, useState, type SyntheticEvent } from 'react';
import { Trash2 } from 'lucide-react';
import type { SpecSlotIn } from '@/shared/api/schema';
import type { ModelSpec } from '@/entities/model/model/types';
import { libraryApi } from '@/entities/library/api/library.api';
import {
  useLibraryDetail,
  useLibraryMedia,
} from '@/entities/library/api/library.queries';
import {
  Button,
  ConfirmDialog,
  CoverImage,
  FormField,
  Modal,
  MultiSelect,
  Select,
  TextInput,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import {
  FRAME_CANDIDATE_DEFAULT,
  FRAME_CANDIDATE_MAX,
  FRAME_CANDIDATE_MIN,
  clampFrameCandidateCount,
  FRAME_MAX_COUNT,
  FRAME_PROMPT_MAX,
  frameSwapAvailability,
  frameValidationError,
  roundFrameTime,
  sharedTargetFrames,
  tailFrameTime,
  targetSlotOptions,
  type FrameDraft,
  type FrameSwapPayload,
} from './frameSwap';

export interface FrameSwapModalProps {
  open: boolean;
  onClose: () => void;
  /** 可选的固定参考视频槽（`video` + `fixed` + 有 assetId） */
  videoSlots: SpecSlotIn[];
  /** 图片槽位（目标槽下拉只保留 `image` + `user` + 非帧槽） */
  imageSlots: SpecSlotIn[];
  /** 现有帧草稿（保留 key 便于原地更新） */
  frames: FrameDraft[];
  candidateCount: number;
  imageModel: string;
  /** 生图模型列表（`GET /models?capability=image`） */
  models: ModelSpec[];
  /** 从某个固定视频槽入口打开时优先选中的视频槽 key */
  initialVideoSlotKey?: string;
  onSave: (payload: FrameSwapPayload) => void;
}

function createObjectUrl(blob: Blob): string {
  if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    return URL.createObjectURL(blob);
  }
  return '';
}

function revokeObjectUrl(url: string): void {
  if (!url) return;
  if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
    URL.revokeObjectURL(url);
  }
}

/**
 * 截帧换元素弹窗：
 * - 固定参考视频播放器 + 截帧 / 首帧 / 尾帧快捷（最多 3 帧）；
 * - 逐帧编辑时间点、目标参考图槽（仅 user image 非帧槽，可多选，按所选顺序传图）、帧提示词；
 * - 模板级候选数（自由输入 1–5，超范围自动夹到 1/5）与帧生图模型；
 * - 0 帧保存 = 清空帧配置，先二次确认。
 */
export function FrameSwapModal({
  open,
  onClose,
  videoSlots,
  imageSlots,
  frames: initialFrames,
  candidateCount: initialCandidateCount,
  imageModel: initialImageModel,
  models,
  initialVideoSlotKey,
  onSave,
}: FrameSwapModalProps) {
  const [selectedVideoKey, setSelectedVideoKey] = useState('');
  const [frames, setFrames] = useState<FrameDraft[]>([]);
  const [candidateCount, setCandidateCount] = useState(FRAME_CANDIDATE_DEFAULT);
  const [candidateInput, setCandidateInput] = useState(String(FRAME_CANDIDATE_DEFAULT));
  const [imageModel, setImageModel] = useState('');
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [capturing, setCapturing] = useState(false);
  const [error, setError] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);
  const wasOpenRef = useRef(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const objectUrlsRef = useRef<string[]>([]);
  const openRef = useRef(open);
  openRef.current = open;
  const previewInflightRef = useRef<Set<string>>(new Set());
  const previewFailedRef = useRef<Set<string>>(new Set());

  const imageModels = models.filter(model => model.capability === 'image');
  const targetOptions = useMemo(() => targetSlotOptions(imageSlots), [imageSlots]);
  const availability = frameSwapAvailability(videoSlots, imageSlots);
  const selectedVideoSlot =
    videoSlots.find(slot => slot.key === selectedVideoKey) ?? videoSlots[0];
  const assetId = selectedVideoSlot?.assetId ?? '';
  const media = useLibraryMedia(open && assetId ? assetId : null, open && !!assetId, 'video');
  const detail = useLibraryDetail(open && assetId ? assetId : null);

  /* 打开时按 props 初始化；关闭时释放本次创建的 object URL。 */
  useEffect(() => {
    const justOpened = open && !wasOpenRef.current;
    wasOpenRef.current = open;
    if (!justOpened) return;
    const preferredVideo =
      (initialVideoSlotKey && videoSlots.some(slot => slot.key === initialVideoSlotKey)
        ? initialVideoSlotKey
        : '') ||
      initialFrames.find(
        frame => frame.videoSlotKey && videoSlots.some(slot => slot.key === frame.videoSlotKey),
      )?.videoSlotKey ||
      videoSlots[0]?.key ||
      '';
    setSelectedVideoKey(preferredVideo);
    setFrames(
      initialFrames
        .filter(frame => (frame.videoSlotKey ?? preferredVideo) === preferredVideo)
        .map(frame => {
          const videoSlotKey = frame.videoSlotKey ?? preferredVideo;
          return {
            ...frame,
            videoSlotKey,
            ...(frame.previewUrl && !frame.previewSig
              ? {previewSig: `${videoSlotKey}|${roundFrameTime(frame.timeSec)}`}
              : {}),
          };
        }),
    );
    const nextCount = clampFrameCandidateCount(initialCandidateCount);
    setCandidateCount(nextCount);
    setCandidateInput(String(nextCount));
    const messageModels = models.filter(model => model.capability === 'image');
    const preferredModel =
      messageModels.find(model => model.id === initialImageModel)?.id ||
      messageModels.find(model => model.isDefault)?.id ||
      messageModels[0]?.id ||
      '';
    setImageModel(preferredModel);
    setCurrentTime(0);
    setDuration(0);
    setCapturing(false);
    setError('');
    setConfirmClear(false);
    previewFailedRef.current.clear();
  }, [
    open,
    initialVideoSlotKey,
    videoSlots,
    initialFrames,
    initialCandidateCount,
    initialImageModel,
    models,
  ]);

  useEffect(() => {
    if (open) {
      return () => {
        for (const url of objectUrlsRef.current) revokeObjectUrl(url);
        objectUrlsRef.current = [];
      };
    }
    for (const url of objectUrlsRef.current) revokeObjectUrl(url);
    objectUrlsRef.current = [];
    return undefined;
  }, [open]);

  /* 打开弹窗回填的已有帧没有 previewUrl：按视频槽 + 时间点补取预览图；
     改时间点后签名不一致也会重新取图，取不到就保留渐变占位。 */
  useEffect(() => {
    if (!open) return undefined;
    const timer = setTimeout(() => {
      const pending: Array<{
        index: number;
        key: string;
        assetId: string;
        timeSec: number;
        sig: string;
      }> = [];
      frames.forEach((frame, index) => {
        const slotKey = frame.videoSlotKey || selectedVideoSlot?.key || '';
        const frameAssetId =
          videoSlots.find(slot => slot.key === slotKey)?.assetId ?? '';
        const timeSec = roundFrameTime(frame.timeSec);
        const sig = `${slotKey}|${timeSec}`;
        if (!frameAssetId || frame.previewSig === sig) return;
        const requestKey = `${frameAssetId}|${timeSec}`;
        if (previewFailedRef.current.has(requestKey)) return;
        pending.push({index, key: frame.key ?? '', assetId: frameAssetId, timeSec, sig});
      });
      for (const item of pending) {
        const requestKey = `${item.assetId}|${item.timeSec}`;
        if (previewInflightRef.current.has(requestKey)) continue;
        previewInflightRef.current.add(requestKey);
        void libraryApi
          .frame(item.assetId, item.timeSec)
          .then(blob => {
            if (!openRef.current) return;
            const previewUrl = createObjectUrl(blob);
            if (previewUrl) objectUrlsRef.current.push(previewUrl);
            setFrames(current =>
              current.map((frame, index) => {
                const slotKey = frame.videoSlotKey || selectedVideoSlot?.key || '';
                if (`${slotKey}|${roundFrameTime(frame.timeSec)}` !== item.sig) return frame;
                const sameFrame = item.key ? frame.key === item.key : index === item.index;
                if (!sameFrame) return frame;
                return {
                  ...frame,
                  ...(previewUrl ? {previewUrl} : {}),
                  previewSig: item.sig,
                };
              }),
            );
          })
          .catch(() => {
            previewFailedRef.current.add(requestKey);
          })
          .finally(() => {
            previewInflightRef.current.delete(requestKey);
          });
      }
    }, 200);
    return () => clearTimeout(timer);
  }, [open, frames, videoSlots, selectedVideoSlot?.key]);

  const liveDuration = (() => {
    const fromElement = videoRef.current?.duration;
    if (typeof fromElement === 'number' && Number.isFinite(fromElement) && fromElement > 0) {
      return fromElement;
    }
    if (duration > 0) return duration;
    return detail.data?.durationSec ?? 0;
  })();

  const atLimit = frames.length >= FRAME_MAX_COUNT;
  const captureDisabled = !assetId || atLimit || capturing;

  const addFrameAt = async (timeSec: number) => {
    if (!selectedVideoSlot || !assetId) {
      setError('没有可用的固定参考视频槽');
      return;
    }
    if (frames.length >= FRAME_MAX_COUNT) {
      setError(`最多添加 ${FRAME_MAX_COUNT} 帧`);
      return;
    }
    if (capturing) return;
    setError('');
    setCapturing(true);
    try {
      const targetTime = roundFrameTime(timeSec);
      const blob = await libraryApi.frame(assetId, targetTime);
      const previewUrl = createObjectUrl(blob);
      if (previewUrl) objectUrlsRef.current.push(previewUrl);
      setFrames(current => {
        if (current.length >= FRAME_MAX_COUNT) return current;
        return [
          ...current,
          {
            videoSlotKey: selectedVideoSlot.key,
            timeSec: targetTime,
            targetSlotKeys: [],
            prompt: '',
            ...(previewUrl
              ? {previewUrl, previewSig: `${selectedVideoSlot.key}|${targetTime}`}
              : {}),
          },
        ];
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '截帧失败，请重试');
    } finally {
      setCapturing(false);
    }
  };

  const handleTimeUpdate = (event: SyntheticEvent<HTMLVideoElement>) => {
    const value = event.currentTarget.currentTime;
    if (Number.isFinite(value)) setCurrentTime(value);
  };

  const handleLoadedMetadata = (event: SyntheticEvent<HTMLVideoElement>) => {
    const value = event.currentTarget.duration;
    if (Number.isFinite(value) && value > 0) setDuration(value);
    const at = event.currentTarget.currentTime;
    if (Number.isFinite(at)) setCurrentTime(at);
  };

  const changeVideoSlot = (key: string) => {
    setSelectedVideoKey(key);
    setFrames(
      initialFrames
        .filter(frame => (frame.videoSlotKey ?? key) === key)
        .map(frame => {
          const videoSlotKey = frame.videoSlotKey ?? key;
          return {
            ...frame,
            videoSlotKey,
            ...(frame.previewUrl && !frame.previewSig
              ? {previewSig: `${videoSlotKey}|${roundFrameTime(frame.timeSec)}`}
              : {}),
          };
        }),
    );
    setCurrentTime(0);
    setDuration(0);
    setError('');
  };

  const patchFrame = (index: number, patch: Partial<FrameDraft>) => {
    setFrames(current =>
      current.map((frame, at) => (at === index ? {...frame, ...patch} : frame)),
    );
  };

  const removeFrame = (index: number) => {
    setFrames(current => current.filter((_, at) => at !== index));
    setError('');
  };

  const buildPayload = (): FrameSwapPayload => ({
    videoSlotKey: selectedVideoSlot?.key ?? '',
    frames: frames.map(frame => ({
      ...(frame.key ? {key: frame.key} : {}),
      videoSlotKey: frame.videoSlotKey || selectedVideoSlot?.key || '',
      timeSec: roundFrameTime(frame.timeSec),
      targetSlotKeys: frame.targetSlotKeys.map(key => key.trim()).filter(Boolean),
      prompt: frame.prompt.trim(),
    })),
    candidateCount,
    imageModel,
  });

  const saveDisabled =
    !availability.ok || !imageModels.length || !imageModel || capturing || !selectedVideoSlot;

  const handleSave = () => {
    if (!availability.ok) {
      setError(availability.message ?? '无法保存帧替换配置');
      return;
    }
    if (!imageModels.length || !imageModel) {
      setError('暂无可用生图模型，无法保存帧替换配置');
      return;
    }
    if (frames.length === 0) {
      setConfirmClear(true);
      return;
    }
    const invalid = frameValidationError(frames, targetOptions);
    if (invalid) {
      setError(invalid);
      return;
    }
    onSave(buildPayload());
  };

  const confirmClearAndSave = () => {
    setConfirmClear(false);
    onSave(buildPayload());
  };

  return (
    <Modal open={open} onClose={onClose} title="截帧换元素" width={820}>
      <div className="flex flex-col gap-4 px-4.5 py-4">
        {!availability.ok && availability.message && (
          <p
            role="alert"
            className="rounded-lg border border-warn-line bg-warn-soft px-2.5 py-2 text-meta text-warn-deep"
          >
            {availability.message}
          </p>
        )}
        {availability.ok && !imageModels.length && (
          <p
            role="alert"
            className="rounded-lg border border-warn-line bg-warn-soft px-2.5 py-2 text-meta text-warn-deep"
          >
            暂无可用生图模型，无法保存帧替换配置
          </p>
        )}

        {videoSlots.length > 1 && (
          <FormField label="参考视频槽" htmlFor="frame-swap-video-slot">
            <Select
              id="frame-swap-video-slot"
              block
              value={selectedVideoKey}
              options={videoSlots.map(slot => ({
                value: slot.key,
                label: slot.label?.trim() || slot.key,
              }))}
              onChange={event => changeVideoSlot(event.target.value)}
            />
          </FormField>
        )}

        <div className="overflow-hidden rounded-xl border border-line-soft bg-black/90">
          <video
            ref={videoRef}
            src={media.url}
            controls
            aria-label="参考视频"
            className="max-h-[300px] w-full"
            onTimeUpdate={handleTimeUpdate}
            onLoadedMetadata={handleLoadedMetadata}
            onDurationChange={handleLoadedMetadata}
          >
            <track kind="captions" />
          </video>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            disabled={captureDisabled}
            onClick={() => void addFrameAt(currentTime)}
          >
            {capturing ? '截帧中…' : '截帧'}
          </Button>
          <Button
            variant="secondary"
            disabled={captureDisabled}
            onClick={() => void addFrameAt(0)}
          >
            首帧
          </Button>
          <Button
            variant="secondary"
            disabled={captureDisabled}
            onClick={() => void addFrameAt(tailFrameTime(liveDuration))}
          >
            尾帧
          </Button>
          <span className="ml-auto font-mono text-micro tabular-nums text-ink-mute">
            {frames.length} / {FRAME_MAX_COUNT} 帧
          </span>
          {atLimit && (
            <span className="text-micro text-warn-deep">
              最多 {FRAME_MAX_COUNT} 帧，已达上限
            </span>
          )}
        </div>

        {frames.length > 0 && (
          <div className="flex flex-col gap-2">
            {frames.map((frame, index) => {
              const shared = sharedTargetFrames(frames, index);
              return (
                <div
                  key={frame.key ?? `new-${index}`}
                  data-frame-row={index}
                  className="grid gap-2 rounded-xl border border-line-soft bg-panel-soft p-3 sm:grid-cols-[96px_minmax(0,1fr)]"
                >
                  <CoverImage
                    src={frame.previewUrl}
                    seed={`frame-${frame.timeSec}-${index}`}
                    alt={`第 ${index + 1} 帧预览`}
                    className="aspect-video w-full rounded-lg sm:w-24"
                  />
                  <div className="flex min-w-0 flex-col gap-2">
                    <div className="flex flex-wrap items-start gap-2">
                      <FormField
                        label={`第 ${index + 1} 帧时间点（秒）`}
                        htmlFor={`frame-time-${index}`}
                        className="w-36 shrink-0"
                      >
                        <TextInput
                          id={`frame-time-${index}`}
                          type="number"
                          min={0}
                          step={0.1}
                          value={frame.timeSec}
                          aria-label={`第 ${index + 1} 帧时间点（秒）`}
                          onChange={event => {
                            const value =
                              event.target.value === '' ? 0 : Number(event.target.value);
                            patchFrame(index, {
                              timeSec: Number.isFinite(value) ? value : 0,
                            });
                          }}
                        />
                      </FormField>
                      <FormField
                        label={`第 ${index + 1} 帧目标参考图槽`}
                        htmlFor={`frame-target-${index}`}
                        className="min-w-[200px] flex-1"
                      >
                        <MultiSelect
                          id={`frame-target-${index}`}
                          ariaLabel={`第 ${index + 1} 帧目标参考图槽`}
                          options={targetOptions}
                          value={frame.targetSlotKeys}
                          onChange={values => patchFrame(index, {targetSlotKeys: values})}
                          placeholder="请选择目标参考图槽（可多选）"
                        />
                      </FormField>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="mt-5 shrink-0 text-danger hover:bg-danger-soft hover:text-danger"
                        aria-label={`删除第 ${index + 1} 帧`}
                        title="删除这一帧"
                        onClick={() => removeFrame(index)}
                      >
                        <Trash2 size={13} />
                      </Button>
                    </div>
                    {shared.length > 0 && (
                      <span className="text-micro text-ink-mute">
                        与第 {shared.join('、')} 帧共用同一目标参考图槽
                      </span>
                    )}
                    {frame.targetSlotKeys.length > 0 && (
                      <span className="text-micro text-ink-mute">
                        传图顺序：图1 = 原视频帧
                        {frame.targetSlotKeys
                          .map(
                            (key, slotIndex) =>
                              `；图${slotIndex + 2} = ${
                                targetOptions.find(option => option.value === key)?.label ?? key
                              }`,
                          )
                          .join('')}
                      </span>
                    )}
                    <FormField
                      label={`第 ${index + 1} 帧提示词`}
                      htmlFor={`frame-prompt-${index}`}
                      required
                      hint={`${frame.prompt.length} / ${FRAME_PROMPT_MAX}`}
                    >
                      <TextInput
                        id={`frame-prompt-${index}`}
                        value={frame.prompt}
                        maxLength={FRAME_PROMPT_MAX}
                        aria-label={`第 ${index + 1} 帧提示词`}
                        placeholder="例如：把背景换成海边，其余保持不变"
                        onChange={event => patchFrame(index, {prompt: event.target.value})}
                      />
                    </FormField>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="候选数" htmlFor="frame-swap-candidate-count">
            <TextInput
              id="frame-swap-candidate-count"
              type="number"
              min={FRAME_CANDIDATE_MIN}
              max={FRAME_CANDIDATE_MAX}
              step={1}
              inputMode="numeric"
              value={candidateInput}
              onChange={event => {
                const raw = event.target.value;
                if (raw.trim() === '') {
                  setCandidateInput('');
                  setCandidateCount(FRAME_CANDIDATE_DEFAULT);
                  return;
                }
                const parsed = Number(raw);
                if (!Number.isFinite(parsed)) {
                  setCandidateInput('');
                  setCandidateCount(FRAME_CANDIDATE_DEFAULT);
                  return;
                }
                const clamped = clampFrameCandidateCount(parsed);
                setCandidateCount(clamped);
                setCandidateInput(String(clamped));
              }}
              onBlur={() => {
                if (candidateInput.trim() === '' || !Number.isFinite(Number(candidateInput))) {
                  setCandidateCount(FRAME_CANDIDATE_DEFAULT);
                  setCandidateInput(String(FRAME_CANDIDATE_DEFAULT));
                }
              }}
            />
          </FormField>
          <FormField label="帧生图模型" htmlFor="frame-swap-image-model">
            <Select
              id="frame-swap-image-model"
              block
              value={imageModel}
              disabled={!imageModels.length}
              options={
                imageModels.length
                  ? imageModels.map(model => ({value: model.id, label: model.label}))
                  : [{value: '', label: '暂无可选模型'}]
              }
              onChange={event => setImageModel(event.target.value)}
            />
          </FormField>
        </div>

        {error && (
          <p
            role="alert"
            className={cn(
              'rounded-lg border border-danger-line bg-danger-soft px-2.5 py-2 text-meta text-danger-deep',
            )}
          >
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          <Button onClick={onClose}>取消</Button>
          <Button variant="primary" disabled={saveDisabled} onClick={handleSave}>
            保存
          </Button>
        </div>

        <ConfirmDialog
          open={confirmClear}
          title="清空帧替换配置？"
          description="当前模板没有帧，保存后会清空所有帧替换配置（含候选数与生图模型设置）。"
          details={[
            {label: '帧数', value: '0 帧'},
            {label: '影响', value: '模板不再包含帧替换槽位'},
          ]}
          confirmLabel="清空并保存"
          onCancel={() => setConfirmClear(false)}
          onConfirm={confirmClearAndSave}
        />
      </div>
    </Modal>
  );
}
