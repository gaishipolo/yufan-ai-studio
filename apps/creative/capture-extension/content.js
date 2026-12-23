/* 隔离世界脚本：接收页面 hook 的候选（只接受同源 postMessage），应答采集页查询。 */
(() => {
  const rows = new Map();
  let currentPage = '';
  function isSupportedPage(url) {
    return typeof url === 'string' && /^https:\/\/((www\.)?douyin\.com|compass\.jinritemai\.com|compass\.jinritemai\.douyin\.com|compass\.douyin\.com|qianchuan\.jinritemai\.com|cc\.oceanengine\.com)\//.test(url);
  }
  window.addEventListener('message', (event) => {
    if (
      event.origin !== location.origin ||
      event.source !== window ||
      event.data?.type !== 'CREATIVE_CAPTURE_CANDIDATES_V1' ||
      typeof event.data.page !== 'string'
    )
      return;
    let pageOrigin = '';
    try {
      pageOrigin = new URL(event.data.page).origin;
    } catch {
      return;
    }
    if (pageOrigin !== location.origin) return;
    if (currentPage !== event.data.page) {
      rows.clear();
      currentPage = event.data.page;
    }
    if (!Array.isArray(event.data.rows)) return;
    for (const r of event.data.rows.slice(0, 100)) {
      if (!r || typeof r.video_id !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(r.video_id)) continue;
      if (!['douyin', 'compass', 'qianchuan', 'oceanengine'].includes(r.platform)) continue;
      const metrics = {};
      for (const [key, value] of Object.entries(r.metrics || {}).slice(0, 40)) {
        if (typeof value === 'string' || typeof value === 'number') {
          metrics[String(key).slice(0, 40)] = String(value).slice(0, 80);
        }
      }
      rows.set(r.video_id, {
        platform: r.platform,
        platform_label: String(r.platform_label || '').slice(0, 40),
        video_id: r.video_id,
        aweme_id: typeof r.aweme_id === 'string' ? r.aweme_id.slice(0, 30) : null,
        page_url: String(r.page_url || location.href).slice(0, 2000),
        title: String(r.title || '').slice(0, 120),
        author: String(r.author || '').slice(0, 80),
        metrics,
        media_url: typeof r.media_url === 'string' ? r.media_url.slice(0, 2000) : '',
        found_by: '页面数据',
      });
      if (rows.size > 100) rows.delete(rows.keys().next().value);
    }
  });
  const HOSTS = {
    'qianchuan.jinritemai.com': ['qianchuan', '巨量千川'],
    'cc.oceanengine.com': ['oceanengine', '巨量创意'],
    'compass.jinritemai.com': ['compass', '罗盘榜单'],
    'compass.jinritemai.douyin.com': ['compass', '罗盘榜单'],
    'compass.douyin.com': ['compass', '罗盘榜单'],
    'douyin.com': ['douyin', '抖音视频'],
    'www.douyin.com': ['douyin', '抖音视频'],
  };
  function domText(selectors) {
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const value = el && el.textContent ? el.textContent.replace(/\s+/g, ' ').trim() : '';
      if (value) return value.slice(0, 120);
    }
    return '';
  }
  function domMetrics() {
    const bodyText = document.body ? document.body.innerText || '' : '';
    const pick = (label) => {
      const match = bodyText.match(new RegExp(label + '\\s*\\n\\s*([^\\n]+)'));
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
  function performanceVideoId() {
    try {
      const entries = performance.getEntriesByType('resource') || [];
      for (let i = entries.length - 1; i >= 0; i--) {
        const u = new URL(entries[i].name);
        if (u.hostname.toLowerCase() !== location.hostname.toLowerCase()) continue;
        for (const key of ['video_id', 'material_id', 'aweme_id']) {
          const value = u.searchParams.get(key) || '';
          if (/^[a-zA-Z0-9_-]{1,100}$/.test(value)) return value;
        }
      }
    } catch {}
    return '';
  }
  function fallbackCandidate() {
    const def = HOSTS[location.hostname.toLowerCase()];
    if (!def) return null;
    let url;
    try {
      url = new URL(location.href);
    } catch {
      return null;
    }
    const keys =
      def[0] === 'qianchuan' || def[0] === 'compass'
        ? [
            'material_id',
            'materialId',
            'aweme_id',
            'awemeId',
            'video_id',
            'videoId',
            'modal_id',
            'modalId',
            'video_ref',
            'video_shop_id',
          ]
        : [
            'modal_id',
            'modalId',
            'aweme_id',
            'awemeId',
            'video_id',
            'videoId',
            'material_id',
            'materialId',
            'video_ref',
            'video_shop_id',
          ];
    let id = '';
    for (const key of keys) {
      const value = url.searchParams.get(key);
      if (value && /^[a-zA-Z0-9_-]{1,100}$/.test(value)) {
        id = value;
        break;
      }
    }
    if (!id) id = (url.pathname.match(/\/video\/(\d+)/) || [])[1] || '';
    if (!id) id = performanceVideoId();
    if (!id) return null;
    const existing = rows.get(id);
    const players = [...document.querySelectorAll('video')].filter(
      (v) => v.getBoundingClientRect().width > 0,
    );
    const media = existing?.media_url || (players.length === 1 ? players[0].currentSrc || players[0].src || '' : '');
    if (!media && !existing) return null;
    for (const key of [...url.searchParams.keys()]) if (!keys.includes(key)) url.searchParams.delete(key);
    url.hash = '';
    const row = {
      platform: def[0],
      platform_label: def[1],
      video_id: id,
      aweme_id: def[0] === 'douyin' ? id : null,
      page_url: url.href,
      title:
        domText(['.video-info-title', '[class*="videoName"]', 'h1']) ||
        (document.title || '').replace(/\s*[-_|]\s*抖音.*$/, '').trim().slice(0, 120),
      author: domText(['[class*="userName"]', '[class*="authorName"]']),
      metrics: def[0] === 'compass' ? domMetrics() : {},
      media_url: media.slice(0, 2000),
      found_by: '播放器',
      ...(existing || {}),
    };
    return row;
  }
  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id || message?.type !== 'CREATIVE_CAPTURE_GET') return;
    const fallback = fallbackCandidate();
    if (fallback) {
      const existing = rows.get(fallback.video_id) || {};
      const merged = { ...existing, ...fallback };
      merged.title = fallback.title || existing.title || '';
      merged.author = fallback.author || existing.author || '';
      merged.media_url = fallback.media_url || existing.media_url || '';
      merged.metrics =
        fallback.metrics && Object.keys(fallback.metrics).length
          ? fallback.metrics
          : existing.metrics || {};
      rows.set(fallback.video_id, merged);
    }
    reply({ rows: [...rows.values()], page: location.href });
  });
  window.postMessage({ type: 'CREATIVE_CAPTURE_REPLAY_V1' }, location.origin);

  // 来源页右下角的「采集到创意库」悬浮按钮（只在 whitelisted 站点注入）。
  function mountFab() {
    if (!document.body || !isSupportedPage(location.href)) return;
    if (document.getElementById('creative-capture-fab')) return;
    const btn = document.createElement('button');
    btn.id = 'creative-capture-fab';
    btn.type = 'button';
    btn.textContent = '采集到创意库';
    btn.title = '把当前页面选中的视频送进创意库';
    btn.style.cssText =
      'position:fixed;right:18px;bottom:96px;z-index:2147483646;padding:8px 12px;border-radius:999px;' +
      'background:#1f2937;color:#fff;font:600 12px/1.2 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;' +
      'border:1px solid rgba(255,255,255,.18);box-shadow:0 4px 14px rgba(0,0,0,.25);cursor:pointer;opacity:.92;';
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      chrome.runtime.sendMessage({ type: 'CREATIVE_CAPTURE_OPEN' }).catch(() => {});
    });
    document.body.appendChild(btn);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountFab, { once: true });
  } else {
    mountFab();
  }
})();
