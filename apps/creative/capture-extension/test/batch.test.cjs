/* 扩展后台批次 runner 逻辑单测（Phase 7）：用模拟 chrome / fetch / 页面 fixture 驱动。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { Blob } = require('node:buffer');

const DEVICE_KEY = 'a'.repeat(64);
const ACTIVE_SLOT = 'creativeCapture.activeBatch';
const STATUS_SLOT = 'creativeCapture.batchStatus';

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async json() {
      return data;
    },
    headers: { get: () => '' },
  };
}

function ok(data) {
  return jsonResponse({ code: 0, message: 'OK', data });
}

function makeHarness(handlers) {
  const storage = { 'creativeCapture.deviceKey': DEVICE_KEY };
  const calls = { fetch: [], tabsCreate: [], alarms: [], badge: [], messages: [], statuses: [] };
  const listeners = {};
  let tabSeq = 0;
  const chrome = {
    storage: {
      local: {
        async get(key) {
          return { [key]: storage[key] };
        },
        async set(obj) {
          if (obj && Object.prototype.hasOwnProperty.call(obj, STATUS_SLOT)) {
            calls.statuses.push(obj[STATUS_SLOT]);
          }
          Object.assign(storage, obj);
        },
        async remove(key) {
          delete storage[key];
        },
      },
    },
    action: {
      async setBadgeText(o) {
        calls.badge.push(o.text);
      },
      async setBadgeBackgroundColor() {},
      onClicked: { addListener() {} },
    },
    runtime: {
      id: 'ext',
      getURL: (p) => 'chrome-extension://ext/' + p,
      onMessage: {
        addListener(fn) {
          listeners.message = fn;
        },
      },
      onStartup: {
        addListener(fn) {
          listeners.startup = fn;
        },
      },
      onInstalled: {
        addListener(fn) {
          listeners.installed = fn;
        },
      },
    },
    alarms: {
      async create(name, info) {
        calls.alarms.push(['create', name, info]);
      },
      async clear(name) {
        calls.alarms.push(['clear', name]);
      },
      onAlarm: {
        addListener(fn) {
          listeners.alarm = fn;
        },
      },
    },
    tabs: {
      async create(opts) {
        const id = ++tabSeq;
        calls.tabsCreate.push(opts);
        return { id };
      },
      async get(id) {
        return { id, status: 'complete', url: 'https://x.douyoyo.com/videoDetails?key=1' };
      },
      async sendMessage(id, msg) {
        calls.messages.push(msg);
        return handlers.detail(msg);
      },
      async remove() {},
    },
  };
  const context = vm.createContext({
    console,
    setTimeout,
    clearTimeout,
    URL,
    URLSearchParams,
    Blob,
    chrome,
    fetch: async (url, opts = {}) => {
      calls.fetch.push({ url: String(url), opts });
      return handlers.fetch(String(url), opts || {});
    },
    importScripts: (...files) => {
      for (const f of files) {
        const full = path.join(__dirname, '..', f);
        vm.runInContext(fs.readFileSync(full, 'utf8'), context, { filename: f });
      }
    },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'background.js'), 'utf8'), context, {
    filename: 'background.js',
  });
  return { context, storage, calls, listeners };
}

async function waitFor(cond, label, timeout = 2500) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (cond()) return;
    await new Promise((resolve) => setTimeout(resolve, 15));
  }
  throw new Error('等待超时：' + label);
}

function pathOf(call) {
  return new URL(call.url).pathname;
}

test('batch 正常流程：领取 → 打开详情页解析 → 提交详情 → 结束清理', async () => {
  let claims = 1;
  let submitBody = null;
  const h = makeHarness({
    detail: () => ({
      value: {
        videoId: '777000111',
        detail: 'https://x.douyoyo.com/videoDetails?key=777000111',
        originalUrl: 'https://media.douyoyo.com/sucai/video/a.mp4',
        backup: null,
        duration: 12,
        durationSource: 'player',
        switchClicks: 1,
        capturedAt: '2026-12-24T00:00:00Z',
        observation: { title: '页面标题', fields: { 总消耗: '100' } },
      },
    }),
    fetch: (url, opts) => {
      const pathname = new URL(url).pathname;
      if (pathname.endsWith('/claim')) {
        if (claims-- > 0) {
          return ok({
            batchId: 'b1',
            videoId: '777000111',
            title: '批次视频',
            lease: 'lease-1',
            record: { fields: { '柚柚兔素材链接（详情页链接）': 'https://x.douyoyo.com/videoDetails?key=777000111' } },
          });
        }
        return ok(null);
      }
      if (pathname.endsWith('/teardown/youyou/items') && opts.method === 'POST') {
        submitBody = JSON.parse(opts.body);
        return ok({ itemId: 'it1', needRelay: false });
      }
      if (pathname.endsWith('/capture/batches/b1') && opts.method === 'GET') {
        return ok({ id: 'b1', status: 'completed', items: [] });
      }
      return jsonResponse({ code: 0, message: 'OK', data: null }, 404);
    },
  });
  h.listeners.message({ type: 'CREATIVE_BATCH_RUN', batchId: 'b1' }, {});
  await waitFor(() => h.storage[ACTIVE_SLOT] === undefined && submitBody !== null, 'batch run end');

  assert.equal(h.calls.tabsCreate.length, 1);
  assert.equal(
    h.calls.tabsCreate[0].url,
    'https://x.douyoyo.com/videoDetails?key=777000111',
  );
  assert.equal(submitBody.videoId, '777000111');
  assert.equal(submitBody.batchId, 'b1');
  assert.equal(submitBody.lease, 'lease-1');
  assert.equal(submitBody.originalUrl, 'https://media.douyoyo.com/sucai/video/a.mp4');
  assert.equal(submitBody.observation.fields['总消耗'], '100');
  const paths = h.calls.fetch.map(pathOf);
  assert.equal(paths.some((p) => p.endsWith('/fail')), false);
  assert.ok(h.calls.alarms.some((a) => a[0] === 'create' && a[1] === 'batch-tick'));
  assert.ok(h.calls.alarms.some((a) => a[0] === 'clear' && a[1] === 'batch-tick'));
});

test('batch 中转流程：needRelay → transfer → 下载原片 → 分块上传 → 回传 source', async () => {
  let claims = 1;
  let uploaded = null;
  let sourceUrl = '';
  let transferCalled = false;
  const h = makeHarness({
    detail: () => ({
      value: {
        videoId: '777000222',
        detail: 'https://x.douyoyo.com/videoDetails?key=777000222',
        originalUrl: 'https://media.douyoyo.com/sucai/video/b.mp4',
        backup: null,
        duration: 8,
        durationSource: 'player',
        switchClicks: 0,
        capturedAt: 'now',
        observation: {},
      },
    }),
    fetch: (url, opts) => {
      const pathname = new URL(url).pathname;
      if (pathname.endsWith('/claim')) {
        if (claims-- > 0) {
          return ok({
            batchId: 'b2',
            videoId: '777000222',
            title: '内网原片',
            lease: 'lease-2',
            detailUrl: 'https://x.douyoyo.com/videoDetails?key=777000222',
          });
        }
        return ok(null);
      }
      if (pathname.endsWith('/teardown/youyou/items') && opts.method === 'POST') {
        return ok({ itemId: 'it2', needRelay: true, maxBytes: 1024 * 1024 });
      }
      if (pathname.endsWith('/transfer')) {
        transferCalled = true;
        return ok({ videoId: '777000222', state: 'claimed' });
      }
      if (url === 'https://media.douyoyo.com/sucai/video/b.mp4') {
        return {
          ok: true,
          status: 200,
          headers: { get: (name) => (name === 'content-type' ? 'video/mp4' : '5') },
          async blob() {
            return new Blob(['video'], { type: 'video/mp4' });
          },
        };
      }
      if (pathname.includes('/youyou/items/it2/source')) {
        sourceUrl = url;
        return ok({ itemId: 'it2', queued: true });
      }
      if (pathname.endsWith('/capture/batches/b2') && opts.method === 'GET') {
        return ok({ id: 'b2', status: 'completed', items: [] });
      }
      return jsonResponse({ code: 0, message: 'OK', data: null }, 404);
    },
  });
  h.context.CreativeUpload = {
    uploadBlob: async (opts) => {
      uploaded = opts;
      return { sessionId: 'sid-x', mode: 'relay' };
    },
  };
  h.listeners.message({ type: 'CREATIVE_BATCH_RUN', batchId: 'b2' }, {});
  await waitFor(() => sourceUrl !== '', 'relay source posted');
  await waitFor(() => h.storage[ACTIVE_SLOT] === undefined, 'batch end');

  assert.equal(transferCalled, true);
  assert.ok(uploaded);
  assert.equal(uploaded.purpose, 'youyou');
  assert.equal(uploaded.headers.Authorization, 'Bearer ' + DEVICE_KEY);
  assert.equal(uploaded.blob.size, 5);
  assert.equal(uploaded.fingerprint, '777000222:https://x.douyoyo.com/videoDetails?key=777000222:https://media.douyoyo.com/sucai/video/b.mp4:5');
  const qs = new URL(sourceUrl).searchParams;
  assert.equal(qs.get('uploadId'), 'sid-x');
  assert.equal(qs.get('batchId'), 'b2');
  assert.equal(qs.get('lease'), 'lease-2');
  assert.equal(qs.get('videoId'), '777000222');
  assert.equal(qs.get('sourceVersion'), '原片');
  const mediaCall = h.calls.fetch.find((c) => c.url.includes('/sucai/video/b.mp4'));
  assert.ok(mediaCall);
  assert.equal(mediaCall.opts.credentials, 'omit');
  assert.equal(mediaCall.opts.redirect, 'error');
});

test('batch 失败回报：详情页 ID 不一致 → 调用 fail 接口并带错误信息', async () => {
  let claims = 1;
  let failBody = null;
  let failPath = '';
  const h = makeHarness({
    detail: () => ({ error: '页面 ID 999 与目标 777000333 不一致。' }),
    fetch: (url, opts) => {
      const pathname = new URL(url).pathname;
      if (pathname.endsWith('/claim')) {
        if (claims-- > 0) {
          return ok({
            batchId: 'b3',
            videoId: '777000333',
            title: '失败条目',
            lease: 'lease-3',
            detailUrl: 'https://x.douyoyo.com/videoDetails?key=777000333',
          });
        }
        return ok(null);
      }
      if (pathname.endsWith('/fail')) {
        failPath = pathname;
        failBody = JSON.parse(opts.body);
        return ok({ videoId: '777000333', state: 'pending', attempts: 1 });
      }
      if (pathname.endsWith('/capture/batches/b3') && opts.method === 'GET') {
        return ok({ id: 'b3', status: 'paused', items: [{ state: 'pending', itemId: '' }] });
      }
      return jsonResponse({ code: 0, message: 'OK', data: null }, 404);
    },
  });
  h.listeners.message({ type: 'CREATIVE_BATCH_RUN', batchId: 'b3' }, {});
  await waitFor(() => failBody !== null, 'fail callback');
  await waitFor(() => h.storage[ACTIVE_SLOT] === undefined, 'batch end');

  assert.ok(failPath.endsWith('/capture/batches/b3/items/777000333/fail'));
  assert.equal(failBody.lease, 'lease-3');
  assert.match(failBody.error, /不一致/);
  assert.equal(h.calls.fetch.some((c) => pathOf(c).endsWith('/teardown/youyou/items')), false);
  assert.ok(h.calls.statuses.some((t) => /失败/.test(t || '')));
});

test('batch 重启恢复：onStartup 时重新拉起未结束批次与定时提醒', async () => {
  let claimCalled = false;
  const h = makeHarness({
    detail: () => ({ value: {} }),
    fetch: (url, opts) => {
      const pathname = new URL(url).pathname;
      if (pathname.endsWith('/claim')) {
        claimCalled = true;
        return ok(null);
      }
      if (pathname.endsWith('/capture/batches/b4') && opts.method === 'GET') {
        return ok({ id: 'b4', status: 'completed', items: [] });
      }
      return jsonResponse({ code: 0, message: 'OK', data: null }, 404);
    },
  });
  h.storage[ACTIVE_SLOT] = 'b4';
  h.listeners.startup();
  await waitFor(() => claimCalled, 'resumed claim');
  await waitFor(() => h.storage[ACTIVE_SLOT] === undefined, 'resume end');
  assert.ok(h.calls.alarms.some((a) => a[0] === 'create' && a[1] === 'batch-tick'));
});
