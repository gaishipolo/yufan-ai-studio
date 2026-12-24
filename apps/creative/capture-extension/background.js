/* 扩展 service worker：采集页入口 + 「我的批次」后台领取 / 解析 / 提交 / 中转（Phase 4.4）。
 * 设备密钥只存在本机 chrome.storage.local；不读取 Cookie；批次状态以后端为准，重启后可恢复。 */
importScripts('config.js', 'upload.js');

const CFG = globalThis.CREATIVE_CAPTURE_CONFIG || {};
const API = String(CFG.apiOrigin || '').replace(/\/+$/, '') + '/api/v1';
const KEY_SLOT = 'creativeCapture.deviceKey';
const ACTIVE_SLOT = 'creativeCapture.activeBatch';
const STATUS_SLOT = 'creativeCapture.batchStatus';
let runningBatchId = '';

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function openCapture(tabId, sourceUrl) {
  const query = new URLSearchParams();
  if (Number.isInteger(tabId)) query.set('tab', String(tabId));
  if (sourceUrl) query.set('source', sourceUrl);
  const suffix = query.toString() ? '?' + query.toString() : '';
  chrome.tabs.create({ url: chrome.runtime.getURL('capture.html') + suffix });
}

async function deviceKey() {
  const got = await chrome.storage.local.get(KEY_SLOT);
  return typeof got[KEY_SLOT] === 'string' ? got[KEY_SLOT] : '';
}

async function api(path, options) {
  const opts = options || {};
  const key = await deviceKey();
  if (!key) throw new Error('请先在采集页连接设备');
  const headers = Object.assign({ Authorization: 'Bearer ' + key }, opts.headers || {});
  if (opts.body !== undefined && !(opts.body instanceof Blob)) {
    headers['Content-Type'] = 'application/json';
  }
  const res = await fetch(API + path, {
    method: opts.method || 'GET',
    credentials: 'omit',
    cache: 'no-store',
    headers,
    body: opts.body === undefined ? undefined : opts.body instanceof Blob ? opts.body : JSON.stringify(opts.body),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    const error = new Error(json.message || '请求失败 HTTP ' + res.status);
    error.status = res.status;
    throw error;
  }
  if (json.data === undefined) throw new Error('服务响应异常（HTTP ' + res.status + '）');
  return json.data;
}

async function setStatus(text) {
  await chrome.storage.local.set({ [STATUS_SLOT]: text || '' }).catch(() => {});
  try {
    await chrome.action.setBadgeText({ text: text ? '…' : '' });
    await chrome.action.setBadgeBackgroundColor({ color: '#c94a34' });
  } catch {}
}

function recordDetailUrl(claim) {
  if (claim && claim.detailUrl) return claim.detailUrl;
  const record = (claim && claim.record) || {};
  const fields = record.fields || {};
  return fields['柚柚兔素材链接（详情页链接）'] || '';
}

async function waitTabComplete(tabId, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const tab = await chrome.tabs.get(tabId);
      if (tab && tab.status === 'complete' && /^https:/.test(tab.url || '')) return;
    } catch {}
    await sleep(400);
  }
  throw new Error('详情页加载超时');
}

async function resolveDetail(videoId, detailUrl) {
  const tab = await chrome.tabs.create({ url: detailUrl, active: false });
  const tabId = tab.id;
  try {
    await waitTabComplete(tabId, 20000);
    const deadline = Date.now() + 36000;
    let lastError = '详情页脚本未就绪';
    while (Date.now() < deadline) {
      try {
        const res = await chrome.tabs.sendMessage(tabId, {
          type: 'CREATIVE_DETAIL_RESOLVE',
          id: videoId,
        });
        if (res && res.value) return res.value;
        if (res && res.error) throw new Error(res.error);
      } catch (error) {
        const text = (error && error.message) || '';
        if (!/Receiving end does not exist|Could not establish connection|message port closed/i.test(text)) {
          throw error;
        }
        lastError = text || lastError;
      }
      await sleep(600);
    }
    throw new Error(lastError || '解析详情页超时');
  } finally {
    try {
      await chrome.tabs.remove(tabId);
    } catch {}
  }
}

async function fetchMedia(url, maxBytes) {
  const res = await fetch(url, { credentials: 'omit', cache: 'no-store', redirect: 'error' });
  if (!res.ok) throw new Error('原片读取失败（' + res.status + '）');
  const type = (res.headers.get('content-type') || '').toLowerCase();
  if (!/^(video\/|application\/octet-stream)/.test(type)) throw new Error('返回的不是视频文件');
  const length = Number(res.headers.get('content-length'));
  if (Number.isFinite(length) && maxBytes && length > maxBytes) {
    throw new Error('原片超过 ' + Math.floor(maxBytes / 1024 / 1024) + 'MB 上限');
  }
  const blob = await res.blob();
  if (maxBytes && blob.size > maxBytes) {
    throw new Error('原片超过 ' + Math.floor(maxBytes / 1024 / 1024) + 'MB 上限');
  }
  if (!blob.size) throw new Error('原片为空');
  return blob;
}

async function failClaim(batchId, videoId, lease, message) {
  try {
    await api(
      '/teardown/capture/batches/' + encodeURIComponent(batchId) + '/items/' +
        encodeURIComponent(videoId) + '/fail',
      { method: 'POST', body: { lease, error: String(message || '处理失败').slice(0, 300) } },
    );
  } catch {}
}

async function processClaim(batchId, claim) {
  const videoId = claim.videoId;
  const lease = claim.lease;
  const detailUrl = recordDetailUrl(claim);
  if (!detailUrl) throw new Error('条目缺少详情页链接');
  await setStatus('正在解析详情页 ' + videoId);
  const resolved = await resolveDetail(videoId, detailUrl);
  const resolvedDetail = resolved.detail || detailUrl;
  const payload = {
    videoId: resolved.videoId || videoId,
    detailUrl: resolvedDetail,
    title: claim.title || (resolved.observation && resolved.observation.title) || '',
    originalUrl: resolved.originalUrl || '',
    backupUrl: (resolved.backup && resolved.backup.url) || '',
    duration: resolved.duration != null ? resolved.duration : null,
    durationSource: resolved.durationSource || '',
    switchClicks: resolved.switchClicks || 0,
    capturedAt: resolved.capturedAt || '',
    observation: resolved.observation || {},
    batchId,
    lease,
  };
  await setStatus('正在提交详情 ' + videoId);
  const out = await api('/teardown/youyou/items', { method: 'POST', body: payload });
  if (!out.needRelay) {
    await setStatus('');
    return;
  }
  try {
    await api(
      '/teardown/capture/batches/' + encodeURIComponent(batchId) + '/items/' +
        encodeURIComponent(videoId) + '/transfer',
      { method: 'POST', body: { lease } },
    );
  } catch {}
  const mediaUrl = resolved.originalUrl || (resolved.backup && resolved.backup.url) || '';
  if (!mediaUrl) throw new Error('没有可中转的原片地址');
  await setStatus('正在下载内网原片 ' + videoId);
  const blob = await fetchMedia(mediaUrl, out.maxBytes || 0);
  const key = await deviceKey();
  const uploaded = await globalThis.CreativeUpload.uploadBlob({
    apiOrigin: CFG.apiOrigin,
    headers: { Authorization: 'Bearer ' + key },
    blob,
    filename: (claim.title || 'youyoutou-' + videoId) + '.mp4',
    purpose: 'youyou',
    fingerprint: [videoId, resolvedDetail, mediaUrl.split('?')[0], blob.size].join(':'),
    onProgress: (p) => setStatus('正在中转上传 ' + p.uploaded + '/' + p.total + ' 块'),
  });
  const qs = new URLSearchParams({
    uploadId: uploaded.sessionId,
    batchId,
    lease,
    videoId,
    detailUrl: resolvedDetail,
    sourceVersion: resolved.originalUrl ? '原片' : '转码版',
  });
  await api(
    '/teardown/youyou/items/' + encodeURIComponent(out.itemId) + '/source?' + qs.toString(),
    { method: 'POST', body: {} },
  );
  await setStatus('');
}

async function runBatch(batchId) {
  if (!batchId || runningBatchId) return;
  runningBatchId = batchId;
  try {
    while (true) {
      const active = (await chrome.storage.local.get(ACTIVE_SLOT))[ACTIVE_SLOT];
      if (active !== batchId) break;
      let claim = null;
      try {
        claim = await api(
          '/teardown/capture/batches/' + encodeURIComponent(batchId) + '/claim',
          { method: 'POST', body: {} },
        );
      } catch (error) {
        await setStatus('领取失败：' + (error.message || '未知错误'));
        break;
      }
      if (!claim) {
        let detail = null;
        try {
          detail = await api('/teardown/capture/batches/' + encodeURIComponent(batchId));
        } catch {}
        const pending = ((detail && detail.items) || []).some(
          (item) => item.state === 'pending' && !item.itemId,
        );
        if (!(pending && detail && detail.status === 'running')) {
          const got = await chrome.storage.local.get(ACTIVE_SLOT);
          if (got[ACTIVE_SLOT] === batchId) await chrome.storage.local.remove(ACTIVE_SLOT);
          await chrome.alarms.clear('batch-tick');
          await setStatus('');
        } else {
          await setStatus('等待重试窗口…');
        }
        break;
      }
      try {
        await processClaim(batchId, claim);
      } catch (error) {
        await failClaim(batchId, claim.videoId, claim.lease, error.message || '处理失败');
        await setStatus('条目 ' + claim.videoId + ' 失败：' + (error.message || '处理失败'));
      }
    }
  } finally {
    runningBatchId = '';
  }
}

chrome.action.onClicked.addListener((tab) => {
  openCapture(tab.id, tab.url || '');
});

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message && message.type === 'CREATIVE_CAPTURE_OPEN' && sender.tab) {
    openCapture(sender.tab.id, sender.url || '');
    return;
  }
  if (message && message.type === 'CREATIVE_BATCH_RUN' && message.batchId) {
    const batchId = String(message.batchId);
    chrome.storage.local.set({ [ACTIVE_SLOT]: batchId }).then(() => {
      chrome.alarms.create('batch-tick', { periodInMinutes: 0.5 });
      void runBatch(batchId);
    });
    return;
  }
  if (message && message.type === 'CREATIVE_BATCH_STOP') {
    const batchId = message.batchId ? String(message.batchId) : '';
    chrome.storage.local.get(ACTIVE_SLOT).then(async (got) => {
      if (!batchId || got[ACTIVE_SLOT] === batchId) {
        await chrome.storage.local.remove(ACTIVE_SLOT);
        await chrome.alarms.clear('batch-tick');
        await setStatus('');
      }
    });
  }
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name !== 'batch-tick') return;
  chrome.storage.local.get(ACTIVE_SLOT).then((got) => {
    if (got[ACTIVE_SLOT]) void runBatch(got[ACTIVE_SLOT]);
  });
});

function resumeActiveBatch() {
  chrome.storage.local.get(ACTIVE_SLOT).then((got) => {
    if (got[ACTIVE_SLOT]) {
      chrome.alarms.create('batch-tick', { periodInMinutes: 0.5 });
      void runBatch(got[ACTIVE_SLOT]);
    }
  });
}

chrome.runtime.onStartup.addListener(resumeActiveBatch);
chrome.runtime.onInstalled.addListener(resumeActiveBatch);
resumeActiveBatch();
