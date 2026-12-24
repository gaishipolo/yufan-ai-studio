const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const core = require('../core.js');

test('平台识别与页面地址白名单', () => {
  assert.equal(core.platform('https://www.douyin.com/video/7412345678901234567'), 'douyin');
  assert.equal(core.platform('https://compass.jinritemai.com/detail?material_id=m-1'), 'compass');
  assert.equal(core.platform('https://qianchuan.jinritemai.com/creative?videoId=v-2'), 'qianchuan');
  assert.equal(core.platform('https://cc.oceanengine.com/creative?aweme_id=aw-3'), 'oceanengine');
  assert.equal(core.platform('https://evil.example.com/video/1'), '');

  const page = core.pageURL(
    'https://compass.jinritemai.com/detail?material_id=m-1&track=1&session=secret#hash',
  );
  assert.equal(page, 'https://compass.jinritemai.com/detail?material_id=m-1');
  assert.equal(core.pageId('https://www.douyin.com/video/7412345678901234567'), '7412345678901234567');
  assert.equal(core.pageId('https://qianchuan.jinritemai.com/creative?videoId=v-2'), 'v-2');
  assert.equal(
    core.pageId(
      'https://compass.jinritemai.com/shop/chance/rank-video/detail?video_ref=k1.abc&video_shop_id=20063741',
    ),
    '',
  );

  const detail = core.pageURL(
    'https://compass.jinritemai.com/shop/chance/rank-video/detail?video_ref=k1.abc-dEF&video_shop_id=20063741&btm_show_id=x',
  );
  assert.equal(
    detail,
    'https://compass.jinritemai.com/shop/chance/rank-video/detail?video_ref=k1.abc-dEF&video_shop_id=20063741',
  );
});

test('媒体地址只允许 https 媒体域名', () => {
  assert.ok(core.mediaURL('https://v26-web.douyinvod.com/abc/video.mp4'));
  assert.ok(core.mediaURL('https://lf3-static.byteimg.com/obj/x.mp4'));
  assert.equal(core.mediaURL('http://v26-web.douyinvod.com/abc/video.mp4'), '');
  assert.equal(core.mediaURL('https://evil.example.com/video.mp4'), '');
  assert.equal(core.mediaURL('https://user:pass@v26-web.douyinvod.com/x.mp4'), '');
  assert.equal(core.mediaURL('https://v26-web.douyinvod.com:8443/x.mp4'), '');
  assert.equal(core.mediaURL('javascript:alert(1)'), '');
});

test('抖音响应提取候选与指标', () => {
  const data = {
    aweme_list: [
      {
        aweme_id: '7412345678901234567',
        desc: '抖音测试视频',
        author: { nickname: '作者甲' },
        statistics: { digg_count: 12, comment_count: 3, share_count: 2 },
        video: { play_addr: { url_list: ['https://v26-web.douyinvod.com/abc/video.mp4'] } },
      },
    ],
  };
  const rows = core.extract(data, 'https://www.douyin.com/video/7412345678901234567');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].platform, 'douyin');
  assert.equal(rows[0].video_id, '7412345678901234567');
  assert.equal(rows[0].aweme_id, '7412345678901234567');
  assert.equal(rows[0].title, '抖音测试视频');
  assert.equal(rows[0].author, '作者甲');
  assert.equal(rows[0].media_url, 'https://v26-web.douyinvod.com/abc/video.mp4');
  assert.deepEqual(rows[0].metrics, { likes: '12', comments: '3', shares: '2' });
});

test('罗盘/千川/巨量创意响应提取候选', () => {
  const compass = core.extract(
    {
      material_list: [
        {
          material_id: 'm-1',
          material_name: '罗盘素材',
          stat_cost: '100',
          show_cnt: 200,
          play_url: { url_list: ['https://v26-web.douyinvod.com/compass.mp4'] },
        },
      ],
    },
    'https://compass.jinritemai.com/detail?material_id=m-1',
  );
  assert.equal(compass.length, 1);
  assert.equal(compass[0].platform, 'compass');
  assert.equal(compass[0].video_id, 'm-1');
  assert.equal(compass[0].title, '罗盘素材');
  assert.deepEqual(compass[0].metrics, { cost: '100', impressions: '200' });

  const qianchuan = core.extract(
    {
      list: [
        {
          material_id: 'm-2',
          aweme_id: 'aw-2',
          title: '千川素材',
          cost: 88,
          video: { play_url: 'https://v26-web.douyinvod.com/qianchuan.mp4' },
        },
      ],
    },
    'https://qianchuan.jinritemai.com/creative?videoId=m-2',
  );
  assert.equal(qianchuan.length, 1);
  assert.equal(qianchuan[0].platform, 'qianchuan');
  assert.equal(qianchuan[0].video_id, 'm-2');
  assert.equal(qianchuan[0].aweme_id, 'aw-2');
  assert.equal(qianchuan[0].media_url, 'https://v26-web.douyinvod.com/qianchuan.mp4');

  const ocean = core.extract(
    {
      data: {
        creatives: [
          {
            video_id: 'v-3',
            material_name: '巨量创意素材',
            ctr: '3.2%',
            finish_rate: '45%',
            video_url: 'https://v26-web.douyinvod.com/ocean.mp4',
          },
        ],
      },
    },
    'https://cc.oceanengine.com/creative?aweme_id=aw-3',
  );
  assert.equal(ocean.length, 1);
  assert.equal(ocean[0].platform, 'oceanengine');
  assert.equal(ocean[0].video_id, 'v-3');
  assert.deepEqual(ocean[0].metrics, { click_rate: '3.2%', completion_rate: '45%' });
});

test('manifest 只注入白名单站点且不申请 Cookie/调试权限', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'manifest.json'), 'utf8'));
  assert.equal(manifest.manifest_version, 3);
  assert.ok(manifest.permissions.includes('storage'));
  for (const bad of ['cookies', 'debugger', 'webRequest', 'tabs']) {
    assert.ok(!manifest.permissions.includes(bad), '不应申请 ' + bad);
  }
  const matches = manifest.content_scripts.flatMap((item) => item.matches);
  for (const host of [
    'https://www.douyin.com/*',
    'https://compass.jinritemai.com/*',
    'https://qianchuan.jinritemai.com/*',
    'https://cc.oceanengine.com/*',
  ]) {
    assert.ok(matches.includes(host), '缺少注入站点 ' + host);
  }
});


test('柚柚兔详情页识别与媒体地址', () => {
  const detail = 'https://yf12231424.douyoyo.com/videoDetails?key=777000001';
  assert.equal(core.platform(detail), 'youyou');
  assert.equal(core.pageURL(detail + '&utm=x#hash'), detail);
  assert.equal(core.pageURL('https://yf12231424.douyoyo.com/other?key=777000001'), '');
  assert.equal(core.pageId(detail), '777000001');
  assert.equal(core.pageId('https://yf12231424.douyoyo.com/videoDetails?key=abc'), '');
  assert.ok(core.mediaURL('https://yf12231424.douyoyo.com/sucai/video/a.mp4'));
  assert.ok(core.mediaURL('https://yf12231424-sucai.douyoyo.com/sucai/video/a.mp4'));
  assert.equal(core.mediaURL('http://yf12231424.douyoyo.com/sucai/video/a.mp4'), '');
});
