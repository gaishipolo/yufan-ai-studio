/** 工作台分块上传（Phase 4.3）：与扩展 upload.js 同流程。
 * start 续传 → 对象存储预签名直传（失败自动 fallback 中转）→ relay 分块 → complete。 */
import type {
  TeardownUploadCompleteIn,
  TeardownUploadPartOut,
  TeardownUploadPartUrlOut,
  TeardownUploadSessionOut,
  TeardownUploadStartIn,
  TeardownUploadStartOut,
} from '@/shared/api/schema';

export interface UploadClient {
  start: (body: TeardownUploadStartIn) => Promise<TeardownUploadStartOut>;
  partUrls: (sessionId: string, partNumbers: number[]) => Promise<TeardownUploadPartUrlOut>;
  relayPart: (sessionId: string, partNumber: number, chunk: Blob) => Promise<TeardownUploadPartOut>;
  fallback: (sessionId: string) => Promise<TeardownUploadStartOut>;
  complete: (sessionId: string, body: TeardownUploadCompleteIn) => Promise<TeardownUploadSessionOut>;
}

export interface ChunkUploadOptions {
  filename: string;
  purpose?: 'creative' | 'capture' | 'youyou';
  fingerprint?: string;
  onProgress?: (uploaded: number, total: number) => void;
}

export async function uploadBlobChunked(
  client: UploadClient,
  blob: Blob,
  options: ChunkUploadOptions,
): Promise<{ sessionId: string; state: string }> {
  const filename = options.filename || 'upload.mp4';
  const fingerprint =
    options.fingerprint ??
    [filename, blob.size, (blob as File).lastModified ?? 0].join(':');
  const start = await client.start({
    filename,
    sizeBytes: blob.size,
    contentType: blob.type || 'video/mp4',
    fingerprint,
    purpose: options.purpose ?? 'creative',
    direct: true,
  });
  const sessionId = start.sessionId;
  let mode = start.mode ?? 'relay';
  const partSize = start.partSize ?? blob.size;
  const total = Math.max(1, start.totalParts ?? 1);
  const done = new Map<number, string>();
  for (const part of start.parts ?? []) done.set(part.partNumber, part.etag ?? '');
  const missing: number[] = [];
  for (let n = 1; n <= total; n += 1) if (!done.has(n)) missing.push(n);

  if (mode === 'direct' && missing.length > 0) {
    let directFailed = false;
    try {
      const res = await client.partUrls(sessionId, missing);
      for (const item of res.urls ?? []) {
        if (item.uploaded) {
          done.set(item.partNumber, item.etag ?? '');
          continue;
        }
        const chunk = blob.slice(
          (item.partNumber - 1) * partSize,
          Math.min(blob.size, item.partNumber * partSize),
        );
        if (!item.url) {
          directFailed = true;
          break;
        }
        let response: Response;
        try {
          response = await fetch(item.url, { method: 'PUT', body: chunk, credentials: 'omit' });
        } catch {
          directFailed = true;
          break;
        }
        if (!response.ok) {
          directFailed = true;
          break;
        }
        done.set(item.partNumber, response.headers.get('etag') ?? '');
        options.onProgress?.(done.size, total);
      }
    } catch {
      directFailed = true;
    }
    if (directFailed) {
      const fb = await client.fallback(sessionId);
      mode = fb.mode ?? 'relay';
      done.clear();
    }
  }

  if (mode !== 'direct') {
    for (let n = 1; n <= total; n += 1) {
      if (done.has(n)) continue;
      const chunk = blob.slice((n - 1) * partSize, Math.min(blob.size, n * partSize));
      const part = await client.relayPart(sessionId, n, chunk);
      done.set(n, part.etag ?? '');
      options.onProgress?.(done.size, total);
    }
  }

  const parts = [];
  for (let n = 1; n <= total; n += 1) {
    const size = n === total ? blob.size - (total - 1) * partSize : partSize;
    parts.push({ partNumber: n, etag: done.get(n) ?? '', size });
  }
  const completed = await client.complete(sessionId, { parts });
  return { sessionId, state: completed.state ?? 'completed' };
}
