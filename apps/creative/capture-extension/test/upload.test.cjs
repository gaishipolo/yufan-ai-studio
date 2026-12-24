const test = require('node:test');
const assert = require('node:assert/strict');
require('../upload.js');

function makeFetch(handlers) {
  const calls = [];
  const fetchStub = async (url, options) => {
    const body = options && options.body;
    const text = typeof body === 'string' ? body : '';
    const method = (options && options.method) || 'GET';
    calls.push({ url: String(url), method, body: text });
    for (const [match, handler] of handlers) {
      if (String(url).includes(match)) return handler({ url: String(url), method, text, options });
    }
    throw new Error('unexpected fetch ' + url);
  };
  return { fetchStub, calls };
}

function jsonResponse(data, status) {
  return {
    ok: status === undefined || status < 400,
    status: status || 200,
    async json() {
      return { code: 0, data };
    },
    headers: { get: () => '' },
  };
}

test('分块上传 relay：逐块 PUT 后 complete', async () => {
  const { fetchStub, calls } = makeFetch([
    ['/uploads/multipart/start', () => jsonResponse({ sessionId: 's1', mode: 'relay', partSize: 4, totalParts: 2, parts: [] }, 201)],
    ['/parts/1', () => jsonResponse({ partNumber: 1, etag: '"a"', size: 4 })],
    ['/parts/2', () => jsonResponse({ partNumber: 2, etag: '"b"', size: 2 })],
    ['/complete', () => jsonResponse({ sessionId: 's1', state: 'completed' })],
  ]);
  globalThis.fetch = fetchStub;
  const blob = new Blob(['abcdef']);
  const result = await globalThis.CreativeUpload.uploadBlob({
    apiOrigin: 'http://localhost:8080',
    headers: { Authorization: 'Bearer k' },
    blob,
    filename: 'a.mp4',
    purpose: 'capture',
  });
  assert.equal(result.sessionId, 's1');
  assert.equal(result.state, 'completed');
  const completeCall = calls.find((c) => c.url.includes('/complete'));
  const body = JSON.parse(completeCall.body);
  assert.deepEqual(body.parts, [
    { partNumber: 1, etag: '"a"', size: 4 },
    { partNumber: 2, etag: '"b"', size: 2 },
  ]);
});

test('分块上传 direct 失败自动 fallback 到 relay', async () => {
  const { fetchStub, calls } = makeFetch([
    ['/uploads/multipart/start', () => jsonResponse({ sessionId: 's2', mode: 'direct', partSize: 4, totalParts: 1, parts: [] }, 201)],
    ['/part-urls', () => jsonResponse({ sessionId: 's2', urls: [{ partNumber: 1, url: 'https://bucket/direct-part', uploaded: false }] })],
    ['/fallback', () => jsonResponse({ sessionId: 's2', mode: 'relay', partSize: 4, totalParts: 1, resumed: true })],
    ['/parts/1', () => jsonResponse({ partNumber: 1, etag: '"r"', size: 6 })],
    ['/complete', () => jsonResponse({ sessionId: 's2', state: 'completed' })],
  ]);
  const rawFetch = fetchStub;
  globalThis.fetch = async (url, options) => {
    if (String(url) === 'https://bucket/direct-part') {
      calls.push({ url: String(url), method: 'PUT' });
      throw new TypeError('Failed to fetch');
    }
    return rawFetch(url, options);
  };
  const blob = new Blob(['abcdef']);
  const result = await globalThis.CreativeUpload.uploadBlob({
    apiOrigin: 'http://localhost:8080',
    headers: { Authorization: 'Bearer k' },
    blob,
    filename: 'b.mp4',
    purpose: 'youyou',
  });
  assert.equal(result.state, 'completed');
  assert.ok(calls.some((c) => c.url.includes('/fallback')));
  assert.ok(calls.some((c) => c.url.includes('/parts/1')));
});
