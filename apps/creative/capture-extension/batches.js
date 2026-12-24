/* 「我的批次」页（Phase 4.4）：批次列表、Excel 导入、单条链接建批、开始/暂停/重试/换规则重拆/导出/详情。 */
(() => {
  'use strict';
  const CFG = globalThis.CREATIVE_CAPTURE_CONFIG || {};
  const API = String(CFG.apiOrigin || '').replace(/\/+$/, '') + '/api/v1';
  const WEB = String(CFG.webOrigin || CFG.apiOrigin || '').replace(/\/+$/, '');
  const KEY_SLOT = 'creativeCapture.deviceKey';
  const STATUS_SLOT = 'creativeCapture.batchStatus';
  const $ = (id) => document.getElementById(id);
  const SOURCE_LABELS = { excel: 'Excel 导入', yyt: '柚柚兔接口', detail: '柚柚兔详情', rerun: '换规则重拆', creative: '创意库', page: '页面采集' };
  const STATE_LABELS = { pending: '待开始', running: '进行中', paused: '已暂停', completed: '已完成', partial_failed: '部分失败', imported: '待开始' };
  const ITEM_LABELS = { pending: '待处理', claimed: '领取中', queued: '已入队', reused: '已复用', failed: '失败', completed: '已完成' };
  const state = { key: '', approved: false, batches: [], templates: [], detailId: '', busy: false, poll: null };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function randomHex(bytes) {
    return Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) => b.toString(16).padStart(2, '0')).join('');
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

  async function api(path, options) {
    const opts = options || {};
    const key = await ensureKey();
    const raw = typeof Blob !== 'undefined' && (opts.body instanceof Blob || opts.body instanceof ArrayBuffer);
    const headers = Object.assign({ Authorization: 'Bearer ' + key }, opts.headers || {});
    if (opts.body !== undefined && !raw) headers['Content-Type'] = 'application/json';
    const res = await fetch(API + path, {
      method: opts.method || 'GET',
      credentials: 'omit',
      cache: 'no-store',
      headers,
      body: opts.body === undefined ? undefined : raw ? opts.body : JSON.stringify(opts.body),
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

  function showImportResult(message, tone) {
    const box = $('import-result');
    box.hidden = false;
    box.className = 'result' + (tone === 'warn' ? ' warn' : '');
    box.textContent = message;
  }

  function statusText(text) {
    $('batch-status').textContent = text || '';
  }

  async function refreshStatus() {
    try {
      const me = await api('/teardown/capture/me');
      if (me.status === 'approved') {
        state.approved = true;
        const owner = me.ownerName ? '（' + me.ownerName + '）' : '';
        $('connection').textContent = '已连接：' + (me.name || '采集设备') + owner;
        $('connection').className = 'status ok';
        await Promise.all([loadTemplates(), loadBatches()]);
      } else {
        state.approved = false;
        $('connection').textContent = '设备未授权：请先到「单条采集」页点「连接设备」并在创意库允许';
        $('connection').className = 'status warn';
      }
    } catch (error) {
      state.approved = false;
      $('connection').textContent = error.status === 401 ? '尚未连接设备，请先到「单条采集」页点「连接设备」' : (error.message || '连接检查失败');
      $('connection').className = 'status warn';
    }
  }

  async function loadTemplates() {
    try {
      const data = await api('/teardown/capture/templates');
      state.templates = data.items || [];
    } catch {}
  }

  async function loadBatches() {
    if (!state.approved) return;
    try {
      const rows = await api('/teardown/capture/batches');
      state.batches = Array.isArray(rows) ? rows : [];
      renderBatches();
    } catch (error) {
      statusText('批次列表加载失败：' + (error.message || ''));
    }
  }

  async function runAction(button, fn) {
    if (button) button.disabled = true;
    try {
      await fn();
    } catch (error) {
      showImportResult(error.message || '操作失败', 'warn');
      statusText(error.message || '操作失败');
    } finally {
      if (button) button.disabled = false;
    }
  }

  function actionButton(label, handler, variant) {
    const btn = el('button', 'btn small ' + (variant || ''), label);
    btn.type = 'button';
    btn.addEventListener('click', () => runAction(btn, handler));
    return btn;
  }

  function templateSelect() {
    const select = el('select');
    select.setAttribute('aria-label', '重拆使用的拆解模板');
    const opts = state.templates.length ? state.templates : [{ id: '', name: '默认规则' }];
    for (const tpl of opts) {
      const option = el('option', '', tpl.name || tpl.id || '默认规则');
      option.value = tpl.id || '';
      select.appendChild(option);
    }
    return select;
  }

  function renderBatches() {
    const wrap = $('batches');
    wrap.replaceChildren();
    if (!state.batches.length) {
      wrap.appendChild(el('div', 'batch-empty', '还没有批次。可以导入柚柚兔报表 Excel，或粘贴一条详情链接建批。'));
      return;
    }
    for (const batch of state.batches) {
      const row = el('div', 'batch-row');
      const head = el('div', 'batch-head');
      head.appendChild(el('strong', '', batch.name || batch.id));
      const status = batch.status || 'pending';
      head.appendChild(el('span', 'batch-tag ' + (status === 'running' ? 'running' : status === 'partial_failed' ? 'failed' : ''), STATE_LABELS[status] || status));
      head.appendChild(el('span', 'batch-meta', (SOURCE_LABELS[batch.source] || batch.source || '批次') + ' · ' + (batch.itemCount || 0) + ' 条' + (batch.createdAt ? ' · ' + new Date(batch.createdAt).toLocaleString('zh-CN') : '')));
      row.appendChild(head);

      const actions = el('div', 'batch-actions');
      if (['pending', 'imported', 'paused', 'partial_failed'].includes(status)) {
        const label = status === 'paused' ? '继续' : status === 'partial_failed' ? '继续处理' : '开始';
        actions.appendChild(actionButton(label, async () => {
          const detail = await api('/teardown/capture/batches/' + encodeURIComponent(batch.id) + '/start', { method: 'POST', body: {} });
          chrome.runtime.sendMessage({ type: 'CREATIVE_BATCH_RUN', batchId: batch.id });
          showImportResult('已开始批次：' + (detail.name || batch.id) + '，扩展正在后台领取条目', '');
          await loadBatches();
          await loadDetail(batch.id);
        }, 'primary'));
      }
      if (status === 'running') {
        actions.appendChild(actionButton('暂停', async () => {
          await api('/teardown/capture/batches/' + encodeURIComponent(batch.id) + '/pause', { method: 'POST', body: {} });
          chrome.runtime.sendMessage({ type: 'CREATIVE_BATCH_STOP', batchId: batch.id });
          showImportResult('已暂停批次（正在处理的条目会完成当前步骤）', '');
          await loadBatches();
        }));
      }
      if (status === 'partial_failed' || status === 'failed') {
        actions.appendChild(actionButton('重试失败项', async () => {
          await api('/teardown/capture/batches/' + encodeURIComponent(batch.id) + '/retry', { method: 'POST', body: {} });
          chrome.runtime.sendMessage({ type: 'CREATIVE_BATCH_RUN', batchId: batch.id });
          await loadBatches();
        }));
      }
      actions.appendChild(actionButton('详情', async () => loadDetail(batch.id), 'ghost'));
      actions.appendChild(actionButton('导出 JSON', async () => {
        const detail = await api('/teardown/capture/batches/' + encodeURIComponent(batch.id));
        const blob = new Blob([JSON.stringify(detail, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'batch-' + batch.id + '.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
      }, 'ghost'));
      if (['completed', 'partial_failed', 'running'].includes(status)) {
        const select = templateSelect();
        actions.appendChild(select);
        actions.appendChild(actionButton('换规则重拆', async () => {
          const detail = await api('/teardown/capture/batches/' + encodeURIComponent(batch.id) + '/rerun', {
            method: 'POST',
            body: { templateId: select.value || '' },
          });
          showImportResult('已新建重拆批次：' + (detail.name || detail.id), '');
          chrome.runtime.sendMessage({ type: 'CREATIVE_BATCH_RUN', batchId: detail.id });
          await loadBatches();
          await loadDetail(detail.id);
        }));
      }
      row.appendChild(actions);
      wrap.appendChild(row);
    }
  }

  function cellText(value) {
    return value === null || value === undefined || value === '' ? '—' : String(value);
  }

  async function loadDetail(batchId) {
    if (!batchId) return;
    try {
      const detail = await api('/teardown/capture/batches/' + encodeURIComponent(batchId));
      state.detailId = batchId;
      $('detail-card').hidden = false;
      $('detail-title').textContent = '批次详情 · ' + (detail.name || detail.id);
      const body = $('detail-body');
      body.replaceChildren();
      const meta = el('p', 'batch-meta',
        (STATE_LABELS[detail.status] || detail.status || '') + ' · ' + (SOURCE_LABELS[detail.source] || detail.source || '') +
        ' · 有效 ' + (detail.itemCount || 0) + ' 条 · 排除 ' + (detail.excludedCount || 0) + ' 行 · 非法 ' + (detail.invalidCount || 0) + ' 行');
      body.appendChild(meta);
      const table = el('table', 'batch-items');
      const thead = el('thead');
      const hr = el('tr');
      for (const label of ['视频ID', '标题', '状态', '关联条目', '报告', '失败原因']) hr.appendChild(el('th', '', label));
      thead.appendChild(hr);
      table.appendChild(thead);
      const tbody = el('tbody');
      for (const item of detail.items || []) {
        const tr = el('tr');
        tr.appendChild(el('td', '', cellText(item.videoId)));
        tr.appendChild(el('td', '', cellText(item.title)));
        tr.appendChild(el('td', '', (ITEM_LABELS[item.state] || item.state || '—') + (item.error && item.state !== 'failed' ? '（' + item.error + '）' : '')));
        tr.appendChild(el('td', '', cellText(item.itemId)));
        tr.appendChild(el('td', '', cellText(item.reportId)));
        tr.appendChild(el('td', '', cellText(item.error)));
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);
      body.appendChild(table);
      const events = el('div', 'batch-events');
      events.appendChild(el('div', 'batch-meta', '最近事件'));
      for (const ev of (detail.events || []).slice(-30).reverse()) {
        events.appendChild(el('div', '', (ev.createdAt ? new Date(ev.createdAt).toLocaleString('zh-CN') + ' · ' : '') + (ev.videoId ? ev.videoId + ' · ' : '') + (ev.event || '') + (ev.note ? '：' + ev.note : '')));
      }
      body.appendChild(events);
    } catch (error) {
      showImportResult(error.message || '批次详情加载失败', 'warn');
    }
  }

  async function importExcel() {
    const file = $('excel-file').files && $('excel-file').files[0];
    if (!file) {
      showImportResult('请选择柚柚兔报表 Excel 文件', 'warn');
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      showImportResult('Excel 文件超过 8MB 上限，请拆分导出', 'warn');
      return;
    }
    const headers = {
      'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      'X-File-Name': encodeURIComponent(file.name),
    };
    const start = $('period-start').value;
    const end = $('period-end').value;
    if (start) headers['X-Period-Start'] = start;
    if (end) headers['X-Period-End'] = end;
    if ($('include-unspent').checked) headers['X-Include-Unspent'] = '1';
    $('import-progress').textContent = '正在导入…';
    try {
      const detail = await api('/teardown/capture/batches/import-excel', { method: 'POST', body: file, headers });
      showImportResult('已导入批次：有效 ' + (detail.itemCount || 0) + ' 条，排除 ' + (detail.excludedCount || 0) + ' 行', '');
      $('import-progress').textContent = '';
      await loadBatches();
      await loadDetail(detail.id);
    } catch (error) {
      $('import-progress').textContent = '';
      showImportResult(error.message || '导入失败', 'warn');
    }
  }

  async function createYouyouLink() {
    const input = $('youyou-link');
    const url = input.value.trim();
    if (!url) {
      showImportResult('请粘贴柚柚兔详情链接', 'warn');
      return;
    }
    try {
      const detail = await api('/teardown/youyou/links', { method: 'POST', body: { detailUrl: url } });
      showImportResult('已建单条批次：' + (detail.name || detail.id) + '；点「开始」后扩展会领取并解析详情页', '');
      input.value = '';
      await loadBatches();
      await loadDetail(detail.id);
    } catch (error) {
      showImportResult(error.message || '建批失败', 'warn');
    }
  }

  function bind() {
    $('open-library').href = WEB + '/teardown/library';
    $('refresh-btn').addEventListener('click', () => { void refreshStatus(); });
    $('excel-import-btn').addEventListener('click', () => { void importExcel(); });
    $('youyou-link-btn').addEventListener('click', () => { void createYouyouLink(); });
    $('detail-close').addEventListener('click', () => {
      state.detailId = '';
      $('detail-card').hidden = true;
    });
    $('detail-refresh').addEventListener('click', () => {
      if (state.detailId) void loadDetail(state.detailId);
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === 'local' && changes[STATUS_SLOT]) {
        statusText(changes[STATUS_SLOT].newValue || '');
      }
    });
  }

  async function init() {
    bind();
    const got = await chrome.storage.local.get(STATUS_SLOT);
    statusText(got[STATUS_SLOT] || '');
    await refreshStatus();
    const wanted = new URLSearchParams(location.search).get('batch');
    if (wanted) await loadDetail(wanted);
    state.poll = setInterval(async () => {
      if (state.busy || !state.approved) return;
      state.busy = true;
      try {
        await loadBatches();
        if (state.detailId) await loadDetail(state.detailId);
      } finally {
        state.busy = false;
      }
    }, 4000);
  }

  document.addEventListener('DOMContentLoaded', init);
})();
