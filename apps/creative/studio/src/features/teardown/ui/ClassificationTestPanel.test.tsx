import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/shared/api/types';
import { ClassificationTestPanel } from './ClassificationTestPanel';

const { settingsMock, testMock, saveMock, listMock } = vi.hoisted(() => ({
  settingsMock: vi.fn(),
  testMock: vi.fn(),
  saveMock: vi.fn(),
  listMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/classification.api', () => ({
  mixcutClassificationApi: {
    classificationSettings: settingsMock,
    classificationTest: testMock,
    saveClassificationSettings: saveMock,
  },
}));
/* 素材列表是**读**：面板用它挑样本；写素材库的接口故意一个都没 mock ——
   测试若不小心写库会直接炸成 undefined，而不是悄悄成功。 */
vi.mock('@app/entities/mixcut/api/mixcut.api', () => ({
  mixcutApi: { list: listMock },
}));

const VIDEO_MODELS = [{ id: 'primary/qwen-vl', label: 'primary/qwen-vl · qwen-vl' }];

const ASSETS = [
  {
    id: 'ref-rain',
    libraryAssetId: 'lib-rain',
    name: '雨天街道.mp4',
    kind: 'video',
    durationSec: 12.5,
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T09:00:00Z',
  },
  {
    id: 'ref-sun',
    libraryAssetId: 'lib-sun',
    name: '晴天海边.mp4',
    kind: 'video',
    durationSec: 20,
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T09:10:00Z',
  },
  {
    // 素材列表里会有图片：分类测试只接受视频，样本列表不该把它列出来。
    id: 'ref-cover',
    libraryAssetId: 'lib-cover',
    name: '封面图.png',
    kind: 'image',
    durationSec: null,
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T09:20:00Z',
  },
];

const SETTINGS = {
  model: 'primary/qwen-vl',
  systemPrompt: '你是分类助手。',
  userPromptTemplate: '用户指令模板：{{asset_name}} / {{duration_sec}}',
  temperature: 0.2,
  maxTokens: 1024,
  timeoutSec: 120,
  budgetSec: 180,
  extraParams: { top_p: 0.9 },
  customized: true,
};

const OK_RESULT = {
  ok: true,
  model: 'primary/qwen-vl',
  result: {
    categoryId: 'cat-rain',
    categoryName: '雨景',
    tagIds: ['tag-night'],
    tagNames: ['雨夜'],
    confidence: 0.82,
    reason: '画面是雨夜街道',
  },
  rawResponse: '{"categoryId":"cat-rain","tagIds":["tag-night"]}',
  finishReason: 'stop',
  usage: { promptTokens: 1200, completionTokens: 60, totalTokens: 1260 },
  elapsedMs: 3210,
  error: '',
};

const PARSE_FAIL = {
  ok: false,
  model: 'primary/qwen-vl',
  result: null,
  rawResponse: '抱歉，我无法判断这条素材。',
  finishReason: 'length',
  usage: { promptTokens: 900, completionTokens: 12, totalTokens: 912 },
  elapsedMs: 900,
  error: '模型回复里没有 JSON 对象；请检查提示词或换一个模型',
};

function renderPanel(
  videoModels: { id: string; label: string }[] = VIDEO_MODELS,
  allModelIds: string[] = Array.from(
    new Set([SETTINGS.model, ...videoModels.map((model) => model.id)]),
  ),
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ClassificationTestPanel videoModels={videoModels} allModelIds={allModelIds} />
    </QueryClientProvider>,
  );
}

async function pickAsset(user: ReturnType<typeof userEvent.setup>, name: RegExp) {
  await user.click(await screen.findByRole('button', { name }));
}

beforeEach(() => {
  vi.clearAllMocks();
  settingsMock.mockResolvedValue(SETTINGS);
  testMock.mockResolvedValue(OK_RESULT);
  saveMock.mockResolvedValue(SETTINGS);
  listMock.mockResolvedValue({ items: ASSETS, total: 3, page: 1, pageSize: 20 });
});

describe('素材分类测试面板', () => {
  it('模型下拉只列视频模型，表单预填生产配置', async () => {
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    expect(screen.getByLabelText('用户指令模板')).toHaveValue(
      '用户指令模板：{{asset_name}} / {{duration_sec}}',
    );
    expect(screen.getByLabelText('模型')).toHaveValue('primary/qwen-vl');
    expect(screen.getByLabelText('temperature')).toHaveValue(0.2);
    expect(screen.getByLabelText('max tokens')).toHaveValue(1024);
    expect(screen.getByLabelText('单次超时（秒）')).toHaveValue(120);
    expect(screen.getByLabelText('总预算（秒）')).toHaveValue(180);
    await userEvent.setup().click(screen.getByText('额外参数（JSON）'));
    expect(screen.getByLabelText('额外参数（JSON）')).toHaveValue(
      JSON.stringify({ top_p: 0.9 }, null, 2),
    );

    const modelSelect = screen.getByLabelText('模型');
    const values = within(modelSelect)
      .getAllByRole('option')
      .map((option) => option.getAttribute('value'));
    expect(values).toEqual(['', 'primary/qwen-vl']);
  });

  it('生产配置的模型已被删除时不再塞回下拉，并提示重选', async () => {
    settingsMock.mockResolvedValue({ ...SETTINGS, model: 'stub/deleted' });
    renderPanel(VIDEO_MODELS, ['primary/qwen-vl']);

    expect(await screen.findByText('生产配置里的模型已不存在')).toBeInTheDocument();
    const values = within(screen.getByLabelText('模型'))
      .getAllByRole('option')
      .map((option) => option.getAttribute('value'));
    expect(values).toEqual(['', 'primary/qwen-vl']);
    expect(values).not.toContain('stub/deleted');
  });

  it('没有视频模型时禁用运行并说明原因', async () => {
    renderPanel([]);
    expect(screen.getByRole('button', { name: '运行测试' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '覆盖生产配置' })).toBeDisabled();
    expect(screen.getByText(/还没有标记「视频」能力的模型/)).toBeInTheDocument();
  });

  it('运行测试：提交临时参数，展示类别/标签、原始响应、用量与耗时', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    await pickAsset(user, /雨天街道/);
    expect(await screen.findByText(/已选/)).toHaveTextContent('雨天街道.mp4');
    expect(screen.getByText(/已选/)).toHaveTextContent('12.5s');

    await user.click(screen.getByRole('button', { name: '运行测试' }));

    await waitFor(() =>
      expect(testMock).toHaveBeenCalledWith({
        assetId: 'ref-rain',
        modelId: 'primary/qwen-vl',
        fallbackModel: '',
        systemPrompt: '你是分类助手。',
        userPromptTemplate: '用户指令模板：{{asset_name}} / {{duration_sec}}',
        temperature: 0.2,
        maxTokens: 1024,
        timeoutSec: 120,
        budgetSec: 180,
        extraParams: { top_p: 0.9 },
      }),
    );
    expect(await screen.findByText('解析成功')).toBeInTheDocument();
    expect(screen.getByText('雨景')).toBeInTheDocument();
    expect(screen.getByText('雨夜')).toBeInTheDocument();
    expect(screen.getByText('0.82')).toBeInTheDocument();
    expect(screen.getByText('理由：画面是雨夜街道')).toBeInTheDocument();
    expect(
      screen.getByText(OK_RESULT.rawResponse, { selector: 'pre' }),
    ).toBeInTheDocument();
    expect(screen.getByText('stop')).toBeInTheDocument();
    expect(screen.getByText('1200 / 60（合计 1260）')).toBeInTheDocument();
    expect(screen.getByText('3210 ms')).toBeInTheDocument();

    // 测试只调用分类测试接口：没有保存生产配置，也没有写素材库的调用可走。
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('样本素材只列视频，图片不出现', async () => {
    renderPanel();
    expect(await screen.findByText('雨天街道.mp4')).toBeInTheDocument();
    expect(screen.getByText('晴天海边.mp4')).toBeInTheDocument();
    expect(screen.queryByText('封面图.png')).not.toBeInTheDocument();
  });

  it('运行测试允许总预算小于单次超时（预算就是后端 deadline）', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    await user.clear(screen.getByLabelText('总预算（秒）'));
    await user.type(screen.getByLabelText('总预算（秒）'), '60');
    await pickAsset(user, /雨天街道/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));

    await waitFor(() =>
      expect(testMock).toHaveBeenCalledWith(
        expect.objectContaining({ timeoutSec: 120, budgetSec: 60 }),
      ),
    );
    // 保存规则不搬到运行侧：既不改值，也不报错。
    expect(screen.queryByText('操作失败')).not.toBeInTheDocument();
    expect(screen.getByLabelText('总预算（秒）')).toHaveValue(60);
  });

  it('运行测试不按保存上限拒绝超长 prompt', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    const prompt = screen.getByLabelText('System prompt');
    await user.clear(prompt);
    await user.click(prompt);
    const longPrompt = '分'.repeat(20_001);
    await user.paste(longPrompt);
    await pickAsset(user, /雨天街道/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));

    await waitFor(() =>
      expect(testMock).toHaveBeenCalledWith(
        expect.objectContaining({ systemPrompt: longPrompt }),
      ),
    );
    expect(screen.queryByText('操作失败')).not.toBeInTheDocument();
  });

  it('用量与耗时缺失时显示「—」而不是 0', async () => {
    testMock.mockResolvedValue({
      ...OK_RESULT,
      usage: undefined,
      elapsedMs: undefined,
    });
    const user = userEvent.setup();
    renderPanel();
    await pickAsset(user, /雨天街道/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));

    expect(await screen.findByText('解析成功')).toBeInTheDocument();
    expect(screen.getByText('tokens').closest('div')).toHaveTextContent(/^tokens—$/);
    expect(screen.getByText('耗时').closest('div')).toHaveTextContent(/^耗时—$/);
  });

  it('解析失败时同时显示原始响应与解析原因', async () => {
    testMock.mockResolvedValue(PARSE_FAIL);
    const user = userEvent.setup();
    renderPanel();
    await pickAsset(user, /晴天海边/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));

    expect(await screen.findByText('解析失败')).toBeInTheDocument();
    expect(screen.getByText(PARSE_FAIL.error)).toBeInTheDocument();
    expect(screen.getByText(PARSE_FAIL.rawResponse)).toBeInTheDocument();
    expect(screen.getByText('length')).toBeInTheDocument();
    // 解析失败时没有类别/标签可展示，但不能留空让人以为页面坏了。
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
  });

  it('上游 429 的 message 原样展示，且不保存生产配置', async () => {
    const message = '上游网关返回 429：请求过于频繁，请稍后重试';
    testMock.mockRejectedValue(new ApiError(message, 42900));
    const user = userEvent.setup();
    renderPanel();
    await pickAsset(user, /雨天街道/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));

    expect(await screen.findByText('测试失败')).toBeInTheDocument();
    expect(screen.getByText(message)).toBeInTheDocument();
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('覆盖生产配置：总预算钳到不小于单次超时，提示说明改了什么', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    await user.clear(screen.getByLabelText('总预算（秒）'));
    await user.type(screen.getByLabelText('总预算（秒）'), '60');
    saveMock.mockResolvedValue({ ...SETTINGS, budgetSec: 120 });

    await user.click(screen.getByRole('button', { name: '覆盖生产配置' }));

    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith({
        model: 'primary/qwen-vl',
        fallbackModel: '',
        systemPrompt: '你是分类助手。',
        userPromptTemplate: '用户指令模板：{{asset_name}} / {{duration_sec}}',
        temperature: 0.2,
        maxTokens: 1024,
        timeoutSec: 120,
        budgetSec: 120,
        extraParams: { top_p: 0.9 },
      }),
    );
    expect(await screen.findByText(/总预算按「不小于单次超时」钳到 120 秒/)).toBeInTheDocument();
    expect(screen.getByLabelText('总预算（秒）')).toHaveValue(120);
    // 保存不跑测试：这两个动作互不放行。
    expect(testMock).not.toHaveBeenCalled();
  });

  it('备用模型随测试提交：只列其它视频模型，不与主模型相同', async () => {
    const user = userEvent.setup();
    const models = [
      ...VIDEO_MODELS,
      { id: 'primary/qwen-vl-2', label: 'primary/qwen-vl-2 · qwen-vl-2' },
    ];
    renderPanel(models);
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    const fallback = screen.getByLabelText('备用模型（可选）') as HTMLSelectElement;
    expect(
      within(fallback).getByRole('option', { name: /primary\/qwen-vl-2/ }),
    ).toBeInTheDocument();
    expect(within(fallback).queryByRole('option', { name: /qwen-vl ·/ })).toBeNull();
    await user.selectOptions(fallback, 'primary/qwen-vl-2');
    await pickAsset(user, /雨天街道/);
    testMock.mockResolvedValue(OK_RESULT);
    await user.click(screen.getByRole('button', { name: '运行测试' }));
    await waitFor(() =>
      expect(testMock).toHaveBeenCalledWith(
        expect.objectContaining({
          modelId: 'primary/qwen-vl',
          fallbackModel: 'primary/qwen-vl-2',
        }),
      ),
    );
  });

  it('额外参数必须是 JSON 对象，否则不提交', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    await user.click(screen.getByText('额外参数（JSON）'));
    const extra = screen.getByLabelText('额外参数（JSON）');
    await user.clear(extra);
    await user.click(extra);
    await user.paste('[1,2]');
    await user.click(screen.getByRole('button', { name: '覆盖生产配置' }));

    expect(await screen.findByText(/必须是 JSON 对象/)).toBeInTheDocument();
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('system prompt 超过 20000 字时拒绝保存', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('System prompt')).toHaveValue('你是分类助手。'),
    );
    const prompt = screen.getByLabelText('System prompt');
    await user.clear(prompt);
    await user.click(prompt);
    await user.paste('分'.repeat(20_001));
    await user.click(screen.getByRole('button', { name: '覆盖生产配置' }));

    expect(await screen.findByText(/System prompt 最多 20000 字/)).toBeInTheDocument();
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('修改用户指令模板后运行测试与保存都会带上新模板', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('用户指令模板')).toHaveValue(
        '用户指令模板：{{asset_name}} / {{duration_sec}}',
      ),
    );
    const box = screen.getByLabelText('用户指令模板');
    await user.clear(box);
    await user.click(box);
    await user.paste('只看前 3 秒：{{asset_name}}');

    await pickAsset(user, /雨天街道/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));
    await waitFor(() =>
      expect(testMock).toHaveBeenCalledWith(
        expect.objectContaining({ userPromptTemplate: '只看前 3 秒：{{asset_name}}' }),
      ),
    );

    await user.click(screen.getByRole('button', { name: '覆盖生产配置' }));
    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith(
        expect.objectContaining({ userPromptTemplate: '只看前 3 秒：{{asset_name}}' }),
      ),
    );
  });

  it('用户指令模板包含未知占位符时本地拦截，不发请求', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('用户指令模板')).toHaveValue(
        '用户指令模板：{{asset_name}} / {{duration_sec}}',
      ),
    );
    const box = screen.getByLabelText('用户指令模板');
    await user.clear(box);
    await user.click(box);
    await user.paste('坏占位符 {{nope}}');
    await pickAsset(user, /雨天街道/);
    await user.click(screen.getByRole('button', { name: '运行测试' }));
    expect(await screen.findByText(/未知占位符/)).toBeInTheDocument();
    expect(testMock).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '覆盖生产配置' }));
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('用户指令模板为空时拒绝保存生产配置', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() =>
      expect(screen.getByLabelText('用户指令模板')).toHaveValue(
        '用户指令模板：{{asset_name}} / {{duration_sec}}',
      ),
    );
    await user.clear(screen.getByLabelText('用户指令模板'));
    await user.click(screen.getByRole('button', { name: '覆盖生产配置' }));
    expect(await screen.findByText(/用户指令模板不能为空/)).toBeInTheDocument();
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('搜索样本素材按关键词请求素材列表', async () => {
    const user = userEvent.setup();
    renderPanel();
    await waitFor(() => expect(listMock).toHaveBeenCalled());
    await user.type(screen.getByLabelText('搜索样本素材'), '雨');
    await waitFor(() =>
      expect(listMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: '雨', pageSize: 20 }),
      ),
    );
  });
});
