import { useCallback, useEffect, useRef, useState } from 'react';
import type {
  MixcutOrderConfig,
  MixcutVoiceoverPrepareIn,
  MixcutVoiceoverStatusOut,
} from '@/shared/api/schema';
import { usePrepareMixcutVoiceover } from '@app/entities/mixcut/api/mixcut.queries';
import { describeMixcutError } from '../model/errors';
import { voiceoverPoolSignature } from '../model/voiceover';

const POLL_INTERVAL_MS = 2000;

export interface VoiceoverPreparation {
  status: MixcutVoiceoverStatusOut | null;
  error: string;
  polling: boolean;
  pending: boolean;
  run: (retryFailed?: boolean) => void;
  cancel: () => void;
}

export interface UseVoiceoverPreparationOptions {
  productId?: string;
  frameworkId?: string | null;
  config: MixcutOrderConfig;
  onReady?: () => void;
  onStatus?: (status: MixcutVoiceoverStatusOut) => void;
  onError?: (message: string, cause: unknown) => void;
}

/**
 * 口播准备的唯一轮询器：手动准备与「开始生成」自动准备共用。
 *
 * - prepare 只入队；同 body 重复 POST 即幂等轮询，`pending+running>0` 时每 2s 重发。
 * - ready 每次运行只回调一次 `onReady`；失败/取消/池变化会停止轮询。
 * - 候选池签名（产品、框架、段的类别/标签/目录/手选）变化时清空状态并让在途
 *   响应失效；条数、时长上限等运行参数变化不重置转写状态。
 * - `cancel()` 只停止前端轮询并使在途回调失效，不声称取消服务端 ASR job。
 */
export function useVoiceoverPreparation({
  productId,
  frameworkId = null,
  config,
  onReady,
  onStatus,
  onError,
}: UseVoiceoverPreparationOptions): VoiceoverPreparation {
  const prepare = usePrepareMixcutVoiceover();
  const [status, setStatus] = useState<MixcutVoiceoverStatusOut | null>(null);
  const [error, setError] = useState('');
  const [polling, setPolling] = useState(false);
  const bodyRef = useRef<MixcutVoiceoverPrepareIn | null>(null);
  const notifiedRef = useRef(false);
  // 每次 run/cancel/池重置都 +1；旧请求的回调看到不同 runId 就丢弃。
  const runIdRef = useRef(0);
  const mutateRef = useRef(prepare.mutate);
  mutateRef.current = prepare.mutate;
  const callbacksRef = useRef({ onReady, onStatus, onError });
  callbacksRef.current = { onReady, onStatus, onError };

  const handleSuccess = useCallback(
    (runId: number, data: MixcutVoiceoverStatusOut) => {
      if (runId !== runIdRef.current) return;
      setStatus(data);
      setError('');
      setPolling((data.pending ?? 0) + (data.running ?? 0) > 0);
      callbacksRef.current.onStatus?.(data);
      if (data.ready && !notifiedRef.current) {
        notifiedRef.current = true;
        callbacksRef.current.onReady?.();
      }
    },
    [],
  );

  const handleError = useCallback((runId: number, cause: unknown) => {
    if (runId !== runIdRef.current) return;
    setPolling(false);
    const message = describeMixcutError(cause);
    setError(message);
    callbacksRef.current.onError?.(message, cause);
  }, []);

  const send = useCallback(
    (runId: number, body: MixcutVoiceoverPrepareIn) => {
      bodyRef.current = body;
      mutateRef.current(body, {
        onSuccess: (data) => handleSuccess(runId, data),
        onError: (cause) => handleError(runId, cause),
      });
    },
    [handleError, handleSuccess],
  );

  const run = useCallback(
    (retryFailed = false) => {
      if (!productId) return;
      runIdRef.current += 1;
      notifiedRef.current = false;
      setError('');
      send(runIdRef.current, {
        productId,
        frameworkId: frameworkId || undefined,
        config,
        retryFailed,
      });
    },
    [config, frameworkId, productId, send],
  );

  const cancel = useCallback(() => {
    runIdRef.current += 1;
    bodyRef.current = null;
    setPolling(false);
  }, []);

  useEffect(() => {
    if (!polling) return undefined;
    const timer = window.setInterval(() => {
      if (bodyRef.current) send(runIdRef.current, bodyRef.current);
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [polling, send]);

  const poolSignature = voiceoverPoolSignature(productId, frameworkId, config);
  useEffect(() => {
    runIdRef.current += 1;
    bodyRef.current = null;
    notifiedRef.current = false;
    setPolling(false);
    setStatus(null);
    setError('');
  }, [poolSignature]);

  // 卸载后不再触发父组件的回调（定时器由上面的 effect 清理）。
  useEffect(
    () => () => {
      runIdRef.current += 1;
    },
    [],
  );

  return {
    status,
    error,
    polling,
    pending: prepare.isPending,
    run,
    cancel,
  };
}