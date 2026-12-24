/* 纯函数采集解析：平台识别、页面地址/媒体地址白名单、候选提取。
 * 不访问 Cookie、请求头；网络数据是不可信输入，只输出白名单字段。 */
(function (root) {
  const METRIC_LABELS = {
    cost: '消耗',
    roi: 'ROI',
    impressions: '展示次数',
    clicks: '点击次数',
    orders: '订单数',
    rank: '榜单名次',
    pay_amount: '支付金额',
    views: '观看次数',
    product_clicks: '商品点击',
    click_rate: '点击率',
    conversion_rate: '转化率',
    completion_rate: '完播率',
    heat: '热度',
    likes: '点赞',
    comments: '评论',
    shares: '分享',
  };
  const ALIASES = {
    cost: ['cost', 'stat_cost'],
    roi: ['roi'],
    impressions: ['impressions', 'show_cnt'],
    clicks: ['click_cnt', 'click_count'],
    orders: ['orders', 'pay_order_count'],
    rank: ['rank', 'rank_no'],
    pay_amount: ['pay_amount', 'pay_amount_range', 'pay_amt'],
    views: ['play_count', 'watch_count'],
    product_clicks: ['product_clicks', 'product_click_count'],
    click_rate: ['click_rate', 'ctr'],
    conversion_rate: ['conversion_rate', 'cvr'],
    completion_rate: ['completion_rate', 'finish_rate'],
    heat: ['heat', 'hot_level'],
    likes: ['digg_count', 'like_count'],
    comments: ['comment_count'],
    shares: ['share_count'],
  };
  const PLATFORMS = {
    douyin: { label: '抖音视频', hosts: ['douyin.com', 'www.douyin.com'] },
    compass: {
      label: '罗盘榜单',
      hosts: ['compass.jinritemai.com', 'compass.jinritemai.douyin.com', 'compass.douyin.com'],
    },
    qianchuan: { label: '巨量千川', hosts: ['qianchuan.jinritemai.com'] },
    oceanengine: { label: '巨量创意', hosts: ['cc.oceanengine.com'] },
    youyou: { label: '柚柚兔详情', hosts: [] },
  };
  const MEDIA_DOMAINS = [
    'douyinvod.com',
    'douyin.com',
    'bytecdn.cn',
    'byteimg.com',
    'snssdk.com',
    'ibytedtos.com',
    'pstatp.com',
    'volccdn.com',
    'bytedance.com',
    'jinritemai.com',
    'oceanengine.com',
    'douyoyo.com',
  ];
  const ID_KEYS = [
    'modal_id',
    'modalId',
    'aweme_id',
    'awemeId',
    'video_id',
    'videoId',
    'material_id',
    'materialId',
  ];
  // 只保留用于白名单展示的来源参数；取视频编号仍只用 ID_KEYS，避免把 video_shop_id 当视频。
  const KEEP_KEYS = [...ID_KEYS, 'video_ref', 'video_shop_id', 'key'];
  function scalar(v, limit) {
    const max = limit || 200;
    if (typeof v === 'string') return v.trim().slice(0, max);
    if (typeof v === 'number' && Number.isFinite(v)) return String(v).slice(0, max);
    return '';
  }
  function id(v) {
    if (typeof v === 'number' && !Number.isSafeInteger(v)) return '';
    const s = scalar(v, 100);
    return /^[a-zA-Z0-9_-]{1,100}$/.test(s) ? s : '';
  }
  function mediaURL(value) {
    try {
      const u = new URL(value);
      if (u.protocol !== 'https:' || u.username || u.password) return '';
      if (u.port && u.port !== '443') return '';
      const h = u.hostname.toLowerCase();
      if (!MEDIA_DOMAINS.some((d) => h === d || h.endsWith('.' + d))) return '';
      return u.href;
    } catch {
      return '';
    }
  }
  const YY_TENANT = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.douyoyo\.com$/;
  function platform(url) {
    try {
      const h = new URL(url).hostname.toLowerCase();
      for (const [key, def] of Object.entries(PLATFORMS)) {
        if (def.hosts.includes(h)) return key;
      }
      if (YY_TENANT.test(h)) return 'youyou';
    } catch {}
    return '';
  }
  function pageURL(value) {
    try {
      const u = new URL(value);
      if (!platform(value) || u.protocol !== 'https:' || u.username || u.password) return '';
      if (platform(value) === 'youyou' && u.pathname !== '/videoDetails') return '';
      for (const k of [...u.searchParams.keys()]) if (!KEEP_KEYS.includes(k)) u.searchParams.delete(k);
      u.hash = '';
      return u.href;
    } catch {
      return '';
    }
  }
  function pageId(url) {
    try {
      const u = new URL(url);
      const p = platform(url);
      if (p === 'youyou') {
        const ykey = u.searchParams.get('key') || '';
        return /^[0-9]{1,20}$/.test(ykey) ? ykey : '';
      }
      const order =
        p === 'youyou'
          ? ['key']
          : p === 'qianchuan' || p === 'compass'
            ? ['material_id', 'materialId', 'aweme_id', 'awemeId', 'video_id', 'videoId', 'modal_id', 'modalId']
            : ID_KEYS;
      for (const k of order) {
        const v = id(u.searchParams.get(k));
        if (v) return v;
      }
      return id((u.pathname.match(/\/video\/(\d+)/) || [])[1]) || '';
    } catch {
      return '';
    }
  }
  function firstURL(v, depth) {
    const d = depth || 0;
    if (d > 5 || !v) return '';
    if (typeof v === 'string') return mediaURL(v);
    if (Array.isArray(v)) {
      for (const x of v.slice(0, 8)) {
        const u = firstURL(x, d + 1);
        if (u) return u;
      }
      return '';
    }
    if (typeof v === 'object') {
      for (const k of ['play_addr', 'play_url', 'video_url', 'download_addr', 'url_list', 'url', 'src']) {
        const u = firstURL(v[k], d + 1);
        if (u) return u;
      }
    }
    return '';
  }
  function extract(data, url) {
    const p = platform(url);
    const page = pageURL(url);
    if (!p || !page) return [];
    let visited = 0;
    const out = new Map();
    function walk(o, depth) {
      if (++visited > 12000 || depth > 14 || !o || typeof o !== 'object') return;
      if (Array.isArray(o)) {
        for (const v of o.slice(0, 400)) walk(v, depth + 1);
        return;
      }
      const aweme = id(o.aweme_id) || id(o.awemeId);
      const material = id(o.material_id) || id(o.materialId);
      const vid =
        (p === 'qianchuan' || p === 'compass' ? material : '') ||
        aweme ||
        material ||
        id(o.video_id) ||
        id(o.videoId);
      const media = firstURL(o.video || o.video_info || o.material_info || o.video_info_v2 || o);
      if (vid && (media || aweme || material)) {
        const metrics = {};
        for (const [key, keys] of Object.entries(ALIASES)) {
          for (const k of keys) {
            const raw = o[k] ?? o.statistics?.[k] ?? o.metrics?.[k];
            if (raw === true || raw === false) continue;
            const v = scalar(raw, 80);
            if (v) {
              metrics[key] = v;
              break;
            }
          }
        }
        const row = {
          platform: p,
          platform_label: PLATFORMS[p].label,
          video_id: vid,
          aweme_id: aweme || null,
          page_url: page,
          title: scalar(o.desc || o.title || o.video_name || o.material_name || o.materialName, 120),
          author: scalar(o.author?.nickname || o.author_name || o.authorName, 80),
          metrics,
          media_url: media,
          found_by: '页面数据',
        };
        if (!out.has(vid) || media) out.set(vid, row);
      }
      for (const [key, v] of Object.entries(o).slice(0, 200)) {
        if (!/cookie|token|headers|authorization/i.test(key)) walk(v, depth + 1);
      }
    }
    walk(data, 0);
    return [...out.values()].slice(0, 100);
  }
  const api = {
    labels: METRIC_LABELS,
    platforms: PLATFORMS,
    mediaURL,
    platform,
    pageURL,
    pageId,
    extract,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CreativeCaptureCore = api;
})(globalThis);
