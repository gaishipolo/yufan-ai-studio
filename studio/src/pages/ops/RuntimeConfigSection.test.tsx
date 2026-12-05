import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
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
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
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
