/* 页面世界 hook：旁路读取 JSON 响应中的白名单字段；只提取，不转发请求头/Cookie/原始响应。 */
(() => {
  if (window.__creativeCaptureHook) return;
  window.__creativeCaptureHook = true;
  const core = globalThis.CreativeCaptureCore;
  if (!core) return;
  const cache = new Map();
  let route = location.href;
  let hint = { at: '', videoId: '', platform: '' };
  const send = (rows) =>
    window.postMessage(
      { type: 'CREATIVE_CAPTURE_CANDIDATES_V1', page: core.pageURL(location.href), rows },
      location.origin,
    );
  function rememberUrl(input, at) {
    try {
      const raw =
        typeof input === 'string'
          ? input
          : input && input.url
            ? input.url
            : input && input.href
              ? input.href
              : '';
      if (!raw) return;
      const u = new URL(raw, location.href);
      if (u.hostname.toLowerCase() !== location.hostname.toLowerCase()) return;
      const p = core.platform(at);
      if (!p) return;
      for (const key of ['video_id', 'material_id', 'aweme_id', 'item_id']) {
        const value = u.searchParams.get(key) || '';
        if (/^[a-zA-Z0-9_-]{1,100}$/.test(value)) {
          hint = { at, videoId: value, platform: p };
          return;
        }
      }
    } catch {}
  }
  function domText(selectors) {
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const text = el && el.textContent ? el.textContent.replace(/\s+/g, ' ').trim() : '';
      if (text) return text.slice(0, 120);
    }
    return '';
  }
  function domMetrics() {
    const text = document.body ? document.body.innerText || '' : '';
    const pick = (label) => {
      const match = text.match(new RegExp(label + '\\s*\\n\\s*([^\\n]+)'));
      return match ? match[1].trim().slice(0, 40) : '';
    };
    const out = {};
    const views = pick('观看次数');
    if (views) out.views = views;
    const likes = pick('点赞数');
    if (likes) out.likes = likes;
    const comments = pick('评论数');
    if (comments) out.comments = comments;
    const shares = pick('转发数');
    if (shares) out.shares = shares;
    const pay = pick('用户支付金额').replace(/[¥￥]/g, '');
    if (pay) out.pay_amount = pay;
    const clickRate = pick('商品点击率');
    if (clickRate) out.click_rate = clickRate;
    return out;
  }
  function buildFallback(at) {
    const p = core.platform(at);
    const page = core.pageURL(at);
    if (!p || !page) return null;
    let id = core.pageId(at);
    if (!id && hint.platform === p && (hint.at === at || core.pageURL(hint.at) === page)) {
      id = hint.videoId;
    }
    if (!id && cache.size === 1) {
      const only = [...cache.values()][0];
      if (only.platform === p && only.page_url === page) id = only.video_id;
    }
    if (!id) return null;
    const players = [...document.querySelectorAll('video')].filter(
      (v) => v.getBoundingClientRect().width > 0,
    );
    let media = '';
    for (const v of players) {
      media = core.mediaURL(v.currentSrc || v.src || '');
      if (media) break;
    }
    const title =
      domText(['.video-info-title', '[class*="videoName"]', '[data-e2e="video-desc"]', 'h1']) ||
      (document.title || '').replace(/\s*[-_|]\s*抖音.*$/, '').trim().slice(0, 120);
    const author = domText([
      '[class*="userName"]',
      '[class*="authorName"]',
      '[data-e2e="video-author-name"]',
    ]);
    return {
      platform: p,
      platform_label: core.platforms[p].label,
      video_id: id,
      aweme_id: p === 'douyin' ? id : null,
      page_url: page,
      title,
      author,
      metrics: p === 'compass' ? domMetrics() : {},
      media_url: media,
      found_by: '页面兜底',
    };
  }
  function mergeRow(existing, row) {
    const old = existing || {};
    const next = Object.assign({}, old, row);
    next.title = row.title || old.title || '';
    next.author = row.author || old.author || '';
    next.media_url = row.media_url || old.media_url || '';
    next.aweme_id = row.aweme_id || old.aweme_id || null;
    const metrics = row.metrics && Object.keys(row.metrics).length ? row.metrics : old.metrics || {};
    next.metrics = Object.assign({}, old.metrics || {}, metrics);
    return next;
  }
  function put(rows, at) {
    if (!rows.length) return;
    if (route !== at) {
      cache.clear();
      route = at;
    }
    let changed = false;
    for (const row of rows) {
      const merged = mergeRow(cache.get(row.video_id), row);
      const prev = cache.get(row.video_id);
      if (!prev || JSON.stringify(prev) !== JSON.stringify(merged)) changed = true;
      cache.set(row.video_id, merged);
      if (cache.size > 100) cache.delete(cache.keys().next().value);
    }
    if (changed) send([...cache.values()]);
  }
  function acceptData(data, at) {
    if (location.href !== at) return;
    put(core.extract(data, at), at);
    const fallback = buildFallback(at);
    if (fallback) put([fallback], at);
  }
  async function inspect(response, at) {
    rememberUrl(response.url || '', at);
    if (
      !/json/i.test(response.headers.get('content-type') || '') ||
      Number(response.headers.get('content-length')) > 2e6
    ) {
      const fallback = buildFallback(at);
      if (fallback) put([fallback], at);
      return;
    }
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
      acceptData(JSON.parse(new TextDecoder().decode(bytes)), at);
    } catch {
    } finally {
      reader.releaseLock();
    }
    const fallback = buildFallback(at);
    if (fallback) put([fallback], at);
  }
  const originalFetch = window.fetch;
  window.fetch = function (...args) {
    const at = location.href;
    rememberUrl(args[0], at);
    const promise = Reflect.apply(originalFetch, this, args);
    promise.then((r) => inspect(r, at)).catch(() => {});
    return promise;
  };
  const originalOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__creativeCaptureUrl = url;
    return Reflect.apply(originalOpen, this, arguments);
  };
  const originalSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (...args) {
    const at = location.href;
    rememberUrl(this.__creativeCaptureUrl, at);
    this.addEventListener(
      'load',
      () => {
        try {
          rememberUrl(this.responseURL || this.__creativeCaptureUrl, at);
          if (this.responseType === 'json') acceptData(this.response, at);
          else if (
            (this.responseType === '' || this.responseType === 'text') &&
            /json/i.test(this.getResponseHeader('content-type') || '') &&
            this.responseText.length < 2e6
          )
            acceptData(JSON.parse(this.responseText), at);
        } catch {}
        const fallback = buildFallback(at);
        if (fallback) put([fallback], at);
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
    const fb = buildFallback(location.href);
    if (fb) put([fb], location.href);
    // 回放时对已有候选补一次 DOM 标题/作者/指标（接口可能先于 DOM 渲染完成）。
    const enriched = [];
    for (const row of cache.values()) {
      if (row.platform === 'compass') {
        const enrich = buildFallback(location.href);
        if (enrich && enrich.video_id === row.video_id) enriched.push(enrich);
      }
    }
    if (enriched.length) put(enriched, location.href);
    send([...cache.values()]);
  });
})();
