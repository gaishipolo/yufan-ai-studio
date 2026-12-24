# 创意采集助手（浏览器扩展）

把**你自己已登录**的抖音视频页、抖音罗盘、巨量千川、巨量创意、柚柚兔详情页里选中的视频采集到创意拆解库，并可在扩展里管理拆解批次。
浏览器登录态不出本机：扩展不申请 `cookies` / `debugger` / `webRequest` 权限，不读取或转发请求头、Cookie 与完整响应；服务端也不会按任意 URL 下载视频。

面向使用者的图文安装与使用说明（截图位待补）：[docs/CAPTURE_EXTENSION_GUIDE.md](../../../docs/CAPTURE_EXTENSION_GUIDE.md)

## 支持的来源

- 抖音视频页：`https://www.douyin.com/*`、`https://douyin.com/*`
- 罗盘榜单：`compass.jinritemai.com`、`compass.jinritemai.douyin.com`、`compass.douyin.com`
- 巨量千川：`qianchuan.jinritemai.com`
- 巨量创意：`cc.oceanengine.com`
- 柚柚兔详情页：`https://*.douyoyo.com/videoDetails?key=<数字>`

## 构建安装包

需要 Node.js 18+。默认指向本机 `http://127.0.0.1:8080`：

```sh
# 本机开发默认地址
node build.mjs

# 公网入口（HTTPS，经 frp 转发到局域网创意服务）
node build.mjs --api-origin https://8.148.228.101 --web-origin https://8.148.228.101

# 局域网直连（仅内网测试用）
node build.mjs --api-origin http://192.168.77.47:8080 --web-origin http://192.168.77.47:8080
```

产物在 `dist/capture-extension/`（可直接解压/加载的目录）和 `dist/capture-extension.zip`。

安装：Chrome 打开 `chrome://extensions`（Edge 打开 `edge://extensions`）→ 开启开发者模式 → 加载已解压的扩展程序 → 选择 `dist/capture-extension` 目录（或解压后的 zip）。未构建时也可直接加载本目录，但只连本机 `127.0.0.1:8080` / `localhost:8080`。

## 使用

1. 在浏览器中照常登录抖音/罗盘/千川/巨量创意，打开一个视频并播放。
2. 点页面右下角「采集到创意库」或浏览器工具栏的插件图标，扩展打开采集页并列出当前页面已加载的候选视频（抖音视频页也会从播放器兜底识别当前视频）。
3. 首次使用点「连接设备」：扩展本地生成设备密钥，把 SHA-256 指纹提交配对申请，并在浏览器打开创意库 `/teardown/library?captureRequest=...`；登录用户在「采集设备」弹窗里点「允许这台设备」。
4. 回采集页选择候选、核对标题/产品/归属/指标，点「采集到创意库」。视频分块上传到工作台（大文件直传失败会自动回退服务器中转）；拿不到视频时条目先进入「待补片」，在创意库或详情页手动上传补片即可。
5. 采集只入库为「待拆解」，不会自动发起拆解；在创意库或详情页点「一键拆解」。
6. 柚柚兔：在采集页粘贴详情链接可建单条批次；也可在工作台创意库点「单条采集」建 `detail` 批次。之后打开扩展「我的批次」，点「开始」由后台依次打开详情页解析、提交，原片由服务端下载，内网原片则自动中转入库，随后自动进入拆解。
7. 「我的批次」还支持继续 / 暂停、重试失败项、换规则重拆、导出批次 JSON、Excel 导入批次。

## 设备凭证与安全

- 扩展本地保存 64 位十六进制设备密钥（`chrome.storage.local`）；配对申请只提交其 SHA-256 指纹。
- 批准后每次请求通过 HTTPS 以 `Authorization: Bearer <设备密钥>` 发送；服务端只保存 SHA-256 指纹，不存明文密钥，可在创意库「采集设备」里随时撤销，撤销立即生效。
- 设备凭证只能调用采集相关接口：原有 `/teardown/capture/*`、`/teardown/creative/upload|items/*/source`，以及新增的 `/teardown/capture/batches*`、`/teardown/capture/templates`、`/teardown/youyou/*`、`/teardown/uploads/multipart/*`、`/teardown/limits`；所属账号必须保留 `teardown:manage` 权限，账号停用 / 权限变化立即生效。`/teardown/batches`、`/teardown/performance/*` 不对设备密钥开放。
- 页面 hook 只读取 `content-type: application/json` 且 ≤2MB 的响应，按白名单抽取平台、页面地址（只保留素材编号参数）、视频编号、标题、作者、固定指标和媒体地址；忽略 key 名包含 cookie/token/headers/authorization 的字段。
- 不自动翻页、不绕过验证码；最多保留当前页面 100 条候选；单条视频默认上限 200MB、时长 1–180 秒（由服务端 `/teardown/limits` 配置下发，可调）。
- 拿不到视频文件（CDN 需要 Referer、只有 blob、超限等）不会报错丢数据，会登记为待补片条目，由用户在创意库手动上传。

## 开发与测试

```sh
node --test test/core.test.cjs test/upload.test.cjs test/detail.test.cjs test/batch.test.cjs
node build.mjs --api-origin https://8.148.228.101 --web-origin https://8.148.228.101
```

关键文件：`core.js`（纯解析与白名单，五平台适配）、`hook.js`（页面世界 fetch/XHR 监听）、`content.js`（隔离世界桥接、悬浮按钮与播放器兜底）、`detail.js`（柚柚兔详情页指标解析）、`upload.js`（分块上传 / relay 回退）、`background.js`（批次 runner 与 service worker 消息、alarm 恢复）、`capture.html/css/js`（配对与采集界面）、`batches.html/css/js`（我的批次）。

## 真实页面联调情况

当前版本的解析规则按源码包参考实现移植，并用 `test/core.test.cjs` 的样例响应验证过；**抖音视频页、巨量千川、罗盘短视频详情页已用真实登录账号实测通过**（2026-12-23）。**巨量创意、柚柚兔尚未单独实测**，首次使用这两个平台时请按下面每一项实际点一次「采集到创意库」核对：

- 候选视频编号是否与详情页/榜单条目的视频一致（`core.js` 的 `aweme_id / awemeId / material_id / materialId / video_id / videoId` 键名）；
- 标题、作者、页面指标是否落在对应条目上（指标别名在 `ALIASES`，不要拿直播间父层数据硬套子视频）；
- 能否取到视频文件：媒体 CDN 域名不在白名单、需要 Referer 或只有 `blob:` 地址时，条目会先进入「待补片」，可回创意库手动上传；
- 来源页地址只保留素材编号参数：`modal_id / aweme_id / video_id / material_id`（含驼峰变体）。

如果某个平台页面的接口结构不同，更新 `core.js`（或 `detail.js`）即可，通用框架（配对、鉴权、采集页、分块上传、批次 runner、入库与补片）不需要改。
