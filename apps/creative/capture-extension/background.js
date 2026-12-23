/* 扩展 service worker：点击工具栏图标或页面浮钮打开采集页。 */
function openCapture(tabId, sourceUrl) {
  const query = new URLSearchParams();
  if (Number.isInteger(tabId)) query.set('tab', String(tabId));
  if (sourceUrl) query.set('source', sourceUrl);
  const suffix = query.toString() ? '?' + query.toString() : '';
  chrome.tabs.create({ url: chrome.runtime.getURL('capture.html') + suffix });
}

chrome.action.onClicked.addListener((tab) => {
  openCapture(tab.id, tab.url || '');
});

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type !== 'CREATIVE_CAPTURE_OPEN' || !sender.tab) return;
  openCapture(sender.tab.id, sender.url || '');
});
