/* 柚柚兔详情页脚本（Phase 4.1）：解析 15 项广告指标、核对视频 ID，并确认原片 / 同编号转码版地址。
 * 页面文本与媒体地址都是不可信数据；只回传白名单字段，不读取登录 Cookie。 */
(() => {
  if (globalThis.__studioDetailInstalled) return;
  globalThis.__studioDetailInstalled = true;
  const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const visible = (el) => el.getBoundingClientRect().width > 0;
  const METRIC_KEYS = {
    '总消耗': 'cost',
    'ROI': 'roi',
    'GMV(整体成交金额)': 'pay_amount',
    '转化数': 'orders',
    '点击率(%)': 'click_rate',
    '转化率(%)': 'conversion_rate',
  };
  const FIELD_NAMES = [
    '总消耗',
    'ROI',
    'GMV(整体成交金额)',
    '实际成交金额',
    '总优惠券',
    '转化数',
    '总转化成本',
    '总成交订单成本',
    '总预售订单金额',
    '点击率(%)',
    '转化率(%)',
    '2秒播放率(%)',
    '3秒播放率(%)',
    '5秒播放率(%)',
    '10秒播放率(%)',
  ];

  function context() {
    const dialogs = [...document.querySelectorAll('[role="dialog"]')].filter(visible);
    const root = dialogs.length ? dialogs[dialogs.length - 1] : document.body;
    const text = root.innerText || '';
    const ids = new Set([...text.matchAll(/视频\s*ID\s*[:：]\s*(\d+)/gi)].map((m) => m[1]));
    const id = ids.size === 1 ? [...ids][0] : null;
    const uri = new URL(location.href);
    const addressKey = uri.pathname === '/videoDetails' ? uri.searchParams.get('key') : null;
    const seconds = Number(
      (text.match(/视频时长\s*[:：]\s*(\d+(?:\.\d+)?)\s*(?:S\b|秒)/i) || [])[1],
    );
    const pageKey = /^[0-9]{1,20}$/.test(addressKey || '') ? addressKey : null;
    return { root, id: pageKey && pageKey !== id ? null : id || pageKey, seconds, pageKey };
  }

  function buttons(root, label) {
    const nodes = [...root.querySelectorAll('button,p,span,div,a,[role="button"]')].filter(
      (el) => el.textContent.trim() === label && visible(el),
    );
    return nodes.filter((el) => !nodes.some((other) => el !== other && el.contains(other)));
  }

  function mediaKind(src) {
    if (!src) return '空';
    try {
      const u = new URL(src);
      if (u.protocol === 'blob:') return 'blob';
      if (/_transcode/i.test(u.pathname)) return '转码';
      if (u.protocol === 'https:' && /\.mp4$/i.test(u.pathname)) return 'MP4';
      return '其他';
    } catch {
      return '其他';
    }
  }

  function observations(text) {
    const lines = text.split(/\n+/).map((s) => s.trim()).filter(Boolean);
    const start = lines.indexOf('广告数据');
    const fields = {};
    if (start >= 0) {
      for (const name of FIELD_NAMES) {
        const i = lines.indexOf(name, start);
        if (i >= 0 && /^[-+￥¥0-9,.%]+$/.test(lines[i + 1] || '')) fields[name] = lines[i + 1];
      }
    }
    const titleIndex = lines.indexOf('视频状态：');
    return {
      fields,
      published: (lines.find((v) => v.startsWith('发布时间：')) || '').slice(5).trim().slice(0, 40),
      title: (titleIndex > 0 ? lines[titleIndex - 1] : '').slice(0, 120),
    };
  }

  async function capture(expected) {
    const started = Date.now();
    const end = started + 22000;
    let clicks = 0;
    let lastClick = 0;
    let prior = '';
    let last = '';
    let reference = 0;
    let referenceSource = '';
    let referenceUrl = '';
    let backup = null;
    let switchedBack = false;
    while (Date.now() < end) {
      const { root, id, seconds } = context();
      if (id && id !== expected) throw Error('页面 ID ' + id + ' 与目标 ' + expected + ' 不一致。');
      const players = [...root.querySelectorAll('video')].filter(visible);
      const player = players.length === 1 ? players[0] : null;
      const original = buttons(root, '播放原片');
      const transcoded = buttons(root, '播放转码');
      const current = player?.currentSrc || '';
      let assigned = player?.getAttribute('src') || '';
      if (assigned) {
        try {
          assigned = new URL(assigned, location.href).href;
        } catch {
          assigned = '';
        }
      }
      const assignedKind = mediaKind(assigned);
      const currentKind = mediaKind(current);
      const src = assignedKind === 'MP4' ? assigned : !assigned || assigned === current ? current : '';
      const playerDuration = player?.duration;
      if (
        id === expected &&
        player &&
        original.length === 1 &&
        !transcoded.length &&
        (currentKind === '转码' || currentKind === 'MP4' || (!current && assignedKind === '转码')) &&
        (!current || !assigned || assigned === current) &&
        /^https:/.test(current || assigned)
      ) {
        const du = Number.isFinite(playerDuration) && playerDuration > 0 ? playerDuration : seconds || null;
        referenceUrl = current || assigned;
        backup = { url: referenceUrl, duration: du, id };
      }
      if (
        id === expected &&
        player &&
        backup &&
        (switchedBack || (clicks > 0 && Date.now() - lastClick > 6500 && (currentKind !== 'MP4' || player.error)))
      ) {
        return {
          videoId: id,
          detail: location.origin + '/videoDetails?key=' + id,
          originalUrl: null,
          backup,
          observation: observations(root.innerText),
          duration: backup.duration,
          durationSource: 'preview',
          switchClicks: clicks,
          capturedAt: new Date().toISOString(),
        };
      }
      if (
        id === expected &&
        player &&
        !backup &&
        !switchedBack &&
        transcoded.length === 1 &&
        !original.length &&
        Date.now() - started > 11000 &&
        (mediaKind(src) !== 'MP4' || player.error || !Number.isFinite(playerDuration))
      ) {
        switchedBack = true;
        transcoded[0].click();
        await pause(350);
        continue;
      }
      if (id === expected && player && seconds > 0) {
        reference = seconds;
        referenceSource = 'detail';
      } else if (
        id === expected &&
        player &&
        currentKind === '转码' &&
        playerDuration > 0 &&
        Number.isFinite(playerDuration)
      ) {
        reference = playerDuration;
        referenceSource = 'transcode_before_switch';
      }
      const ownDuration = Number.isFinite(playerDuration) && playerDuration > 0 && current === src;
      const duration = ownDuration ? playerDuration : reference;
      last = 'ID=' + (id || '未识别') + '；可见视频=' + players.length + '；播放原片/播放转码按钮=' +
        original.length + '/' + transcoded.length + '；currentSrc/src=' + currentKind + '/' + assignedKind +
        '；播放器/详情秒数=' + (Number.isFinite(playerDuration) ? playerDuration : '未知') + '/' +
        (seconds || '未知') + '；媒体错误码=' + (player?.error?.code || 0) + '；尝试切换=' + clicks;
      if (
        id === expected &&
        player &&
        transcoded.length === 1 &&
        original.length === 0 &&
        mediaKind(src) === 'MP4' &&
        (duration > 0 || (clicks > 0 && referenceUrl && Date.now() - started > 9000))
      ) {
        const observation = observations(root.innerText);
        const signal = JSON.stringify([id, src, duration, observation.fields]);
        if (signal === prior && (Object.keys(observation.fields).length === 15 || Date.now() - started >= 4500)) {
          return {
            observation,
            videoId: id,
            detail: location.origin + '/videoDetails?key=' + id,
            originalUrl: src,
            backup,
            duration: duration > 0 ? duration : null,
            referenceUrl: duration > 0 ? null : referenceUrl,
            switchClicks: clicks,
            durationSource: ownDuration ? 'player' : duration > 0 ? referenceSource : 'server_transcode_header',
            capturedAt: new Date().toISOString(),
          };
        }
        prior = signal;
      } else {
        prior = '';
        if (
          id === expected &&
          player &&
          original.length === 1 &&
          transcoded.length === 0 &&
          (reference > 0 || Date.now() - started > 7000) &&
          !switchedBack &&
          clicks < 2 &&
          Date.now() - lastClick > 4000
        ) {
          original[0].click();
          clicks += 1;
          lastClick = Date.now();
        }
      }
      await pause(220);
    }
    throw Error('原片和同编号转码版均未确认：' + last);
  }

  function captureRow() {
    const { root, id, seconds, pageKey } = context();
    const vid = id || pageKey;
    if (!vid || !/^[0-9]{1,20}$/.test(vid)) return null;
    const obs = observations(root.innerText || '');
    const players = [...root.querySelectorAll('video')].filter(visible);
    const player = players.length === 1 ? players[0] : null;
    const media = (player && player.currentSrc) || '';
    const metrics = {};
    for (const [label, key] of Object.entries(METRIC_KEYS)) {
      if (obs.fields[label]) metrics[key] = obs.fields[label];
    }
    const detail = location.origin + '/videoDetails?key=' + vid;
    return {
      platform: 'youyou',
      platform_label: '柚柚兔详情',
      video_id: vid,
      aweme_id: null,
      page_url: detail,
      title: (obs.title || document.title || '').slice(0, 120),
      author: '',
      metrics,
      media_url: media.slice(0, 2000),
      observation: obs,
      duration: seconds || null,
      duration_source: seconds ? 'detail' : '',
      original_url: /^https:/.test(media) && !/_transcode/i.test(media) ? media : '',
      backup_url: /^https:/.test(media) && /_transcode/i.test(media) ? media : '',
      captured_at: new Date().toISOString(),
      found_by: '详情页',
    };
  }

  // 纯解析函数导出：供单元测试 / 其他脚本复用（不改变页面行为）
  globalThis.CreativeDetail = { METRIC_KEYS, FIELD_NAMES, observations, mediaKind };
  if (typeof chrome === 'undefined' || !chrome.runtime || !chrome.runtime.onMessage) return;

  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id) return;
    if (message.type === 'CREATIVE_CAPTURE_GET') {
      const row = captureRow();
      reply({ rows: row ? [row] : [], page: location.href });
      return;
    }
    if (message.type === 'CREATIVE_DETAIL_INSPECT') {
      reply({ id: context().id });
      return;
    }
    if (message.type !== 'CREATIVE_DETAIL_RESOLVE') return;
    capture(message.id).then(
      (value) => reply({ value }),
      (error) => reply({ error: error.message }),
    );
    return true;
  });
})();
