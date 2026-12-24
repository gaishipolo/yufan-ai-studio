/* 分块上传共享模块（扩展页 / service worker 共用，Phase 4.3）：
 * start（按文件指纹续传）→ 预签名分块直传（CORS 不可用自动 fallback 中转）→ complete。
 * 不读写 Cookie；设备密钥仅放在请求头 Authorization 中。 */
(function (root) {
  'use strict';

  async function jsonFetch(url, options) {
    const res = await fetch(url, Object.assign({ credentials: 'omit', cache: 'no-store' }, options || {}));
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(json.message || '请求失败 HTTP ' + res.status);
      error.status = res.status;
      throw error;
    }
    if (json.data === undefined) throw new Error('服务响应异常（HTTP ' + res.status + '）');
    return json.data;
  }

  function fileFingerprint(file) {
    return [file.name || '', file.size, file.lastModified || 0].join(':');
  }

  async function uploadBlob(options) {
    const opts = options || {};
    const base = String(opts.apiOrigin || '').replace(/\/+$/, '') + (opts.apiBase || '/api/v1') + '/teardown/uploads';
    const headers = Object.assign({}, opts.headers || {});
    const blob = opts.blob;
    if (!blob || !blob.size) throw new Error('文件为空');
    const filename = opts.filename || blob.name || 'upload.mp4';
    const start = await jsonFetch(base + '/multipart/start', {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, headers),
      body: JSON.stringify({
        filename,
        sizeBytes: blob.size,
        contentType: blob.type || 'video/mp4',
        fingerprint: opts.fingerprint || fileFingerprint(blob),
        purpose: opts.purpose || 'creative',
        direct: opts.direct !== false,
      }),
    });
    const sid = start.sessionId;
    let mode = start.mode || 'relay';
    const partSize = start.partSize || blob.size;
    const total = start.totalParts || 1;
    const done = new Map();
    for (const part of start.parts || []) done.set(part.partNumber, part.etag || '');
    const progress = (n) => {
      if (typeof opts.onProgress === 'function') opts.onProgress({ uploaded: n, total });
    };

    const missing = [];
    for (let n = 1; n <= total; n += 1) if (!done.has(n)) missing.push(n);

    if (mode === 'direct' && missing.length) {
      try {
        const res = await jsonFetch(base + '/' + sid + '/part-urls', {
          method: 'POST',
          headers: Object.assign({ 'Content-Type': 'application/json' }, headers),
          body: JSON.stringify({ partNumbers: missing }),
        });
        for (const item of res.urls || []) {
          if (item.uploaded) {
            done.set(item.partNumber, item.etag || '');
            continue;
          }
          const chunk = blob.slice((item.partNumber - 1) * partSize, Math.min(blob.size, item.partNumber * partSize));
          let response;
          try {
            response = await fetch(item.url, { method: 'PUT', body: chunk, credentials: 'omit' });
          } catch (error) {
            const directError = new Error('direct_unavailable');
            directError.directFailed = true;
            throw directError;
          }
          if (!response.ok) throw new Error('分块直传失败 HTTP ' + response.status);
          const etag = response.headers.get('etag') || '';
          done.set(item.partNumber, etag);
          progress(done.size);
        }
      } catch (error) {
        if (!error.directFailed) throw error;
        const fb = await jsonFetch(base + '/' + sid + '/fallback', {
          method: 'POST',
          headers: Object.assign({ 'Content-Type': 'application/json' }, headers),
          body: '{}',
        });
        mode = fb.mode || 'relay';
        done.clear();
      }
    }

    if (mode !== 'direct') {
      for (let n = 1; n <= total; n += 1) {
        if (done.has(n)) continue;
        const chunk = blob.slice((n - 1) * partSize, Math.min(blob.size, n * partSize));
        const res = await fetch(base + '/' + sid + '/parts/' + n, {
          method: 'PUT',
          credentials: 'omit',
          headers: Object.assign({ 'Content-Type': 'application/octet-stream' }, headers),
          body: chunk,
        });
        const json = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(json.message || '分块上传失败 HTTP ' + res.status);
        }
        const etag = (json.data && json.data.etag) || res.headers.get('etag') || '';
        done.set(n, etag);
        progress(done.size);
      }
    }

    const parts = [];
    for (let n = 1; n <= total; n += 1) {
      const size = n === total ? blob.size - (total - 1) * partSize : partSize;
      parts.push({ partNumber: n, etag: done.get(n) || '', size });
    }
    const completed = await jsonFetch(base + '/' + sid + '/complete', {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, headers),
      body: JSON.stringify({ parts }),
    });
    return Object.assign({ sessionId: sid, mode }, completed);
  }

  root.CreativeUpload = { uploadBlob, fileFingerprint };
})(typeof globalThis !== 'undefined' ? globalThis : self);
