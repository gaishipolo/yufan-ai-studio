/* 页面世界 hook：只旁路读取 JSON 响应中的白名单字段，不转发请求头/Cookie/原始响应。 */
(() => {
  if (window.__creativeCaptureHook) return;
  window.__creativeCaptureHook = true;
  const core = globalThis.CreativeCaptureCore;
  if (!core) return;
  const cache = new Map();
  let route = location.href;
  const send = (rows) =>
    window.postMessage(
      { type: 'CREATIVE_CAPTURE_CANDIDATES_V1', page: core.pageURL(location.href), rows },
      location.origin,
    );
  function accept(data, at) {
    if (location.href !== at) return;
    if (route !== at) {
      cache.clear();
      route = at;
    }
    const rows = core.extract(data, at);
    for (const row of rows) {
      cache.set(row.video_id, row);
      if (cache.size > 100) cache.delete(cache.keys().next().value);
    }
    if (rows.length) send(rows);
  }
  async function inspect(response, at) {
    if (
      !/json/i.test(response.headers.get('content-type') || '') ||
      Number(response.headers.get('content-length')) > 2e6
    )
      return;
    const reader = response.clone().body?.getReader();
    if (!reader) return;
    const chunks = [];
    let size = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.length;
        if (size > 2e6) {
          await reader.cancel();
          return;
        }
        chunks.push(value);
      }
      const bytes = new Uint8Array(size);
      let n = 0;
      for (const chunk of chunks) {
        bytes.set(chunk, n);
        n += chunk.length;
      }
      accept(JSON.parse(new TextDecoder().decode(bytes)), at);
    } catch {
    } finally {
      reader.releaseLock();
    }
  }
  const originalFetch = window.fetch;
  window.fetch = function (...args) {
    const at = location.href;
    const promise = Reflect.apply(originalFetch, this, args);
    promise.then((r) => inspect(r, at)).catch(() => {});
    return promise;
  };
  const originalSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (...args) {
    const at = location.href;
    this.addEventListener(
      'load',
      () => {
        try {
          if (this.responseType === 'json') accept(this.response, at);
          else if (
            (this.responseType === '' || this.responseType === 'text') &&
            /json/i.test(this.getResponseHeader('content-type') || '') &&
            this.responseText.length < 2e6
          )
            accept(JSON.parse(this.responseText), at);
        } catch {}
      },
      { once: true },
    );
    return Reflect.apply(originalSend, this, args);
  };
  window.addEventListener('message', (event) => {
    if (
      event.source !== window ||
      event.origin !== location.origin ||
      event.data?.type !== 'CREATIVE_CAPTURE_REPLAY_V1'
    )
      return;
    if (route !== location.href) {
      cache.clear();
      route = location.href;
    }
    send([...cache.values()]);
  });
})();
