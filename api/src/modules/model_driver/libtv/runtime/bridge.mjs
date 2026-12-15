// New workbench bridge. Pinned adapters are vendored in ./vendor (this repository).
import {readFileSync} from 'node:fs';
import {readFile, copyFile, stat} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
import {randomUUID, createHash} from 'node:crypto';

export function freeQuote(value) {
  return typeof value === 'number' && Number.isFinite(value) && value === 0;
}

const MODEL_CATALOG = JSON.parse(
  readFileSync(new URL('../models.json', import.meta.url), 'utf8'),
);

export const LIBTV_VIDEO_MODELS = Object.freeze(
  Object.fromEntries(
    MODEL_CATALOG.map(item => [
      item.upstreamModel,
      Object.freeze({
        model: item.upstreamModel,
        provider: item.upstreamProvider,
        family: item.family,
        resolutions: Object.freeze([...item.resolutions]),
        defaultResolution: item.defaultResolution,
        duration: Object.freeze({min: item.duration.min, max: item.duration.max}),
        mixed2video: Object.freeze({...item.mixed2video}),
      }),
    ]),
  ),
);

const MODEL_ALIASES = Object.freeze(
  Object.fromEntries(
    MODEL_CATALOG.flatMap(item =>
      [item.id, item.label, ...(item.aliases ?? []), ...(item.bridgeAliases ?? [])]
        .filter(Boolean)
        .flatMap(key => [
          [key, item.upstreamModel],
          [String(key).toLowerCase().replace(/\s+/g, ''), item.upstreamModel],
        ]),
    ),
  ),
);

export function resolveLibtvVideoModel(model = 'libtv-wan3.0') {
  const raw = typeof model === 'string' && model.trim() ? model.trim() : 'libtv-wan3.0';
  const canonical = MODEL_ALIASES[raw] ?? MODEL_ALIASES[raw.toLowerCase().replace(/\s+/g, '')];
  if (!canonical) throw Error(`Unsupported LibTV video model: ${raw}`);
  return LIBTV_VIDEO_MODELS[canonical];
}

export function resolveModelResolution(modelSpec, value) {
  if (value === undefined || value === null || String(value).trim() === '') {
    return modelSpec.defaultResolution;
  }
  const needle = String(value).trim().toLowerCase();
  const matched = modelSpec.resolutions.find(item => item.toLowerCase() === needle);
  if (!matched) throw Error(`Unsupported resolution "${value}" for ${modelSpec.model}`);
  return matched;
}

function binarySwitch(value, field, fallback) {
  if (value === undefined || value === null) return fallback;
  if (value !== 0 && value !== 1) throw Error(`Invalid ${field}: expected 0 or 1`);
  return value;
}

export function buildLibtvModelParams(modelSpec, spec = {}, meta = {}) {
  const resolution = resolveModelResolution(modelSpec, spec.resolution ?? meta.resolution);
  const enableSound = spec.enableSound ?? 'on';
  if (!['on', 'off'].includes(enableSound)) throw Error(`Invalid enableSound: ${enableSound}`);
  if (modelSpec.family === 'seedance') {
    return {
      resolution,
      enableSound,
      enablePortraitCheck: binarySwitch(spec.enablePortraitCheck, 'enablePortraitCheck', 1),
      search_enabled: binarySwitch(spec.search_enabled ?? spec.searchEnabled, 'search_enabled', 1),
      autoCompliance: binarySwitch(spec.autoCompliance, 'autoCompliance', 1),
      portraitGridRetry: 0,
      infiniteSwitch: 0,
    };
  }
  return {
    resolution,
    enableSound,
    extendPrompt: binarySwitch(spec.extendPrompt, 'extendPrompt', 0),
    infiniteSwitch: 0,
  };
}

export function validateLibtvRequest(request, {infiniteSwitch} = {}) {
  const p = request?.params;
  if (!p) throw Error('Unexpected request: missing params');
  const modelSpec = LIBTV_VIDEO_MODELS[p.model];
  if (!modelSpec || request.model !== modelSpec.model || request.provider !== modelSpec.provider
    || request.taskType !== 'video' || !modelSpec.resolutions.includes(p.resolution)
    || !Number.isInteger(p.duration) || p.duration < modelSpec.duration.min || p.duration > modelSpec.duration.max
    || p.modeType !== 'mixed2video' || p.count !== 1) {
    throw Error('Unexpected credit request');
  }
  if (infiniteSwitch !== undefined && p.infiniteSwitch !== infiniteSwitch) {
    throw Error('Unexpected credit request');
  }
  return modelSpec;
}

export function canSubmit(meta) {
  return !meta.task_id && ['queued', 'uploading', 'uploaded', 'waiting_free', 'waiting_executor', 'needs_login', 'service_error'].includes(meta.status);
}

/* 上游 `status=0` 同时覆盖「排队」与「已开始生成」：只有带 `queueReason` 才是真排队。
   这条规则与 Python 侧 `account.QueueItem.queued` 是同一个判断（框架据此顺延墙钟，
   把排队算进生成超时就会误判超时）。两处必须一起改 —— 别只改一边。 */
export function resolveStatus(progress) {
  if (progress?.status === 0 && !progress?.queueReason) return 'running';
  return {0:'queued',1:'running',2:'generated',3:'failed',4:'timeout'}[progress?.status];
}

/* CreateTask 失败分两类，处理方向完全相反，不能混成一句「回执未知」：
   - rejected：上游同步回了业务失败码（`LibTV business code N (msg); no retry`，
     见 canvas-transport.mjs）。请求被明确拒绝、没建单也没扣费，是确定失败。
     例如 1200000136「算力不足」——该透出真实原因，不该让人去核对账单。
   - unknown：HTTP 错误、超时、拿到 code=0 却没 task_id。请求可能已发出，
     回执未知、可能已扣费，必须交 reconcile 对账，绝不自动重提。
   只认错误串开头的业务码，避免 HTTP 响应体里偶然出现的同名字样误判。 */
export function classifySubmitFailure(reason) {
  return /^LibTV business code \d+/.test(String(reason ?? '')) ? 'rejected' : 'unknown';
}

/* SMB 共享盘上 `writeFile(tmp) + rename` 偶发 EPERM/EBUSY：那是瞬时文件锁，
   不是任务失败。只重放「可重放的写状态」动作；其它异常原样抛出，绝不把写失败
   伪装成成功。重试仍失败就按原来的 ADAPTER_FAILED 处理。 */
export async function withTransientWriteRetry(action, attempts = 4) {
  for (let attempt = 0; ; attempt++) {
    try {return await action();}
    catch (error) {
      // EINVAL：SMB 网络盘上 libuv scandir 对正在写入的目录会瞬时报
      //「EINVAL: invalid argument, scandir ...」，实测片刻后自愈，值得重试。
      const transient = /EINVAL|EPERM|EBUSY|EACCES|resource busy|being used/i.test(
        `${error?.code ?? ''} ${error?.message ?? error}`);
      if (!transient || attempt >= attempts - 1) throw error;
      await new Promise(resolve => setTimeout(resolve, 120 * (attempt + 1)));
    }
  }
}

/* 发布完整性校验改由本仓库的 vendor/manifest.json 承担：旧项目那套入口
   会逐个校验它自己 pin 的 18 个文件（含测试、ps1、batch），与本链路无关的
   文件没有一起搬过来，照搬必然失败。 */
export async function verifyVendor(vendor) {
  const manifest = JSON.parse(await readFile(path.join(vendor, 'manifest.json'), 'utf8'));
  if (!manifest.files || typeof manifest.files !== 'object') throw Error('Vendor manifest has no file list');
  const base = path.resolve(vendor) + path.sep;
  for (const [name, expected] of Object.entries(manifest.files)) {
    const filename = path.resolve(vendor, name);
    if (!filename.startsWith(base)) throw Error('Invalid vendor path');
    const actual = createHash('sha256').update(await readFile(filename)).digest('hex');
    if (actual !== expected) throw Error(`Vendored adapter changed: ${name}. Refresh the manifest intentionally.`);
  }
  return manifest;
}

/* 积分加速适配器 billing.mjs 已按浏览器逆向补齐并纳入 vendor 清单。
   仍保留存在性检查：清单缺文件时不能让请求悄悄排回免费队列，
   也不能让一个找不到的模块在半路炸成 ADAPTER_FAILED。 */
async function creditsAdapterAvailable(vendor) {
  try { await stat(path.join(vendor, 'libtv/adapters/billing.mjs')); return true; }
  catch { return false; }
}

/* 画布上下文会变：captured 的 project_id 一旦落后于浏览器当前项目，
   `create` 就以 `30001 账号状态已切换` 拒绝（2026-11-18 连挂两次就是这个）。
   提交前按浏览器里**当前打开的画布**刷新一次，避免拿一个已被切走的项目下任务。
   站点域名已从 liblib.tv 迁到 libtv.com，两个都认，别再只写旧域名。 */
async function currentCanvasProjectId() {
  const endpoint = process.env.JS_REVERSE_BROWSER_URL;
  if (!endpoint) return null;
  try {
    const response = await fetch(new URL('/json/list', endpoint), {signal: AbortSignal.timeout(4000)});
    for (const tab of await response.json()) {
      const match = /(?:liblib\.tv|libtv\.com)\/canvas\?[^#]*projectId=([0-9a-f]{32})/i.exec(tab.url ?? '');
      if (match) return match[1];
    }
  } catch {
    // 浏览器没连上就别拦：create 自己会报一条更准确的错
  }
  return null;
}

/** 把 request.json 的 project_id 对齐到当前画布；没有画布可读时保持原样。 */
async function alignCanvasProject(run, save) {
  const projectId = await currentCanvasProjectId();
  if (!projectId) {
    /* 退回写死的旧 project_id 只会换来一句「30001 账号状态已切换」，
       而真正要做的是让人把画布打开。说清楚，别让人去猜。 */
    throw Error('读不到当前画布：请在该账号的浏览器里打开一个画布页（libtv.com/canvas）后重试');
  }
  const file = path.join(run, 'inputs/request.json');
  const request = JSON.parse(await readFile(file, 'utf8'));
  if (request.metadata?.project_id === projectId) return projectId;
  request.metadata = {...(request.metadata ?? {}), project_id: projectId};
  await save(file, request);
  return projectId;
}

let stage = 'verify';

export async function main() {
  stage = 'verify';
  const [command, run, vendor] = process.argv.slice(2);
  if (!['upload', 'submit', 'poll', 'download'].includes(command) || !path.isAbsolute(run) || !path.isAbsolute(vendor)) throw Error('Invalid bridge arguments');
  // vendor 由监督进程按仓库内位置算出，不是部署配置，也不指向任何外部项目。
  await verifyVendor(vendor);
  const moduleAt = value => import(pathToFileURL(path.join(vendor, value)).href);
  const {CanvasApi} = await moduleAt('tools/js-reverse-mcp/canvas-transport.mjs');
  const canvasRun = await moduleAt('tools/js-reverse-mcp/canvas-run.mjs');
  const {load, save, withRunLock, poll} = canvasRun;
  /* submitCredits 也走同一层：重试只重放写盘，不重提、不重复扣费。 */
  const update = (run, changes) =>
    withTransientWriteRetry(() => canvasRun.update(run, changes));
  const {MediaUploader, accountUploadUuid} = await moduleAt('libtv/adapters/canvas-media.mjs');
  const {submit} = await moduleAt('libtv/workbench/submit.mjs');
  /* 计费适配器只在加速路径上懒加载：免费队列的每次上传都不该因为
     一个用不到的模块而依赖 vendor 里存在 billing.mjs。 */
  // 积分提交不能复用 vendor 的 submit.mjs：它硬校验 infiniteSwitch===0（免费门禁），
  // 加速按定义就是 infiniteSwitch=1。这里只做等价校验，门禁条件换成积分那条队列。
  const submitCredits = async (api, run, meta) => {
    const request = JSON.parse(await readFile(path.join(run, 'inputs/request.json'), 'utf8'));
    const compiled = JSON.parse(await readFile(path.join(run, 'records/prompt-compilation.json'), 'utf8'));
    const {verifyMixedList} = await moduleAt('libtv/prompt-compiler.mjs');
    verifyMixedList(compiled, request.params.mixedList);
    const p = request.params;
    if (compiled.prompt !== p.prompt) throw Error('Unexpected credit request');
    validateLibtvRequest(request, {infiniteSwitch: 1});
    /* `disableBenefitTags` 只在「账号当前有 0 积分权益」时才存在。活动到期后没有
       标签可关，此时按普通积分队列提交是正确行为 —— 以前这里硬校验，等于权益
       到期当天积分队列全线不可用（见 billing.mjs 的 accountCreditTags）。 */
    const estimate = await api.request('/api/task/generation/power/calculator', request);
    await save(path.join(run, 'records/estimate.json'), estimate);
    const cost = estimate.data?.power;
    if (typeof cost !== 'number' || !Number.isFinite(cost) || cost <= 0)
      throw Error('Credit queue still quotes zero; not submitted');
    await update(run, {estimated_credits: cost});
    const verification = await api.request('/api/security/client-verification-token', {});
    const d = verification.data;
    const token = typeof d === 'string' ? d : d?.requestToken ?? d?.token;
    if (!token) throw Error('Normal client verification failed; not submitted');
    await update(run, {status: 'submitting'});
    let result;
    try {
      result = await api.request('/api/task/generation/create', {...request, riskControl: {requestToken: token}});
      await save(path.join(run, 'records/submission.json'), result);
    } catch (error) {
      /* 真实原因必须落盘：以前这里 `catch {}` 把上游的 4xx 与业务码全吞了，
         档案只剩一句「unknown」，人只能靠猜。原因会一路带到任务详情的 errorMessage。
         关键是分类：明确业务拒绝（没建单没扣费）落 service_error 并透出业务文案；
         只有真正的回执未知才落 submission_unknown 走 reconcile，别让用户去核对
         一张根本不存在的账单。 */
      const reason = String(error?.message ?? error).slice(0, 300);
      if (classifySubmitFailure(reason) === 'rejected') {
        await update(run, {status: 'service_error', error_code: 'SUBMISSION_REJECTED',
          last_error: `上游拒绝提交（未建单未扣费）：${reason}`});
        const rejected = Error(`Submission rejected: ${reason}; not charged`);
        rejected.code = 'SUBMISSION_REJECTED';
        throw rejected;
      }
      await update(run, {status: 'submission_unknown',
        last_error: `CreateTask unconfirmed: ${reason}`});
      throw Error(`Submission unknown: ${reason}; never automatically resubmit`);
    }
    const id = result.data?.taskId ?? result.data?.task_id;
    if (!id) {
      await update(run, {status: 'submission_unknown'});
      throw Error('Submission returned no task_id; do not retry');
    }
    const charged = result.data?.power;
    await update(run, {status: 'submitted', task_id: String(id),
      credits: typeof charged === 'number' ? charged : cost});
  };
  await withRunLock(run, async () => {
    let meta = await load(run);
    /* 账号绑定。一次任务从上传到下载必须回同一个浏览器账号：上传素材、估价、
       上游 task_id 都属于那个账号，中途换号只会查到「任务不存在」。
       执行器按计费模式挑好账号再传下来（积分队列走专用账号、免费队列走账号池），
       这里只负责把**实际用的**那个记进 run.json；已有绑定的任务不再改写。 */
    if (!meta.browser_url && process.env.JS_REVERSE_BROWSER_URL) {
      meta = await update(run, {browser_url: process.env.JS_REVERSE_BROWSER_URL});
    }
    if (meta.billing_mode === 'credits' && !meta.task_id
        && ['upload','submit'].includes(command) && !await creditsAdapterAvailable(vendor)) {
      // 已提交的任务（有 task_id）照常查询，不受影响；未提交的停在明确提示上，不产生请求体。
      await update(run, {status:'service_error',
        last_error:'积分加速适配器尚未接入，请改用免费队列'});
      return;
    }
    stage = 'login';
    const api = await CanvasApi.fromBrowser(process.env.JS_REVERSE_BROWSER_URL);
    if (command === 'download') {
      if (!meta.task_id) throw Error('No task ID');
      stage = 'download';
      await poll(api, run);
      return;
    }
    if (command === 'poll') {
      if (!meta.task_id) throw Error('No task ID');
      stage = 'poll';
      const response = await api.request('/api/task/generation/progress', {taskIds:[meta.task_id]});
      await save(path.join(run,'records/status.json'), response);
      const progress = response.data?.progresses?.find(item => String(item.taskId) === meta.task_id);
      const status = resolveStatus(progress);
      if (!status) throw Error('Unrecognized task status');
      /* 上游 progress.power 在排队/生成阶段恒为 0，结算后才回填。无条件覆盖会把
         提交时记下的真实扣费改写成 0，档案从此「看起来没花钱」。只在拿到正数时更新；
         若已被改写成 0，回落到提交回执 data.power（那是真正结算的那笔）。 */
      let known = meta.credits;
      if (!(typeof known === 'number' && known > 0)) {
        try {
          const receipt = JSON.parse(await readFile(path.join(run, 'records/submission.json'), 'utf8'));
          const billed = receipt?.data?.power;
          if (typeof billed === 'number' && billed > 0) known = billed;
        } catch {}
      }
      const settled = typeof progress.power === 'number' && progress.power > 0 ? progress.power : known;
      await update(run,{status, progress_percent:progress.progressPercent ?? 0,
        credits:settled, failed_reason:progress.failedReason ?? null});
      return;
    }
    if (command === 'submit') {
      if (meta.task_id) return;
      if (meta.status !== 'uploaded') throw Error('Refusing duplicate or uncertain submission');
      stage = 'submit';
      await alignCanvasProject(run, save);
      if (meta.billing_mode === 'credits') {await submitCredits(api, run, meta); return;}
      const result = await submit(api,run,meta.id,async () => true);
      if (result.state === 'waiting_free') await update(run,{status:'waiting_free'});
      return;
    }
    if (!canSubmit(meta)) throw Error('Refusing duplicate or uncertain submission');
    const spec = JSON.parse(await readFile(path.join(run, 'inputs/prompt-spec.json'), 'utf8'));
    const compiled = JSON.parse(await readFile(path.join(run, 'records/prompt-compilation.json'), 'utf8'));
    if (compiled.prompt !== await readFile(path.join(run, 'inputs/prompt.txt'), 'utf8')) throw Error('Prompt snapshot changed');
    if (compiled.bindings.length !== spec.references.length) throw Error('Reference count changed');
    const info = JSON.parse(await readFile(path.join(run, 'records/media-inputs.json'), 'utf8'));
    let uploads = {};
    try {uploads = JSON.parse(await readFile(path.join(run, 'records/uploads.json'), 'utf8'));}
    catch (error) {if (error.code !== 'ENOENT') throw error;}
    stage = 'upload';
    await update(run, {status:'uploading', last_error:null});
    const uploader = new MediaUploader(api, await accountUploadUuid(process.env.JS_REVERSE_BROWSER_URL));
    const mixed = [], media = {image:[], video:[], audio:[]};
    for (const [index, ref] of spec.references.entries()) {
      const filename = path.resolve(run, ref.file);
      if (!filename.startsWith(path.resolve(run, 'inputs') + path.sep)) throw Error('Invalid input snapshot path');
      const digest = createHash('sha256').update(await readFile(filename)).digest('hex');
      if (meta.file_checksums[ref.file] !== digest) throw Error('Input snapshot changed');
      if (uploads[ref.file]?.sha256 !== digest || !uploads[ref.file]?.audit?.passed) {
        uploads[ref.file] = await uploader.upload(filename);
        await save(path.join(run, 'records/uploads.json'), uploads);
      }
      mixed.push({url:uploads[ref.file].url, type:ref.type});
      media[ref.type].push({...info[ref.file], url:uploads[ref.file].url});
      if (compiled.bindings[index].id !== ref.id || compiled.bindings[index].type !== ref.type) throw Error('Reference order changed');
    }
    const modelSpec = resolveLibtvVideoModel(spec.model ?? meta.model ?? 'libtv-wan3.0');
    const totalRefs = media.image.length + media.video.length + media.audio.length;
    if (media.image.length > modelSpec.mixed2video.imageMax
      || media.video.length > modelSpec.mixed2video.videoMax
      || media.audio.length > modelSpec.mixed2video.audioMax
      || totalRefs > modelSpec.mixed2video.totalMax) {
      throw Error(`Reference count exceeds ${modelSpec.model} mixed2video limits`);
    }
    const modelParams = buildLibtvModelParams(modelSpec, spec, meta);
    let request = {params:{prompt:compiled.prompt, model:modelSpec.model, modeType:'mixed2video', count:1,
      ratio:spec.aspect_ratio, duration:spec.duration, ...modelParams,
      textList:[], imageList:[], imageLabelList:[], videoList:[], audioList:[],
      imageListV2:media.image, videoListV2:media.video, audioListV2:media.audio, mixedList:mixed},
      metadata:{node_id:'v-6SIVysJx8O',
        project_id: (await currentCanvasProjectId()) ?? '52c9de0f1ad24432927236bd9e3413c9'},
      provider:modelSpec.provider, model:modelSpec.model, taskType:'video', requestId:randomUUID().replaceAll('-','')};
    const credits = meta.billing_mode === 'credits';
    if (credits) {
      // 加速：关闭该账号当前的 0 积分权益标签，走正常积分队列。
      // 只作用于这一条任务的请求体，账号级开关（billing-default）一律不动。
      const {applyBilling, accountCreditTags} = await moduleAt('libtv/adapters/billing.mjs');
      request = applyBilling(request, 'credits', await accountCreditTags(api));
    }
    await save(path.join(run, 'inputs/request.json'), request);
    const mapping = JSON.parse(await readFile(path.join(run, 'inputs/input-map.json'), 'utf8'));
    await save(path.join(run, 'inputs/input-map.json'), mapping.map((entry,index) => ({...entry,
      field:`params.mixedList[${index}].url`, url:mixed[index].url})));
    for (const filename of ['canvas-transport.mjs','canvas-run.mjs']) {
      await copyFile(path.join(vendor,'tools/js-reverse-mcp',filename), path.join(run,'code',filename));
    }
    await copyFile(path.join(vendor,'libtv/adapters/canvas-media.mjs'), path.join(run,'code/canvas-media.mjs'));
    await copyFile(path.join(vendor,'libtv/workbench/submit.mjs'), path.join(run,'code/submit.mjs'));
    if (credits) await copyFile(path.join(vendor,'libtv/adapters/billing.mjs'), path.join(run,'code/billing.mjs'));
    await copyFile(path.join(vendor,'manifest.json'), path.join(run,'code/vendor-manifest.json'));
    await update(run, {status:'uploaded'});
    stage = 'estimate';
    const preview = await api.request('/api/task/generation/power/calculator', request);
    await save(path.join(run, 'records/estimate-preflight.json'), preview);
    if (credits) {
      // 积分队列必须给正数报价：报 0 说明关标签没生效，此时提交等于「以为花钱插队，
      // 实际又排回免费队列」，所以停下来让人核对，不提交。
      const cost = preview.data?.power;
      const quoted = typeof cost === 'number' && Number.isFinite(cost) && cost > 0;
      await update(run, {status: quoted ? 'uploaded' : 'service_error',
        estimated_credits: quoted ? cost : null,
        last_error: quoted ? null : '积分队列报价仍为 0，请核对账号权益后重试'});
      return;
    }
    if (!freeQuote(preview.data?.power)) {
      const cost = preview.data?.power;
      const valid = typeof cost === 'number' && Number.isFinite(cost) && cost >= 0;
      await update(run, {status:valid ? 'waiting_free' : 'service_error',
        estimated_credits:valid ? cost : null});
      return;
    }
    // Actual submission is dispatched through GenerationRunner after preparation.

  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main().catch(async error => {
    const codes = {verify:'RELEASE_INVALID',login:'LOGIN_REQUIRED',upload:'UPLOAD_OR_AUDIT_FAILED',
      estimate:'ESTIMATE_UNAVAILABLE',submit:'SUBMISSION_UNCONFIRMED',poll:'POLL_FAILED',download:'DOWNLOAD_FAILED'};
    const code = error?.code === 'EEXIST' ? 'RUN_LOCK_BUSY'
      : error?.code === 'SUBMISSION_REJECTED' ? 'SUBMISSION_REJECTED'
      : codes[stage] ?? 'ADAPTER_FAILED';
    const {writeFile} = await import('node:fs/promises');
    const run = process.argv[3];
    // 只脱敏长凭证串（token/uuid/签名），保留可诊断的信息如 HTTP 状态、审计结论与出问题的文件。
    const where = error?.path ? ` @ ...${String(error.path).slice(-80)}` : '';
    const detail = `${String(error?.message ?? error)}${where}`.replace(/[A-Za-z0-9_-]{24,}/g, '<redacted>').slice(0, 500);
    if (run && path.isAbsolute(run)) await writeFile(path.join(run,'records/executor-error.json'),
      JSON.stringify({code,stage,detail,message:'LibTV stage did not complete; credentials and raw responses omitted.'}));
    console.error(JSON.stringify({code,stage,detail}));
    process.exitCode=1;
  });
}
