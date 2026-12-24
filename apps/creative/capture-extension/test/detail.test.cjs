/* 柚柚兔详情页解析逻辑单测（Phase 7：模拟页面文本，不访问真实页面）。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function loadDetail() {
  const code = fs.readFileSync(path.join(__dirname, '..', 'detail.js'), 'utf8');
  const context = vm.createContext({ console, setTimeout, clearTimeout, URL });
  vm.runInContext(code, context, { filename: 'detail.js' });
  return context.CreativeDetail;
}

test('detail 解析 15 项广告指标字段与标题 / 发布时间', () => {
  const detail = loadDetail();
  assert.equal(detail.FIELD_NAMES.length, 15);
  assert.equal(detail.METRIC_KEYS['总消耗'], 'cost');
  assert.equal(detail.METRIC_KEYS['ROI'], 'roi');
  assert.equal(detail.METRIC_KEYS['GMV(整体成交金额)'], 'pay_amount');
  assert.equal(detail.METRIC_KEYS['转化数'], 'orders');
  assert.equal(detail.METRIC_KEYS['点击率(%)'], 'click_rate');
  assert.equal(detail.METRIC_KEYS['转化率(%)'], 'conversion_rate');
  const lines = [
    '冬季通勤这样穿',
    '视频状态：',
    '发布时间：2026-12-20 10:30',
    '广告数据',
  ];
  const values = [
    '￥1,234.50',
    '2.35',
    '￥5,000.00',
    '￥4,200.00',
    '￥300',
    '88',
    '￥14.03',
    '￥14.03',
    '￥200',
    '12.5%',
    '3.2%',
    '45.6%',
    '38.2%',
    '25.1%',
    '9.8%',
  ];
  detail.FIELD_NAMES.forEach((name, i) => {
    lines.push(name);
    lines.push(values[i]);
  });
  const obs = detail.observations(lines.join('\n'));
  assert.equal(obs.title, '冬季通勤这样穿');
  assert.equal(obs.published, '2026-12-20 10:30');
  assert.equal(Object.keys(obs.fields).length, 15);
  assert.equal(obs.fields['总消耗'], '￥1,234.50');
  assert.equal(obs.fields['ROI'], '2.35');
  assert.equal(obs.fields['10秒播放率(%)'], '9.8%');
});

test('detail 广告字段只接受数字 / 百分比形式，越界文本忽略', () => {
  const detail = loadDetail();
  const obs = detail.observations(
    ['广告数据', '总消耗', '暂无数据', 'ROI', '2.5', '转化数', '10'].join('\n'),
  );
  assert.equal(obs.fields['总消耗'], undefined);
  assert.equal(obs.fields['ROI'], '2.5');
  assert.equal(obs.fields['转化数'], '10');
  assert.equal(obs.title, '');
  assert.equal(obs.published, '');
});

test('detail mediaKind 区分 MP4 / 转码 / blob / 其他', () => {
  const detail = loadDetail();
  assert.equal(detail.mediaKind('https://a.douyoyo.com/sucai/video/x.mp4'), 'MP4');
  assert.equal(detail.mediaKind('https://a.douyoyo.com/sucai/video/x_transcode.mp4'), '转码');
  assert.equal(detail.mediaKind('blob:https://a.douyoyo.com/123'), 'blob');
  assert.equal(detail.mediaKind(''), '空');
  assert.equal(detail.mediaKind('https://a.douyoyo.com/x.m3u8'), '其他');
  assert.equal(detail.mediaKind('not a url'), '其他');
});
