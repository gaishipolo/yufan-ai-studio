import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createTestQueryClient } from '@/test/query-client';
import { ApiError } from '@/shared/api/types';
import type { AsrProviderOut, AsrProvidersOut } from '@/shared/api/schema';
import AsrConfigPage from './AsrConfigPage';

vi.setConfig({ testTimeout: 30_000 });

const { listMock, saveMock, removeMock, chainMock, access } = vi.hoisted(() => ({
  listMock: vi.fn(),
  saveMock: vi.fn(),
  removeMock: vi.fn(),
  chainMock: vi.fn(),
  access: { canWrite: true },
}));

vi.mock('@/entities/asr/api/asr-config.api', () => ({
  asrConfigApi: {
    list: listMock,
    save: saveMock,
    remove: removeMock,
    saveChain: chainMock,
  },
}));
vi.mock('@/shared/access/use-access', () => ({ useCan: () => access.canWrite }));

const minimax: AsrProviderOut = {
  name: 'minimax',
  source: 'database',
  config: {
    model: 'asr-1.0',
    mode: 'sync',
    url: 'https://api.minimax.cn/v1/speech_to_text',
    method: 'POST',
    headers: { 'X-Trace': 'on' },
    authHeader: 'Authorization',
    authPrefix: 'Bearer ',
    contentType: 'multipart',
    formFields: { model: '{{model}}' },
    fileField: 'file',
    language: 'zh',
    timeoutSec: 90,
    maxDurationSec: 500,
    maxBytes: 52428800,
    textPath: 'text',
    segmentsPath: 'segments',
    segmentText: 'text',
    segmentStart: 'start',
    segmentEnd: 'end',
    timeUnit: 'sec',
  },
  available: true,
  apiKeyConfigured: true,
  apiKeyMasked: 'sk-***123',
};

const qwen: AsrProviderOut = {
  name: 'qwen',
  source: 'environment',
  config: {
    model: 'qwen-audio-asr',
    mode: 'async',
    url: 'https://example.com/submit',
  },
  available: false,
  reason: '密钥无效',
  apiKeyConfigured: false,
};

function listData(overrides: Partial<AsrProvidersOut> = {}): AsrProvidersOut {
  return {
    providers: [],
    chain: [],
    status: {},
    local: { available: true },
    ...overrides,
  };
}

function renderPage() {
  const client = createTestQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <AsrConfigPage />
    </QueryClientProvider>,
  );
}

describe('ASR 配置页', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    access.canWrite = true;
    listMock.mockResolvedValue(listData());
    saveMock.mockResolvedValue(minimax);
    removeMock.mockResolvedValue(listData());
    chainMock.mockResolvedValue(listData());
  });

  it('无供应商时显示加载中与空态', async () => {
    renderPage();
    expect(screen.getByText('加载中…')).toBeInTheDocument();
    expect(await screen.findByText(/还没有云端供应商/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '默认供应商与降级顺序' })).toBeInTheDocument();
    expect(screen.getByText('未配置')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /新增供应商/ })).toBeInTheDocument();
  });

  it('展示供应商卡片、降级链、当前生效与最近降级记录', async () => {
    listMock.mockResolvedValue(
      listData({
        providers: [
          minimax,
          qwen,
          {
            name: 'broken',
            source: 'database',
            available: false,
            reason: '配置损坏',
            configError: 'missing model',
          },
        ],
        chain: ['minimax', 'qwen', 'local'],
        status: { provider: 'minimax', available: true },
        local: { available: true },
        recentFallbacks: [
          { at: '2026-12-23T10:00:00Z', provider: 'qwen', error: '超时' },
          { at: '2026-12-23T10:05:00Z', provider: 'minimax', error: '429' },
        ],
      }),
    );
    renderPage();

    const card = await screen.findByRole('region', { name: '语音识别供应商 minimax' });
    expect(within(card).getByRole('heading', { name: 'minimax' })).toBeInTheDocument();
    expect(within(card).getByText('同步')).toBeInTheDocument();
    expect(within(card).getByText('可用')).toBeInTheDocument();
    expect(within(card).getByText('https://api.minimax.cn/v1/speech_to_text')).toBeInTheDocument();
    expect(within(card).getByText('asr-1.0')).toBeInTheDocument();
    expect(within(card).getByText('sk-***123')).toBeInTheDocument();
    expect(within(card).getByText('500 秒 · 50 MB')).toBeInTheDocument();

    const qwenCard = screen.getByRole('region', { name: '语音识别供应商 qwen' });
    expect(within(qwenCard).getByText('异步')).toBeInTheDocument();
    expect(within(qwenCard).getByText('环境变量')).toBeInTheDocument();
    expect(within(qwenCard).getByText('不可用')).toBeInTheDocument();
    expect(within(qwenCard).getByText('密钥无效')).toBeInTheDocument();
    expect(within(qwenCard).getByText('未配置')).toBeInTheDocument();
    expect(within(qwenCard).getByText('不限时长 · 不限大小')).toBeInTheDocument();

    const brokenCard = screen.getByRole('region', { name: '语音识别供应商 broken' });
    expect(within(brokenCard).getByText('配置有误：missing model')).toBeInTheDocument();
    expect(within(brokenCard).getByText('未配置接口地址')).toBeInTheDocument();
    expect(within(brokenCard).getByText('—')).toBeInTheDocument();
    expect(within(brokenCard).getByText('未配置')).toBeInTheDocument();

    const chain = screen.getByRole('region', { name: '默认供应商与降级顺序' });
    expect(chain).toHaveTextContent('当前生效：');
    expect(chain).toHaveTextContent('minimax · 可用');
    expect(within(chain).getByText('默认')).toBeInTheDocument();
    expect(within(chain).getByText('降级 1')).toBeInTheDocument();
    expect(within(chain).getByText('降级 2')).toBeInTheDocument();
    expect(within(chain).getByText('minimax（asr-1.0）')).toBeInTheDocument();
    expect(within(chain).getByText('qwen（qwen-audio-asr）')).toBeInTheDocument();
    expect(within(chain).getByText('本地 faster-whisper')).toBeInTheDocument();
    expect(within(chain).getByText('不可用：密钥无效')).toBeInTheDocument();
    expect(within(chain).getByText('最近降级记录')).toBeInTheDocument();
    expect(within(chain).getByText('429')).toBeInTheDocument();
    expect(within(chain).getByText('超时')).toBeInTheDocument();
  });

  it('降级链配置有误或未知供应商时给出提示', async () => {
    listMock.mockResolvedValue(
      listData({
        chain: ['ghost', 'local'],
        chainError: 'ASR_CHAIN 含未知供应商',
        local: { available: false, reason: '模型未安装' },
        status: { provider: 'ghost', available: false, reason: '不存在' },
      }),
    );
    renderPage();
    await screen.findByText(/当前降级顺序配置有误/);
    const chain = screen.getByRole('region', { name: '默认供应商与降级顺序' });
    expect(chain).toHaveTextContent('当前降级顺序配置有误：ASR_CHAIN 含未知供应商');
    expect(chain).toHaveTextContent('ghost · 不可用（不存在）');
    const ol = await waitFor(() => {
      const el = chain.querySelector('ol');
      if (!el) throw new Error('降级链列表尚未渲染');
      return el as HTMLElement;
    });
    expect(within(ol).getByText('ghost')).toBeInTheDocument();
    expect(within(chain).getByText('不可用：原因未知')).toBeInTheDocument();
    expect(within(chain).getByText('不可用：模型未安装')).toBeInTheDocument();
    expect(within(chain).getByRole('button', { name: '从降级链移除 local' })).toBeDisabled();
  });

  it('没有写权限时隐藏全部写操作', async () => {
    access.canWrite = false;
    listMock.mockResolvedValue(
      listData({
        providers: [minimax],
        chain: ['minimax'],
        status: { provider: 'minimax', available: true },
      }),
    );
    renderPage();
    await screen.findByRole('region', { name: '语音识别供应商 minimax' });
    expect(screen.queryByRole('button', { name: /新增供应商/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /保存降级顺序/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '编辑' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '删除供应商 minimax' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /上移|下移|从降级链移除/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /加进降级顺序/ })).not.toBeInTheDocument();
  });

  it('按预设新增供应商并提交完整配置', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /新增供应商/ }));
    expect(await screen.findByText('新增语音识别供应商')).toBeInTheDocument();

    // 选占位项不会改动表单
    await user.selectOptions(screen.getByLabelText('预设（仅用于填表）'), '');
    expect(screen.getByLabelText(/供应商名/)).toHaveValue('');

    await user.selectOptions(screen.getByLabelText('预设（仅用于填表）'), 'qwen-sync');
    expect(screen.getByLabelText(/供应商名/)).toHaveValue('qwen');
    expect(screen.getByLabelText(/模型名/)).toHaveValue('qwen-audio-3.1-asr-flash');
    expect(screen.getByLabelText(/接口地址/)).toHaveValue(
      'https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/aigc/multimodal-generation/generation',
    );
    expect(screen.getByLabelText('JSON 请求体模板')).toBeInTheDocument();
    expect(screen.queryByLabelText(/文件字段名/)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/供应商名/), { target: { value: '  Qwen2  ' } });
    fireEvent.change(screen.getByLabelText('API Key'), { target: { value: 'sk-new' } });
    fireEvent.change(screen.getByLabelText('默认语种'), { target: { value: 'zh' } });
    fireEvent.change(screen.getByLabelText(/单次最长时长/), { target: { value: '300' } });
    fireEvent.change(screen.getByLabelText('额外请求头'), {
      target: { value: '{"X-Test": "1"}' },
    });

    await user.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(1));
    expect(saveMock.mock.calls[0]![0]).toMatchObject({
      name: 'qwen2',
      apiKey: 'sk-new',
      config: {
        model: 'qwen-audio-3.1-asr-flash',
        mode: 'sync',
        url: 'https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/aigc/multimodal-generation/generation',
        method: 'POST',
        headers: { 'X-Test': '1' },
        authHeader: 'Authorization',
        authPrefix: 'Bearer ',
        contentType: 'json',
        formFields: {},
        fileField: 'file',
        language: 'zh',
        timeoutSec: 120,
        maxDurationSec: 300,
        maxBytes: 0,
        textPath: 'output.text',
        segmentsPath: 'output.sentence.words',
        segmentText: 'text',
        segmentStart: 'begin_time',
        segmentEnd: 'end_time',
        timeUnit: 'ms',
        pollHeaders: {},
        successValues: ['SUCCEEDED'],
        failureValues: ['FAILED', 'CANCELED'],
        pollIntervalSec: 3,
        pollTimeoutSec: 300,
      },
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('multipart 预设与同步/异步切换展示对应字段', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /新增供应商/ }));
    await screen.findByText('新增语音识别供应商');

    await user.selectOptions(screen.getByLabelText('预设（仅用于填表）'), 'qwen-async');
    expect(screen.getByLabelText(/提交任务地址/)).toBeInTheDocument();
    expect(screen.getByLabelText(/任务 id 字段路径/)).toBeInTheDocument();
    expect(screen.getByLabelText(/状态字段路径/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('预设（仅用于填表）'), 'minimax');
    // 切换预设保留已填的供应商名
    expect(screen.getByLabelText(/供应商名/)).toHaveValue('qwen_async');
    expect(screen.getByLabelText(/接口地址/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/任务 id 字段路径/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/文件字段名/)).toHaveValue('file');
    expect(screen.getByLabelText('表单字段')).toHaveValue(
      JSON.stringify({ model: '{{model}}', response_format: 'verbose_json' }, null, 2),
    );

    await user.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(1));
    expect(saveMock.mock.calls[0]![0]).toMatchObject({
      name: 'qwen_async',
      apiKey: '',
      config: {
        model: 'asr-1.0',
        mode: 'sync',
        url: 'https://api.minimax.cn/v1/speech_to_text',
        contentType: 'multipart',
        formFields: { model: '{{model}}', response_format: 'verbose_json' },
        fileField: 'file',
        textPath: 'text',
        segmentsPath: 'segments',
        timeUnit: 'sec',
        maxDurationSec: 500,
        maxBytes: 52428800,
        bodyTemplate: '',
        successValues: ['SUCCEEDED'],
        failureValues: ['FAILED', 'CANCELED'],
      },
    });
  });

  it('编辑已有供应商：回填配置、切换异步与 JSON 请求体后保存', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue(
      listData({
        providers: [minimax],
        chain: ['minimax'],
        status: { provider: 'minimax', available: true },
      }),
    );
    renderPage();
    const card = await screen.findByRole('region', { name: '语音识别供应商 minimax' });
    await user.click(within(card).getByRole('button', { name: '编辑' }));
    expect(await screen.findByText('编辑语音识别供应商')).toBeInTheDocument();

    expect(screen.getByLabelText(/供应商名/)).toBeDisabled();
    expect(screen.getByLabelText(/供应商名/)).toHaveValue('minimax');
    expect(screen.getByLabelText('API Key')).toHaveAttribute('placeholder', 'sk-***123');
    expect(screen.getByLabelText(/模型名/)).toHaveValue('asr-1.0');
    expect(screen.getByLabelText(/请求超时/)).toHaveValue(90);
    expect(screen.getByLabelText(/单次最大字节/)).toHaveValue(52428800);
    expect(screen.getByLabelText('额外请求头')).toHaveValue(JSON.stringify({ 'X-Trace': 'on' }, null, 2));
    expect(screen.getByLabelText('默认语种')).toHaveValue('zh');
    expect(screen.getByLabelText(/文件字段名/)).toHaveValue('file');
    expect(screen.getByLabelText('表单字段')).toHaveValue(JSON.stringify({ model: '{{model}}' }, null, 2));
    expect(screen.getByLabelText(/逐句列表字段路径/)).toHaveValue('segments');
    expect(screen.getByLabelText(/开始时间字段/)).toHaveValue('start');
    expect(screen.getByLabelText(/结束时间字段/)).toHaveValue('end');

    await user.selectOptions(screen.getByLabelText('请求体类型'), 'json');
    expect(screen.queryByLabelText(/文件字段名/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('JSON 请求体模板'), {
      target: { value: '{"model":"{{model}}"}' },
    });

    await user.selectOptions(screen.getByLabelText('模式'), 'async');
    expect(screen.getByLabelText(/提交任务地址/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/任务 id 字段路径/), {
      target: { value: 'output.task_id' },
    });
    fireEvent.change(screen.getByLabelText(/状态字段路径/), {
      target: { value: 'output.task_status' },
    });
    fireEvent.change(screen.getByLabelText(/查询地址/), {
      target: { value: 'https://example.com/tasks/{{task_id}}' },
    });
    await user.selectOptions(screen.getByLabelText('查询方法'), 'POST');
    fireEvent.change(screen.getByLabelText('查询请求头'), {
      target: { value: '{"X-Poll": "1"}' },
    });
    fireEvent.change(screen.getByLabelText(/成功状态值/), {
      target: { value: 'SUCCEEDED, OK' },
    });
    fireEvent.change(screen.getByLabelText(/失败状态值/), {
      target: { value: 'FAILED，CANCELED' },
    });
    fireEvent.change(screen.getByLabelText(/结果地址字段路径/), {
      target: { value: 'output.results[0].transcription_url' },
    });
    fireEvent.change(screen.getByLabelText(/轮询间隔/), { target: { value: '0.5' } });
    await user.selectOptions(screen.getByLabelText('时间单位'), 'ms');
    fireEvent.change(screen.getByLabelText(/语种字段路径/), {
      target: { value: 'output.language' },
    });
    fireEvent.change(screen.getByLabelText(/句内文本字段/), { target: { value: 'sentence' } });

    await user.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(1));
    expect(saveMock.mock.calls[0]![0]).toMatchObject({
      name: 'minimax',
      apiKey: '',
      config: {
        model: 'asr-1.0',
        mode: 'async',
        url: 'https://api.minimax.cn/v1/speech_to_text',
        method: 'POST',
        headers: { 'X-Trace': 'on' },
        contentType: 'json',
        bodyTemplate: '{"model":"{{model}}"}',
        formFields: { model: '{{model}}' },
        fileField: 'file',
        language: 'zh',
        timeoutSec: 90,
        maxDurationSec: 500,
        maxBytes: 52428800,
        textPath: 'text',
        segmentsPath: 'segments',
        segmentText: 'sentence',
        segmentStart: 'start',
        segmentEnd: 'end',
        timeUnit: 'ms',
        languagePath: 'output.language',
        taskIdPath: 'output.task_id',
        pollUrl: 'https://example.com/tasks/{{task_id}}',
        pollMethod: 'POST',
        pollHeaders: { 'X-Poll': '1' },
        statusPath: 'output.task_status',
        successValues: ['SUCCEEDED', 'OK'],
        failureValues: ['FAILED', 'CANCELED'],
        resultUrlPath: 'output.results[0].transcription_url',
        pollIntervalSec: 0.5,
        pollTimeoutSec: 300,
      },
    });
  });

  it('表单解析失败时留在弹窗内并提示保存失败', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /新增供应商/ }));
    await screen.findByText('新增语音识别供应商');
    await user.selectOptions(screen.getByLabelText('预设（仅用于填表）'), 'minimax');

    const headers = screen.getByLabelText('额外请求头');
    for (const bad of ['{', '[1]', '{"a": 1}']) {
      fireEvent.change(headers, { target: { value: bad } });
      await user.click(screen.getByRole('button', { name: '保存' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('保存失败，请查看后端日志');
    }
    expect(saveMock).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    fireEvent.change(headers, { target: { value: '{}' } });
    const timeout = screen.getByLabelText(/请求超时/);
    fireEvent.change(timeout, { target: { value: '1e999' } });
    if ((timeout as HTMLInputElement).value === '1e999') {
      await user.click(screen.getByRole('button', { name: '保存' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('保存失败，请查看后端日志');
      expect(saveMock).not.toHaveBeenCalled();
      fireEvent.change(timeout, { target: { value: '120' } });
    }

    await user.click(screen.getByRole('button', { name: '取消' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('保存接口报错按类型展示原因，弹窗保持打开', async () => {
    const user = userEvent.setup();
    saveMock.mockRejectedValueOnce(new ApiError('供应商名重复', 400)).mockRejectedValueOnce(new Error('boom'));
    renderPage();
    await user.click(await screen.findByRole('button', { name: /新增供应商/ }));
    await screen.findByText('新增语音识别供应商');
    await user.selectOptions(screen.getByLabelText('预设（仅用于填表）'), 'openai-compatible');
    expect(screen.getByLabelText(/供应商名/)).toHaveValue('whisper');

    await user.click(screen.getByRole('button', { name: '保存' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('供应商名重复');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '保存' })).toBeEnabled();

    await user.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('保存失败，请查看后端日志'),
    );
  });

  it('删除供应商需二次确认，取消不删、确认后调用删除', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue(
      listData({
        providers: [minimax],
        chain: ['minimax', 'local'],
        status: { provider: 'minimax', available: true },
      }),
    );
    renderPage();
    const card = await screen.findByRole('region', { name: '语音识别供应商 minimax' });

    await user.click(within(card).getByRole('button', { name: '删除供应商 minimax' }));
    expect(await screen.findByText(/删掉该供应商的接口配置与密钥/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '取消' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(removeMock).not.toHaveBeenCalled();

    await user.click(within(card).getByRole('button', { name: '删除供应商 minimax' }));
    expect(await screen.findByText('删除供应商')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '删除' }));
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('minimax'));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('删除失败时展示接口错误或通用提示', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue(
      listData({ providers: [minimax], chain: ['minimax', 'local'], status: {} }),
    );
    removeMock
      .mockRejectedValueOnce(new ApiError('供应商正在使用', 409))
      .mockRejectedValueOnce(new Error('boom'));
    renderPage();
    const card = await screen.findByRole('region', { name: '语音识别供应商 minimax' });

    await user.click(within(card).getByRole('button', { name: '删除供应商 minimax' }));
    await user.click(await screen.findByRole('button', { name: '删除' }));
    expect(await screen.findByText('供应商正在使用')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    await user.click(screen.getByRole('button', { name: '关闭提示' }));
    await waitFor(() => expect(screen.queryByText('供应商正在使用')).not.toBeInTheDocument());

    await user.click(within(card).getByRole('button', { name: '删除供应商 minimax' }));
    await user.click(await screen.findByRole('button', { name: '删除' }));
    expect(await screen.findByText('操作失败，请查看后端日志')).toBeInTheDocument();
  });

  it('调整降级链顺序、增删并保存', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue(
      listData({
        providers: [minimax, qwen],
        chain: ['minimax', 'qwen', 'local'],
        status: { provider: 'minimax', available: true },
        local: { available: true },
      }),
    );
    chainMock.mockResolvedValue(
      listData({ providers: [minimax, qwen], chain: ['qwen', 'minimax', 'local'], status: {} }),
    );
    renderPage();
    await screen.findByText('本地 faster-whisper');
    const chain = screen.getByRole('region', { name: '默认供应商与降级顺序' });
    const order = () =>
      Array.from(chain.querySelectorAll('ol > li code')).map((el) => el.textContent);
    expect(order()).toEqual(['minimax（asr-1.0）', 'qwen（qwen-audio-asr）', '本地 faster-whisper']);
    expect(within(chain).getByRole('button', { name: '上移 minimax' })).toBeDisabled();
    expect(within(chain).getByRole('button', { name: '下移 qwen' })).toBeDisabled();
    expect(within(chain).getByRole('button', { name: '下移 local' })).toBeDisabled();

    await user.click(within(chain).getByRole('button', { name: '下移 minimax' }));
    expect(order()).toEqual(['qwen（qwen-audio-asr）', 'minimax（asr-1.0）', '本地 faster-whisper']);
    expect(within(chain).getByRole('button', { name: '上移 qwen' })).toBeDisabled();
    await user.click(within(chain).getByRole('button', { name: '上移 minimax' }));
    expect(order()).toEqual(['minimax（asr-1.0）', 'qwen（qwen-audio-asr）', '本地 faster-whisper']);

    await user.click(within(chain).getByRole('button', { name: '从降级链移除 qwen' }));
    expect(order()).toEqual(['minimax（asr-1.0）', '本地 faster-whisper']);
    const add = within(chain).getByRole('button', { name: '+ qwen（qwen-audio-asr）' });
    expect(add).toHaveAttribute('title', '把 qwen 加进降级顺序');
    await user.click(add);
    expect(order()).toEqual(['minimax（asr-1.0）', '本地 faster-whisper', 'qwen（qwen-audio-asr）']);
    expect(within(chain).queryByRole('button', { name: /加进降级顺序/ })).not.toBeInTheDocument();

    await user.click(within(chain).getByRole('button', { name: '保存降级顺序' }));
    await waitFor(() =>
      expect(chainMock).toHaveBeenCalledWith(['minimax', 'local', 'qwen']),
    );
    expect(await screen.findByText('默认供应商与降级顺序已保存')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '关闭提示' }));
    await waitFor(() =>
      expect(screen.queryByText('默认供应商与降级顺序已保存')).not.toBeInTheDocument(),
    );

    chainMock.mockRejectedValueOnce(new ApiError('链配置无效', 400)).mockRejectedValueOnce(new Error('boom'));
    await user.click(within(chain).getByRole('button', { name: '保存降级顺序' }));
    expect(await screen.findByText('链配置无效')).toBeInTheDocument();
    await user.click(within(chain).getByRole('button', { name: '保存降级顺序' }));
    expect(await screen.findByText('操作失败，请查看后端日志')).toBeInTheDocument();
  });

  it('加载失败时展示错误提示', async () => {
    listMock.mockRejectedValue(new ApiError('读取配置失败', 500));
    renderPage();
    expect(await screen.findByText('加载失败')).toBeInTheDocument();
    expect(screen.getByText('读取配置失败')).toBeInTheDocument();
    expect(screen.getByText(/还没有云端供应商/)).toBeInTheDocument();
  });
});
