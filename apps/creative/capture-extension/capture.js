(() => {
  'use strict';
  const CFG = globalThis.CREATIVE_CAPTURE_CONFIG || {};
  const API = String(CFG.apiOrigin || '').replace(/\/+$/, '') + '/api/v1';
  const WEB = String(CFG.webOrigin || CFG.apiOrigin || '').replace(/\/+$/, '');
  const core = globalThis.CreativeCaptureCore;
  const $ = (id) => document.getElementById(id);
  const query = new URLSearchParams(location.search);
  const sourceTabId = Number(query.get('tab') || '');
  const initialSourceUrl = query.get('source') || '';
  const KEY_SLOT = 'creativeCapture.deviceKey';
  const DEFAULT_LIMITS = {
    maxUploadMb: 200,
    maxUploadBytes: 200 * 1024 * 1024,
    youyouMaxOriginalMb: 200,
    youyouMaxBytes: 200 * 1024 * 1024,
    youyouMaxDurationSec: 180,
  };
  const state = {
    key: '',
    approved: false,
    status: '',
    candidates: [],
    selected: null,
    busy: false,
    pollTimer: null,
    optionsLoaded: false,
    sourcePage: '',
    limits: Object.assign({}, DEFAULT_LIMITS),
  };

  function randomHex(bytes) {
    return Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) =>
      b.toString(16).padStart(2, '0'),
    ).join('');
  }

  async function sha256Hex(text) {
    const buffer = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return Array.from(new Uint8Array(buffer), (b) => b.toString(16).padStart(2, '0')).join('');
  }

  async function ensureKey() {
    if (state.key) return state.key;
    const got = await chrome.storage.local.get(KEY_SLOT);
    let key = got[KEY_SLOT];
    if (typeof key !== 'string' || !/^[a-f0-9]{64}$/.test(key)) {
      key = randomHex(32);
      await chrome.storage.local.set({ [KEY_SLOT]: key });
    }
    state.key = key;
    return key;
  }

  async function resetKey() {
    const key = randomHex(32);
    await chrome.storage.local.set({ [KEY_SLOT]: key });
    state.key = key;
    state.approved = false;
    state.status = '';
    state.optionsLoaded = false;
    const product = $('product-select');
    if (product) {
      product.replaceChildren();
      const none = document.createElement('option');
      none.value = '';
      none.textContent = '未标产品';
      product.appendChild(none);
    }
  }

  async function api(path, options) {
    const opts = options || {};
    const key = await ensureKey();
    const isBlob = typeof Blob !== 'undefined' && opts.body instanceof Blob;
    const headers = Object.assign(
      { Authorization: 'Bearer ' + key },
      opts.body !== undefined && !isBlob ? { 'Content-Type': 'application/json' } : {},
      opts.headers || {},
    );
    const res = await fetch(API + path, {
      method: opts.method || 'GET',
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      headers,
      body: opts.body === undefined ? undefined : isBlob ? opts.body : JSON.stringify(opts.body),
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detailText =
        typeof json.detail === 'string'
          ? json.detail
          : Array.isArray(json.detail)
            ? json.detail.map((item) => item && item.msg).filter(Boolean).join('；')
            : '';
      const message = json.message || detailText || '请求失败 HTTP ' + res.status;
      const error = new Error(message);
      error.status = res.status;
      throw error;
    }
    if (json.data === undefined) throw new Error('服务响应异常（HTTP ' + res.status + '）');
    return json.data;
  }

  function setConnection(text, tone) {
    const el = $('connection');
    el.textContent = text;
    el.className = 'status' + (tone ? ' ' + tone : '');
  }

  function setProgress(text) {
    $('progress').textContent = text || '';
  }

  function detectBrowserName() {
    const ua = navigator.userAgent || '';
    if (/Edg\//.test(ua)) return 'Microsoft Edge';
    if (/Chrome\//.test(ua)) return 'Google Chrome';
    return 'Chromium 浏览器';
  }

  function openTab(url) {
    chrome.tabs.create({ url }).catch(() => {});
  }

  function updateCollectButton() {
    const btn = $('collect-btn');
    btn.disabled = state.busy || !state.approved || !state.selected;
    btn.textContent = state.busy ? '采集中…' : '采集到创意库';
  }

  function showResult(message, item, warn) {
    const box = $('result');
    box.hidden = false;
    box.className = 'result' + (warn ? ' warn' : '');
    box.textContent = message;
    if (item && item.id) {
      const link = document.createElement('a');
      link.href = WEB + '/teardown/items/' + encodeURIComponent(item.id);
      link.target = '_blank';
      link.rel = 'noreferrer';
      link.textContent = '在创意库查看';
      box.appendChild(link);
    }
  }

  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function startPolling() {
    stopPolling();
    let tries = 0;
    state.pollTimer = setInterval(async () => {
      tries += 1;
      await refreshStatus();
      if (state.approved || state.status === 'revoked' || state.status === 'expired' || tries > 330) {
        stopPolling();
      }
    }, 2000);
  }

  async function refreshStatus() {
    try {
      const me = await api('/teardown/capture/me');
      state.status = me.status || '';
      if (me.status === 'approved') {
        state.approved = true;
        const owner = me.ownerName ? '（' + me.ownerName + '）' : '';
        setConnection('已连接：' + (me.name || '采集设备') + owner, 'ok');
        $('connect-btn').hidden = true;
        $('reset-btn').hidden = false;
        await loadOptions();
      } else if (me.status === 'pending' || me.status === 'expired') {
        state.approved = false;
        setConnection(
          me.status === 'pending' ? '等待在创意库页面允许这台设备…' : '配对申请已过期，请重新连接',
          'warn',
        );
        $('connect-btn').hidden = false;
        $('reset-btn').hidden = false;
      } else {
        state.approved = false;
        setConnection('设备已被撤销或拒绝，请重置设备后重新连接', 'warn');
        $('connect-btn').hidden = false;
        $('reset-btn').hidden = false;
      }
    } catch (error) {
      state.approved = false;
      if (error.status === 401) {
        state.status = 'unregistered';
        setConnection('尚未连接设备，点「连接设备」后在创意库页面允许', '');
        $('connect-btn').hidden = false;
        $('reset-btn').hidden = true;
      } else {
        setConnection(error.message || '连接检查失败', 'warn');
      }
    }
    updateCollectButton();
  }

  async function connectDevice() {
    try {
      const key = await ensureKey();
      const fingerprint = await sha256Hex(key);
      const req = await api('/teardown/capture/devices/requests', {
        method: 'POST',
        body: {
          fingerprint,
          name: detectBrowserName(),
          browser: (navigator.userAgent || '').slice(0, 120),
        },
      });
      openTab(WEB + '/teardown/library?captureRequest=' + encodeURIComponent(req.requestId));
      setConnection('等待在创意库打开的页面里允许这台设备…', '');
      state.status = 'pending';
      state.approved = false;
      startPolling();
      updateCollectButton();
    } catch (error) {
      setConnection(error.message || '发起配对申请失败', 'warn');
      if (error.status === 409) $('reset-btn').hidden = false;
    }
  }

  async function resetDevice() {
    if (!window.confirm('重置设备会生成新的设备标识，需要重新在创意库允许。继续？')) return;
    stopPolling();
    await resetKey();
    $('result').hidden = true;
    setProgress('');
    await refreshStatus();
  }

  async function loadOptions() {
    if (state.optionsLoaded) return;
    try {
      const data = await api('/teardown/capture/options');
      state.limits = Object.assign({}, DEFAULT_LIMITS, data.limits || {});
      const product = $('product-select');
      for (const p of data.products || []) {
        if (![...product.options].some((o) => o.value === p.id)) {
          const opt = document.createElement('option');
          opt.value = p.id;
          opt.textContent = p.name;
          product.appendChild(opt);
        }
      }
      const owner = $('owner-select');
      const current = owner.value;
      owner.replaceChildren();
      const none = document.createElement('option');
      none.value = '';
      none.textContent = '未归类';
      owner.appendChild(none);
      const self = document.createElement('option');
      self.value = 'self';
      self.textContent = '我方';
      owner.appendChild(self);
      for (const c of data.competitors || []) {
        const opt = document.createElement('option');
        opt.value = c.id;
        opt.textContent = '竞品 · ' + c.name;
        owner.appendChild(opt);
      }
      owner.value = [...owner.options].some((o) => o.value === current) ? current : '';
      state.optionsLoaded = true;
    } catch (error) {
      if (error.status === 401) return;
    }
  }

  function buildMetricInputs() {
    const wrap = $('metrics');
    for (const [key, label] of Object.entries(core.labels || {})) {
      const item = document.createElement('label');
      item.className = 'metric';
      const span = document.createElement('span');
      span.textContent = label;
      const input = document.createElement('input');
      input.maxLength = 80;
      input.dataset.key = key;
      input.placeholder = '未提供';
      item.appendChild(span);
      item.appendChild(input);
      wrap.appendChild(item);
    }
  }

  function fillMetrics(metrics) {
    const values = metrics || {};
    for (const input of $('metrics').querySelectorAll('input[data-key]')) {
      input.value = values[input.dataset.key] || '';
    }
  }

  function selectCandidate(row) {
    state.selected = row || null;
    $('title-input').value = row ? row.title || '' : '';
    fillMetrics(row ? row.metrics : {});
    renderCandidates();
    updateCollectButton();
  }

  function renderCandidates() {
    const wrap = $('candidates');
    wrap.replaceChildren();
    const page = state.sourcePage || initialSourceUrl;
    $('source-info').textContent = page ? '来源页：' + page : '';
    if (!state.candidates.length) {
      const empty = document.createElement('div');
      empty.className = 'empty';
      empty.textContent = '还没有识别到视频。请先打开抖音视频页或罗盘/千川/巨量创意的素材详情并播放，刷新来源页后再点「重新读取」。';
      wrap.appendChild(empty);
      return;
    }
    for (const row of state.candidates) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'candidate' + (state.selected && state.selected.video_id === row.video_id ? ' selected' : '');
      const title = document.createElement('div');
      title.className = 'c-title';
      title.textContent = row.title || row.platform_label + '视频 ' + row.video_id;
      const meta = document.createElement('div');
      meta.className = 'c-meta';
      const mediaText = core.mediaURL(row.media_url || '') ? '有视频地址' : '无视频地址（入库后待补片）';
      meta.textContent = row.platform_label + ' · ' + row.video_id + ' · ' + mediaText;
      btn.appendChild(title);
      btn.appendChild(meta);
      btn.addEventListener('click', () => selectCandidate(row));
      wrap.appendChild(btn);
    }
  }

  async function loadCandidates() {
    state.candidates = [];
    state.selected = null;
    renderCandidates();
    updateCollectButton();
    if (!Number.isInteger(sourceTabId) || sourceTabId <= 0) {
      $('source-info').textContent = '请先在支持的视频页面点击页面浮钮「采集到创意库」或插件图标。';
      return;
    }
    try {
      const res = await chrome.tabs.sendMessage(sourceTabId, { type: 'CREATIVE_CAPTURE_GET' });
      state.sourcePage = (res && res.page) || initialSourceUrl;
      const rows = res && Array.isArray(res.rows) ? res.rows : [];
      state.candidates = rows.filter(
        (row) => row && row.video_id && core.platform(row.page_url || state.sourcePage),
      );
    } catch {
      $('source-info').textContent = '没有连到来源页面（页面可能已关闭或需要刷新）。请回到来源页刷新后再点「重新读取」。';
      return;
    }
    if (state.candidates.length) {
      const wanted = core.pageId(state.sourcePage || initialSourceUrl || '');
      const match = state.candidates.find((c) => c.video_id === wanted || c.aweme_id === wanted);
      selectCandidate(match || state.candidates[0]);
    } else {
      renderCandidates();
    }
  }

  function mbText(bytes) {
    return String(Math.max(1, Math.round(bytes / 1024 / 1024)));
  }

  async function downloadMedia(url, maxBytes) {
    const limit = maxBytes || state.limits.maxUploadBytes;
    const res = await fetch(url, {
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
      signal: AbortSignal.timeout(180000),
    });
    if (!res.ok) throw new Error('视频读取失败（' + res.status + '），请回原页重新播放后重试');
    const contentType = (res.headers.get('content-type') || '').toLowerCase();
    if (!/^(video\/|application\/octet-stream)/.test(contentType)) {
      throw new Error('返回的不是视频文件，请回原页重新播放后重试');
    }
    const length = Number(res.headers.get('content-length'));
    if (Number.isFinite(length) && length > limit) throw new Error('视频超过 ' + mbText(limit) + 'MB 上限');
    const reader = res.body.getReader();
    const chunks = [];
    let total = 0;
    let lastShown = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        total += value.length;
        if (total > limit) {
          await reader.cancel();
          throw new Error('视频超过 ' + mbText(limit) + 'MB 上限');
        }
        chunks.push(value);
        if (total - lastShown > 2 * 1024 * 1024) {
          lastShown = total;
          setProgress('正在读取视频… ' + (total / 1024 / 1024).toFixed(1) + ' MB');
        }
      }
    } finally {
      reader.releaseLock();
    }
    if (!total) throw new Error('视频为空');
    return new Blob(chunks, { type: contentType.startsWith('video/') ? contentType : 'video/mp4' });
  }

  async function uploadBlobChunked(blob, filename, purpose, fingerprint) {
    const key = await ensureKey();
    return globalThis.CreativeUpload.uploadBlob({
      apiOrigin: CFG.apiOrigin,
      headers: { Authorization: 'Bearer ' + key },
      blob,
      filename,
      purpose,
      fingerprint,
      onProgress: (p) => setProgress('正在上传视频… ' + p.uploaded + '/' + p.total + ' 块'),
    });
  }

  async function collectYouyou(cand, title) {
    const detailUrl = cand.page_url || state.sourcePage || initialSourceUrl;
    const originalUrl = core.mediaURL(cand.original_url || cand.media_url || '');
    const backupUrl = core.mediaURL(cand.backup_url || '');
    if (!originalUrl && !backupUrl) {
      throw new Error('详情页还没确认原片地址，请播放原片后重新读取');
    }
    const ownerValue = $('owner-select').value;
    setProgress('正在提交详情…');
    const out = await api('/teardown/youyou/items', {
      method: 'POST',
      body: {
        videoId: cand.video_id,
        detailUrl,
        title: (title || cand.title || '柚柚兔 ' + cand.video_id).slice(0, 120),
        author: (cand.author || '').slice(0, 80),
        originalUrl,
        backupUrl,
        duration: cand.duration != null ? Number(cand.duration) : null,
        durationSource: cand.duration_source || '',
        switchClicks: 0,
        capturedAt: cand.captured_at || new Date().toISOString(),
        observation: cand.observation || {},
        productId: $('product-select').value || '',
        ownershipKind: ownerValue === 'self' ? 'self' : ownerValue ? 'competitor' : '',
        competitorId: ownerValue && ownerValue !== 'self' ? ownerValue : '',
      },
    });
    if (out.needRelay) {
      setProgress('正在读取内网原片…');
      const blob = await downloadMedia(originalUrl || backupUrl, state.limits.youyouMaxBytes);
      setProgress('正在中转上传…');
      const up = await uploadBlobChunked(
        blob,
        ((title || 'youyoutou-' + cand.video_id).slice(0, 80)) + '.mp4',
        'youyou',
        [cand.video_id, detailUrl, dataIdentity(originalUrl || backupUrl), blob.size].join(':'),
      );
      const qs = new URLSearchParams({
        uploadId: up.sessionId,
        batchId: out.batchId,
        videoId: cand.video_id,
        detailUrl,
        sourceVersion: originalUrl ? '原片' : '转码版',
      });
      setProgress('正在入库…');
      await api(
        '/teardown/youyou/items/' + encodeURIComponent(out.itemId) + '/source?' + qs.toString(),
        { method: 'POST', body: {} },
      );
      setProgress('');
      showResult('单条采集成功（扩展中转入库），已进入批次拆解队列。', { id: out.itemId }, false);
      return;
    }
    setProgress('');
    showResult('已提交服务端下载原片并进入批次队列：' + (out.message || ''), { id: out.itemId }, false);
  }

  function dataIdentity(url) {
    try {
      const u = new URL(url);
      return u.hostname + u.pathname;
    } catch {
      return '';
    }
  }

  async function collect() {
    if (state.busy) return;
    const cand = state.selected;
    if (!cand) {
      setProgress('请先选择一条候选视频');
      return;
    }
    if (!state.approved) {
      setProgress('请先连接设备并在创意库页面允许');
      return;
    }
    const title =
      $('title-input').value.trim() ||
      cand.title ||
      (cand.platform_label || '视频') + ' ' + cand.video_id;
    if (cand.platform === 'youyou') {
      state.busy = true;
      $('result').hidden = true;
      updateCollectButton();
      try {
        await collectYouyou(cand, title);
      } catch (error) {
        setProgress(error.message || '柚柚兔单条采集失败');
        if (error.status === 401) await refreshStatus();
      } finally {
        state.busy = false;
        updateCollectButton();
      }
      return;
    }
    const metrics = {};
    for (const input of $('metrics').querySelectorAll('input[data-key]')) {
      const value = input.value.trim();
      if (value) metrics[input.dataset.key] = value.slice(0, 80);
    }
    const ownerValue = $('owner-select').value;
    const payload = {
      platform: cand.platform,
      videoId: cand.video_id,
      awemeId: cand.aweme_id || null,
      pageUrl: cand.page_url,
      title: title.slice(0, 120),
      author: (cand.author || '').slice(0, 80),
      metrics,
      productId: $('product-select').value || null,
      ownershipKind: ownerValue === 'self' ? 'self' : ownerValue ? 'competitor' : '',
      competitorId: ownerValue && ownerValue !== 'self' ? ownerValue : null,
    };
    state.busy = true;
    $('result').hidden = true;
    updateCollectButton();
    try {
      setProgress('正在登记条目…');
      const item = await api('/teardown/capture/items', { method: 'POST', body: payload });
      if (item.importStatus === 'ready') {
        setProgress('');
        showResult('已采集过，创意库已有这条视频。', item, false);
        return;
      }
      const mediaUrl = core.mediaURL(cand.media_url || '');
      if (!mediaUrl) {
        setProgress('');
        showResult('已登记为待补片：当前页面没有可直接读取的视频地址，请在创意库上传视频补片。', item, true);
        return;
      }
      setProgress('正在读取视频…');
      let blob;
      try {
        blob = await downloadMedia(mediaUrl);
      } catch (error) {
        setProgress('');
        showResult('已登记为待补片：' + (error.message || '读取视频失败') + '。可在创意库上传视频补片。', item, true);
        return;
      }
      setProgress('正在上传视频…');
      let uploaded;
      try {
        const up = await uploadBlobChunked(
          blob,
          (title || 'capture').slice(0, 80) + '.mp4',
          'capture',
          [cand.video_id, blob.size, dataIdentity(mediaUrl)].join(':'),
        );
        uploaded = await api(
          '/teardown/capture/items/' + encodeURIComponent(item.id) + '/source?uploadId=' +
            encodeURIComponent(up.sessionId),
          { method: 'POST' },
        );
      } catch (error) {
        setProgress('');
        showResult('视频已登记但上传失败：' + (error.message || '上传失败') + '。可在创意库上传视频补片。', item, true);
        return;
      }
      setProgress('');
      showResult('采集成功，已进入创意库（待拆解）。', uploaded, false);
    } catch (error) {
      setProgress(error.message || '采集失败');
      if (error.status === 401) await refreshStatus();
    } finally {
      state.busy = false;
      updateCollectButton();
    }
  }

  async function init() {
    $('open-library').href = WEB + '/teardown/library';
    $('connect-btn').addEventListener('click', connectDevice);
    $('reset-btn').addEventListener('click', resetDevice);
    $('refresh-btn').addEventListener('click', loadCandidates);
    $('collect-btn').addEventListener('click', collect);
    const linkBtn = $('youyou-link-btn');
    if (linkBtn) {
      linkBtn.addEventListener('click', async () => {
        const input = $('youyou-link');
        const box = $('youyou-link-result');
        const url = input ? input.value.trim() : '';
        box.hidden = false;
        if (!url) {
          box.className = 'result warn';
          box.textContent = '请粘贴柚柚兔详情链接';
          return;
        }
        try {
          const detail = await api('/teardown/youyou/links', {
            method: 'POST',
            body: { detailUrl: url },
          });
          box.className = 'result';
          box.textContent = '已建单条批次：' + (detail.name || detail.id) + '，请到「我的批次」点开始。';
          const link = document.createElement('a');
          link.href = 'batches.html?batch=' + encodeURIComponent(detail.id);
          link.textContent = '打开我的批次';
          box.appendChild(link);
          input.value = '';
        } catch (error) {
          box.className = 'result warn';
          box.textContent = error.message || '建批失败';
        }
      });
    }
    buildMetricInputs();
    await refreshStatus();
    await loadCandidates();
  }

  document.addEventListener('DOMContentLoaded', init);
})();
