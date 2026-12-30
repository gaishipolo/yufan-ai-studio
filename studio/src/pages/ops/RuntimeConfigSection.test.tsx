import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import RuntimeConfigSection from './RuntimeConfigSection';

const { configMock, updateMock } = vi.hoisted(() => ({
  configMock: vi.fn(),
  updateMock: vi.fn(),
}));
vi.mock('@/entities/model/api/driver.api', () => ({
  driverApi: { config: configMock, updateConfig: updateMock },
}));

function renderSection() {
  const client = createTestQueryClient();  return render(
    <QueryClientProvider client={client}>
      <RuntimeConfigSection />
    </QueryClientProvider>,
  );
}

const secret = {
  key: 'GRSAI_API_KEY',
  label: 'GRSAI 密钥',
  group: '供应商接入',
  secret: true,
  value: '',
  configured: true,
  fingerprint: 'abcd1234',
  masked: 'sk-H***cdef',
  source: 'database',
  editable: true,
};
const whitelist = {
  key: 'IMAGE_ASSET_ALLOWED_HOSTS',
  label: '成图 CDN 白名单',
  group: '白名单',
  secret: false,
  value: 'cos.example.com',
  configured: true,
  source: 'database',
  editable: true,
};
const missingRequired = {
  key: 'LIBRARY_INGEST_ALLOWED_HOSTS',
  label: '素材入库来源白名单',
  group: '白名单',
  secret: false,
  value: '',
  configured: false,
  source: 'database',
  editable: true,
  required: true,
};
const toggle = {
  key: 'LIBTV_FREE_QUEUE_ENABLED',
  label: 'LibTV 免费队列',
  group: '功能开关',
  secret: false,
  value: 'false',
  configured: false,
  source: 'database',
  editable: true,
  inputType: 'boolean',
};
const fromEnv = {
  key: 'AGNES_API_KEY',
  label: 'AGNES 密钥',
  group: '供应商接入',
  secret: true,
  value: '',
  configured: true,
  source: 'environment',
  editable: false,
};

describe('运维页 · 运行时配置', () => {
  beforeEach(() => {
    configMock.mockReset().mockResolvedValue({
      items: [whitelist, secret, fromEnv, missingRequired, toggle],
      groups: ['白名单', '供应商接入', '功能开关'],
      envFile: 'var/prod-8081.env',
    });
    updateMock.mockReset().mockResolvedValue({ updated: ['IMAGE_ASSET_ALLOWED_HOSTS'] });
  });

  it('非密钥项回填当前生效值，页面能看出现在配的是什么', async () => {
    renderSection();
    expect(screen.getByText(/数据库 · 保存后约 1–2 秒全副本生效/)).toBeInTheDocument();
    const input = await screen.findByRole('textbox', { name: '成图 CDN 白名单' });
    // 输入框先以空值渲染，当前值在 effect 里回填；不能抢在 effect 前断言。
    await waitFor(() => expect(input).toHaveValue('cos.example.com'));
    expect(screen.getByRole('button', { name: '保存配置' })).toBeDisabled();
  });

  it('密钥掩码就在输入框里，值仍为空（输入即覆盖）', async () => {
    renderSection();
    const input = await screen.findByLabelText('GRSAI 密钥');
    await waitFor(() =>
      expect(input).toHaveAttribute('placeholder', 'sk-H***cdef'),
    );
    expect(input).toHaveValue('');
  });

  it('环境变量注入的项置灰，原因在 title 里而不是常驻小字', async () => {
    renderSection();
    const input = await screen.findByLabelText('AGNES 密钥');
    await waitFor(() => expect(input).toBeDisabled());
    expect(input).toHaveAttribute('title', expect.stringContaining('进程环境变量'));
    expect(screen.queryByText(/页面改不了/)).not.toBeInTheDocument();
  });

  it('保存只提交有改动的值，空输入不把密钥清掉', async () => {
    const user = userEvent.setup();
    renderSection();
    const input = await screen.findByRole('textbox', { name: '成图 CDN 白名单' });
    await waitFor(() => expect(input).toHaveValue('cos.example.com'));
    await user.clear(input);
    await user.type(input, 'new.example.com');
    await user.click(screen.getByRole('button', { name: '保存配置' }));

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
    expect(updateMock.mock.calls[0][0]).toEqual({
      values: { IMAGE_ASSET_ALLOWED_HOSTS: 'new.example.com' },
    });
  });

  it('保存成功后配置刷新不会清掉成功提示', async () => {
    const user = userEvent.setup();
    const payload = {
      items: [whitelist, secret, fromEnv, missingRequired, toggle],
      groups: ['白名单', '供应商接入', '功能开关'],
      envFile: 'var/prod-8081.env',
    };
    configMock.mockReset();
    configMock.mockResolvedValueOnce(payload);
    // 保存成功后服务端回读到新值：data 引用会变，effect 会重跑
    configMock.mockResolvedValue({
      ...payload,
      items: payload.items.map((item) =>
        item.key === 'IMAGE_ASSET_ALLOWED_HOSTS'
          ? { ...item, value: 'new.example.com' }
          : item,
      ),
    });

    renderSection();
    const input = await screen.findByRole('textbox', { name: '成图 CDN 白名单' });
    await waitFor(() => expect(input).toHaveValue('cos.example.com'));

    await user.clear(input);
    await user.type(input, 'new.example.com');
    await user.click(screen.getByRole('button', { name: '保存配置' }));

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(configMock.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(screen.getByText('已生效')).toBeInTheDocument();
  });

  it('必填但没配的项标出来，不让人以为已经填好了', async () => {
    renderSection();
    const input = await screen.findByRole('textbox', { name: '素材入库来源白名单' });
    await waitFor(() => expect(input).toHaveAttribute('aria-invalid', 'true'));
    expect(screen.getByText('必填项当前未配置')).toBeInTheDocument();
  });

  it('没有任何改动时保存按钮禁用', async () => {
    renderSection();
    const input = await screen.findByRole('textbox', { name: '成图 CDN 白名单' });
    await waitFor(() => expect(input).toHaveValue('cos.example.com'));
    expect(screen.getByRole('button', { name: '保存配置' })).toBeDisabled();
  });
  it('布尔开关切换即保存，不依赖「保存配置」按钮', async () => {
    const user = userEvent.setup();
    renderSection();
    const checkbox = await screen.findByRole('checkbox', { name: /LibTV/ });
    expect(checkbox).not.toBeChecked();
    expect(screen.getByRole('button', { name: '保存配置' })).toBeDisabled();

    await user.click(checkbox);

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
    expect(updateMock.mock.calls[0][0]).toEqual({
      values: { LIBTV_FREE_QUEUE_ENABLED: 'true' },
    });
    // 开关不进入批量保存，按钮仍保持禁用
    expect(screen.getByRole('button', { name: '保存配置' })).toBeDisabled();
  });

  it('供应商按厂商分卡展示，字段标签去掉重复的厂商前缀', async () => {
    renderSection();
    expect(await screen.findByRole('heading', { name: '白名单' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '供应商接入' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'GRSAI' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'AGNES' })).toBeInTheDocument();
    // 可见标签是「密钥」，但可访问名仍是完整字段名
    expect(screen.getAllByText('密钥').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByLabelText('GRSAI 密钥')).toBeInTheDocument();
    expect(screen.getByLabelText('AGNES 密钥')).toBeInTheDocument();
  });
});

/* 「混剪」分组：整数输入 + 开关混排，默认值与来源要能看见，非法值当场拦下。 */
const poolLimit = {
  key: 'MIXCUT_SCOPE_MAX_POOL',
  label: '单段候选池上限',
  group: '混剪',
  secret: false,
  value: '5000',
  configured: true,
  source: 'default',
  editable: true,
  inputType: 'integer',
  default: '5000',
  minimum: 1,
  maximum: 1000000,
};
const manualLimit = {
  key: 'MIXCUT_SCOPE_MAX_MANUAL',
  label: '手动补充 / 取消上限',
  group: '混剪',
  secret: false,
  value: '800',
  configured: true,
  source: 'database',
  editable: true,
  inputType: 'integer',
  default: '500',
  minimum: 1,
  maximum: 1000000,
};
const depthLimit = {
  key: 'MIXCUT_FOLDER_MAX_DEPTH',
  label: '文件夹最大深度',
  group: '混剪',
  secret: false,
  value: '8',
  configured: true,
  source: 'database',
  editable: true,
  inputType: 'integer',
  default: '8',
  minimum: 1,
  maximum: 32,
};
const includeDescendants = {
  key: 'MIXCUT_FOLDER_INCLUDE_DESCENDANTS',
  label: '文件夹筛选默认含子树',
  group: '混剪',
  secret: false,
  value: 'true',
  configured: true,
  source: 'database',
  editable: true,
  inputType: 'boolean',
  default: 'true',
};

/* 环境变量来源：后端已把 `yes` 归一成生效值 `true`，页面只负责如实显示。
   来源行要带默认值，否则「取消改动会回到哪」看不出来（评审 M7 / I1）。 */
const descendantsFromEnv = {
  ...includeDescendants,
  value: 'true',
  source: 'environment',
  editable: false,
};

/* 非法 env：后端给的是运行时的兜底值，另附一句解释。页面不能只给一个安静的数字。 */
const poolFromBrokenEnv = {
  ...poolLimit,
  source: 'environment',
  editable: false,
  warning:
    '环境变量值非法（只能是 1–1000000 之间的整数（不能带负号、小数点或单位）：abc），运行时按默认值 5000 生效',
};

describe('运维页 · 混剪范围配置', () => {
  beforeEach(() => {
    configMock.mockReset().mockResolvedValue({
      items: [poolLimit, manualLimit, depthLimit, includeDescendants],
      groups: ['混剪'],
    });
    updateMock.mockReset().mockResolvedValue({ updated: [] });
  });

  it('渲染「混剪」分组：当前值、默认值与来源都在行内', async () => {
    renderSection();

    expect(await screen.findByRole('heading', { name: '混剪' })).toBeInTheDocument();
    const pool = screen.getByRole('textbox', { name: '单段候选池上限' });
    await waitFor(() => expect(pool).toHaveValue('5000'));
    // 来源是默认值时要说清「尚未覆盖」与默认值本身
    expect(
      screen.getByText('来源：默认值（尚未覆盖，默认 5000）'),
    ).toBeInTheDocument();
    // 库里覆盖过的项同时给出覆盖后的值与默认值
    expect(
      screen.getByText('来源：数据库 · 默认 500'),
    ).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: '文件夹最大深度' })).toHaveValue('8');
    expect(screen.getByRole('checkbox', { name: '文件夹筛选默认含子树' })).toBeChecked();
  });

  it('数字项保存时只提交改动的那一项', async () => {
    const user = userEvent.setup();
    renderSection();
    const depth = await screen.findByRole('textbox', { name: '文件夹最大深度' });
    await waitFor(() => expect(depth).toHaveValue('8'));

    await user.clear(depth);
    await user.type(depth, '6');
    await user.click(screen.getByRole('button', { name: '保存配置' }));

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
    expect(updateMock.mock.calls[0][0]).toEqual({
      values: { MIXCUT_FOLDER_MAX_DEPTH: '6' },
    });
  });

  it('零值当场拒绝并说明原因，保存按钮禁用', async () => {
    const user = userEvent.setup();
    renderSection();
    const pool = await screen.findByRole('textbox', { name: '单段候选池上限' });
    await waitFor(() => expect(pool).toHaveValue('5000'));

    await user.clear(pool);
    await user.type(pool, '0');

    expect(
      screen.getByText('必须是 1–1000000 的整数（当前 0）'),
    ).toBeInTheDocument();
    expect(pool).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByRole('button', { name: '保存配置' })).toBeDisabled();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it('负数与小数被当成格式错误，提示合法区间', async () => {
    const user = userEvent.setup();
    renderSection();
    const depth = await screen.findByRole('textbox', { name: '文件夹最大深度' });
    await waitFor(() => expect(depth).toHaveValue('8'));

    await user.clear(depth);
    await user.type(depth, '-3');
    expect(
      screen.getByText('只能是 1–32 的整数（不能带负号、小数点或单位）'),
    ).toBeInTheDocument();

    await user.clear(depth);
    await user.type(depth, '40');
    expect(screen.getByText('必须是 1–32 的整数（当前 40）')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '保存配置' })).toBeDisabled();
  });

  it('同组里的开关照旧切换即保存', async () => {
    const user = userEvent.setup();
    renderSection();
    const checkbox = await screen.findByRole('checkbox', {
      name: '文件夹筛选默认含子树',
    });

    await user.click(checkbox);

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
    expect(updateMock.mock.calls[0][0]).toEqual({
      values: { MIXCUT_FOLDER_INCLUDE_DESCENDANTS: 'false' },
    });
  });

  it('环境变量来源的开关按生效值显示「开启」，来源行带默认值', async () => {
    configMock.mockResolvedValue({
      items: [descendantsFromEnv],
      groups: ['混剪'],
    });
    renderSection();

    const checkbox = await screen.findByRole('checkbox', {
      name: '文件夹筛选默认含子树',
    });
    // env 写的是 `yes`，后端归一成 `true`：开关必须是开启，而不是「关闭 + 只读」
    await waitFor(() => expect(checkbox).toBeChecked());
    expect(checkbox).toBeDisabled();
    expect(screen.getByText('开启')).toBeInTheDocument();
    expect(
      screen.getByText('来源：环境变量（只读） · 默认 true'),
    ).toBeInTheDocument();
  });

  it('非法环境变量显示「按默认值生效」的说明', async () => {
    configMock.mockResolvedValue({
      items: [poolFromBrokenEnv],
      groups: ['混剪'],
    });
    renderSection();

    expect(await screen.findByText(/环境变量值非法/)).toBeInTheDocument();
    expect(screen.getByText(/运行时按默认值 5000 生效/)).toBeInTheDocument();
    const pool = screen.getByRole('textbox', { name: '单段候选池上限' });
    await waitFor(() => expect(pool).toHaveValue('5000'));
    expect(pool).toBeDisabled();
  });
});

describe('运维页 · 运行时配置 · 按分类过滤', () => {
  it('传 groups 时只渲染该分组：其它分组的配置项与标题都不出现', async () => {
    configMock.mockResolvedValue({ items: [whitelist, toggle], groups: ['白名单', '功能开关'] });
    const client = createTestQueryClient();
    render(
      <QueryClientProvider client={client}>
        <RuntimeConfigSection groups={['白名单']} />
      </QueryClientProvider>,
    );

    expect(await screen.findByRole('textbox', { name: '成图 CDN 白名单' })).toBeInTheDocument();
    expect(screen.queryByText('LibTV 免费队列')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '功能开关' })).not.toBeInTheDocument();
  });

  it('传了 groups 但没有匹配项时给出空分类说明', async () => {
    configMock.mockResolvedValue({ items: [whitelist], groups: ['白名单'] });
    const client = createTestQueryClient();
    render(
      <QueryClientProvider client={client}>
        <RuntimeConfigSection groups={['生成编排']} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText('当前分类下暂无可配置的项。')).toBeInTheDocument();
  });
});
