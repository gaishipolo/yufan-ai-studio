import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TeardownDebugPanel } from './TeardownDebugPanel';

const { optionsMock, runMock, saveMock, reportGetMock } = vi.hoisted(() => ({
  optionsMock: vi.fn(),
  runMock: vi.fn(),
  saveMock: vi.fn(),
  reportGetMock: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown-llm.api', () => ({
  teardownLlmApi: {
    options: optionsMock,
    run: runMock,
    saveFeature: saveMock,
  },
}));
vi.mock('@app/entities/teardown/api/teardown.api', () => ({
  teardownApi: { reports: { get: reportGetMock } },
}));

const MODELS = [
  { id: 'minimax/flash', label: 'minimax/flash · flash', capabilities: ['text'] },
  { id: 'primary/vl', label: 'primary/vl · vl', capabilities: ['text', 'image'] },
];

function featureOf(patch: Record<string, unknown>) {
  return {
    key: 'translate',
    label: '外文翻译',
    group: '拆解流水线',
    description: '把外文口播逐句翻译成中文',
    requiresImage: false,
    defaultSystemPrompt: '你是翻译助手。',
    defaultUserPromptTemplate: '默认模板 {{shots_json}}',
    placeholders: ['shots_json'],
    placeholderDocs: [{ name: 'shots_json', description: '默认占位符说明' }],
    defaultTemperature: 0.2,
    defaultMaxTokens: 3000,
    defaultConcurrency: 1,
    model: '',
    systemPrompt: '你是翻译助手。',
    userPromptTemplate: '默认模板 {{shots_json}}',
    temperature: 0.2,
    maxTokens: 3000,
    concurrency: 1,
    customized: false,
    ...patch,
  };
}

const FEATURES = [
  featureOf({
    model: 'minimax/flash',
    systemPrompt: '已保存翻译提示词',
    defaultUserPromptTemplate: '默认翻译模板 {{lines_json}}',
    userPromptTemplate: '已保存翻译模板 {{lines_json}}',
    placeholders: ['lines_json'],
    placeholderDocs: [{ name: 'lines_json', description: '待翻译的台词数组 JSON' }],
    temperature: 0.5,
    maxTokens: 1200,
    customized: true,
  }),
  featureOf({
    key: 'visual',
    label: '逐镜头视觉分析',
    requiresImage: true,
    defaultSystemPrompt: '视觉默认',
    systemPrompt: '视觉默认',
    defaultUserPromptTemplate: '视觉模板 {{shot_fields}}',
    userPromptTemplate: '视觉模板 {{shot_fields}}',
    placeholders: ['shot_fields', 'shot_index'],
    placeholderDocs: [
      { name: 'shot_fields', description: '模板的逐镜头字段定义' },
      { name: 'shot_index', description: '镜头序号（从 1 开始）' },
    ],
    defaultMaxTokens: 2400,
    maxTokens: 2400,
    defaultConcurrency: 6,
    concurrency: 6,
  }),
  featureOf({ key: 'macro', label: '整条综合', defaultMaxTokens: 4000, maxTokens: 4000 }),
  featureOf({ key: 'compare', label: '拆片对比', defaultMaxTokens: 5000, maxTokens: 5000 }),
  featureOf({ key: 'insight', label: 'AI 洞察归纳', defaultMaxTokens: 4000, maxTokens: 4000 }),
  featureOf({ key: 'script', label: '同款脚本 · 脚本正文', defaultMaxTokens: 8000, maxTokens: 8000 }),
  featureOf({
    key: 'prompt',
    label: '同款脚本 · 分镜提示词',
    defaultMaxTokens: 8000,
    maxTokens: 8000,
  }),
];

const RUN_RESULT = {
  ok: true,
  error: '',
  feature: 'translate',
  requestedModel: 'minimax/flash',
  model: 'minimax/flash',
  platformModel: 'minimax/flash',
  systemPrompt: '已保存翻译提示词',
  userPrompt: '已保存翻译模板 ["hello","world"]',
  hasImage: false,
  rawOutput: '{"translations":["你好","世界"]}',
  parsed: { translations: ['你好', '世界'] },
  finishReason: 'stop',
  usage: { promptTokens: 9, completionTokens: 5, totalTokens: 14 },
  latencyMs: 12,
};

function renderPanel() {
  const client = createTestQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <TeardownDebugPanel models={MODELS} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  optionsMock.mockResolvedValue({
    features: FEATURES,
    reports: [{ id: 'rep-1', title: '参考视频', templateName: '内置', shots: 2 }],
    templates: [{ id: 'builtin', name: '参考图式创意拆解' }],
    scripts: [{ id: 'sc-1', reportId: 'rep-12345678', title: '脚本A' }],
  });
  runMock.mockResolvedValue(RUN_RESULT);
  saveMock.mockResolvedValue({
    ...FEATURES[0],
    temperature: 0.7,
    customized: true,
  });
  reportGetMock.mockResolvedValue({
    result: {
      shots: [
        { index: 1, startSec: 0, endSec: 5, transcriptZh: '第一镜' },
        { index: 2, startSec: 5, endSec: 10, transcriptZh: '第二镜' },
      ],
    },
  });
});

describe('创意拆解调试面板', () => {
  it('预填已保存配置，切到视觉功能后只列带图片能力的模型', async () => {
    const user = userEvent.setup();
    renderPanel();
    expect(await screen.findByRole('heading', { name: '创意拆解调试' })).toBeInTheDocument();
    const system = await screen.findByLabelText('System prompt');
    await waitFor(() => expect(system).toHaveValue('已保存翻译提示词'));
    expect(screen.getByLabelText('模型')).toHaveValue('minimax/flash');
    expect(screen.getByLabelText('temperature')).toHaveValue(0.5);
    expect(screen.getByLabelText('max tokens')).toHaveValue(1200);
    expect(screen.getByLabelText('用户指令模板')).toHaveValue('已保存翻译模板 {{lines_json}}');
    expect(screen.getByText('{{lines_json}}', { selector: 'p code' })).toBeInTheDocument();
    expect(screen.getByText('占位符注入说明')).toBeInTheDocument();
    expect(screen.getByText('待翻译的台词数组 JSON')).toBeInTheDocument();
    expect(screen.queryByLabelText('并发数（1–8）')).toBeNull();

    await user.selectOptions(screen.getByLabelText('功能'), 'visual');
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('视觉默认'));
    expect(screen.getByLabelText('用户指令模板')).toHaveValue('视觉模板 {{shot_fields}}');
    expect(screen.getByText('{{shot_fields}}', { selector: 'p code' })).toBeInTheDocument();
    expect(screen.getByText('模板的逐镜头字段定义')).toBeInTheDocument();
    expect(screen.getByText('镜头序号（从 1 开始）')).toBeInTheDocument();
    expect(screen.queryByText('待翻译的台词数组 JSON')).not.toBeInTheDocument();
    expect(screen.getByLabelText('并发数（1–8）')).toHaveValue(6);
    const modelValues = within(screen.getByLabelText('模型'))
      .getAllByRole('option')
      .map((option) => option.getAttribute('value'));
    expect(modelValues).toContain('primary/vl');
    expect(modelValues).not.toContain('minimax/flash');
    expect(screen.getByText(/需要同时标记文本 \+ 图片能力/)).toBeInTheDocument();
  });

  it('运行外文翻译调试：提交样例与参数，并展示原始输出与解析结果', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    const lines = screen.getByLabelText(/待翻译台词/);
    await user.click(lines);
    await user.paste('hello\nworld');
    await user.click(screen.getByRole('button', { name: /运行调试/ }));

    await waitFor(() =>
      expect(runMock).toHaveBeenCalledWith({
        feature: 'translate',
        model: 'minimax/flash',
        systemPrompt: '已保存翻译提示词',
        userPromptTemplate: '已保存翻译模板 {{lines_json}}',
        temperature: 0.5,
        maxTokens: 1200,
        thinking: true,
        lines: ['hello', 'world'],
      }),
    );
    expect(await screen.findByText('模型原始输出')).toBeInTheDocument();
    expect(screen.getByText(RUN_RESULT.rawOutput)).toBeInTheDocument();
    expect(screen.getByText('解析结果（JSON）')).toBeInTheDocument();
    expect(screen.getByText(/tokens：9 \/ 5/)).toBeInTheDocument();
    expect(screen.getByText(/本次调试只调用模型/)).toBeInTheDocument();
  });

  it('保存为生产配置：只提交模型 / 提示词 / 参数，不创建任务', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.clear(screen.getByLabelText('temperature'));
    await user.type(screen.getByLabelText('temperature'), '0.7');
    await user.click(screen.getByRole('button', { name: /保存为生产配置/ }));

    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith('translate', {
        model: 'minimax/flash',
        fallbackModel: '',
        systemPrompt: '已保存翻译提示词',
        userPromptTemplate: '已保存翻译模板 {{lines_json}}',
        temperature: 0.7,
        maxTokens: 1200,
        concurrency: 1,
        thinking: true,
      }),
    );
    expect(await screen.findByText('配置已保存')).toBeInTheDocument();
    expect(runMock).not.toHaveBeenCalled();
  });

  it('逐镜头视觉分析复用报告镜头时提交报告与镜头号；手填模式缺图片不发请求', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.selectOptions(screen.getByLabelText('功能'), 'visual');
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('视觉默认'));

    await user.selectOptions(screen.getByLabelText('拆解报告'), 'rep-1');
    await waitFor(() =>
      expect(
        within(screen.getByLabelText('镜头'))
          .getAllByRole('option')
          .map((option) => option.getAttribute('value')),
      ).toEqual(['1', '2']),
    );
    await user.selectOptions(screen.getByLabelText('镜头'), '2');
    await user.click(screen.getByRole('button', { name: /运行调试/ }));
    await waitFor(() =>
      expect(runMock).toHaveBeenCalledWith({
        feature: 'visual',
        model: '',
        systemPrompt: '视觉默认',
        userPromptTemplate: '视觉模板 {{shot_fields}}',
        temperature: 0.2,
        maxTokens: 2400,
        thinking: true,
        reportId: 'rep-1',
        shotIndex: 2,
      }),
    );

    runMock.mockClear();
    await user.selectOptions(screen.getByLabelText('样例来源'), 'manual');
    await user.click(screen.getByRole('button', { name: /运行调试/ }));
    expect(await screen.findByText('请上传一张图片（jpg / png / webp）')).toBeInTheDocument();
    expect(runMock).not.toHaveBeenCalled();
  });

  it('分镜提示词复用已有脚本草稿时只提交 scriptId', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.selectOptions(screen.getByLabelText('功能'), 'prompt');
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('你是翻译助手。'));
    await user.selectOptions(screen.getByLabelText('脚本草稿'), 'sc-1');
    await user.click(screen.getByRole('button', { name: /运行调试/ }));
    await waitFor(() =>
      expect(runMock).toHaveBeenCalledWith({
        feature: 'prompt',
        model: '',
        systemPrompt: '你是翻译助手。',
        userPromptTemplate: '默认模板 {{shots_json}}',
        temperature: 0.2,
        maxTokens: 8000,
        thinking: true,
        scriptId: 'sc-1',
      }),
    );
  });

  it('恢复默认：把模型、提示词与参数填回代码默认值，不保存也不调用', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    expect(screen.getByLabelText('模型')).toHaveValue('minimax/flash');

    await user.click(screen.getByRole('button', { name: /恢复默认/ }));

    expect(screen.getByLabelText('模型')).toHaveValue('');
    expect(screen.getByLabelText('System prompt')).toHaveValue('你是翻译助手。');
    expect(screen.getByLabelText('用户指令模板')).toHaveValue('默认翻译模板 {{lines_json}}');
    expect(screen.getByLabelText('temperature')).toHaveValue(0.2);
    expect(screen.getByLabelText('max tokens')).toHaveValue(3000);
    expect(saveMock).not.toHaveBeenCalled();
    expect(runMock).not.toHaveBeenCalled();
  });

  it('用户指令模板为空时保存与运行都不发请求', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.clear(screen.getByLabelText('用户指令模板'));
    await user.click(screen.getByRole('button', { name: /保存为生产配置/ }));
    expect(await screen.findByText('用户指令模板不能为空')).toBeInTheDocument();
    expect(saveMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: /运行调试/ }));
    expect(runMock).not.toHaveBeenCalled();
  });

  it('视觉分析可调并发数并随生产配置保存，非 1–8 不发请求', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.selectOptions(screen.getByLabelText('功能'), 'visual');
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('视觉默认'));
    const input = screen.getByLabelText('并发数（1–8）');
    expect(input).toHaveValue(6);
    await user.clear(input);
    await user.type(input, '2');
    await user.click(screen.getByRole('button', { name: /保存为生产配置/ }));
    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith('visual', {
        model: '',
        fallbackModel: '',
        systemPrompt: '视觉默认',
        userPromptTemplate: '视觉模板 {{shot_fields}}',
        temperature: 0.2,
        maxTokens: 2400,
        concurrency: 2,
        thinking: true,
      }),
    );

    saveMock.mockClear();
    const again = screen.getByLabelText('并发数（1–8）');
    await user.clear(again);
    await user.type(again, '9');
    await user.click(screen.getByRole('button', { name: /保存为生产配置/ }));
    expect(await screen.findByText('并发数必须是 1–8 的整数')).toBeInTheDocument();
    expect(saveMock).not.toHaveBeenCalled();
  });


  it('思考开关可关闭并随保存/调试提交', async () => {
    const user = userEvent.setup();
    saveMock.mockResolvedValue({ ...FEATURES[0], thinking: false });
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    const toggle = screen.getByRole('checkbox', { name: /启用思考/ });
    expect(toggle).toBeChecked();
    await user.click(toggle);
    expect(screen.getByRole('checkbox', { name: /关闭思考/ })).not.toBeChecked();
    await user.click(screen.getByRole('button', { name: /保存为生产配置/ }));
    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith(
        'translate',
        expect.objectContaining({ thinking: false }),
      ),
    );
    await user.type(screen.getByLabelText('待翻译台词（一行一句）'), 'hello');
    await user.click(screen.getByRole('button', { name: /运行调试/ }));
    await waitFor(() =>
      expect(runMock).toHaveBeenCalledWith(
        expect.objectContaining({ feature: 'translate', thinking: false }),
      ),
    );
  });

  it('备用模型随生产配置保存：视觉功能只列具备图片能力的模型', async () => {
    const user = userEvent.setup();
    saveMock.mockResolvedValue({ ...FEATURES[1], fallbackModel: 'primary/vl' });
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.selectOptions(screen.getByLabelText('功能'), 'visual');
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('视觉默认'));
    const fallback = screen.getByLabelText('备用模型（可选）');
    expect(within(fallback as HTMLElement).getByRole('option', { name: /primary\/vl/ })).toBeInTheDocument();
    expect(within(fallback as HTMLElement).queryByRole('option', { name: /minimax\/flash/ })).toBeNull();
    await user.selectOptions(fallback, 'primary/vl');
    await user.click(screen.getByRole('button', { name: /保存为生产配置/ }));
    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith(
        'visual',
        expect.objectContaining({ fallbackModel: 'primary/vl' }),
      ),
    );
  });

  it('解析失败也展示原始输出与失败提示', async () => {
    const user = userEvent.setup();
    runMock.mockResolvedValue({
      ...RUN_RESULT,
      ok: false,
      error: '模型返回不是合法 JSON',
      parsed: {},
      rawOutput: 'not json',
    });
    renderPanel();
    await waitFor(() => expect(screen.getByLabelText('System prompt')).toHaveValue('已保存翻译提示词'));
    await user.click(screen.getByLabelText(/待翻译台词/));
    await user.paste('hello');
    await user.click(screen.getByRole('button', { name: /运行调试/ }));
    expect(await screen.findByText('调用或解析失败')).toBeInTheDocument();
    expect(screen.getByText('模型返回不是合法 JSON')).toBeInTheDocument();
    expect(screen.getByText('not json')).toBeInTheDocument();
  });
});
