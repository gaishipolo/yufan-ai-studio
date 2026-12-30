import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/shared/api/types';
import OpsPage from './OpsPage';

const {
  refreshMock,
  configMock,
  updateConfigMock,
  tagDimensionsMock,
  updateTagDimensionsMock,
} = vi.hoisted(() => ({
  refreshMock: vi.fn(),
  configMock: vi.fn(),
  updateConfigMock: vi.fn(),
  tagDimensionsMock: vi.fn(),
  updateTagDimensionsMock: vi.fn(),
}));
vi.mock('@/entities/model/api/driver.api', () => ({
  driverApi: {
    refresh: refreshMock,
    config: configMock,
    updateConfig: updateConfigMock,
    tagDimensions: tagDimensionsMock,
    updateTagDimensions: updateTagDimensionsMock,
  },
}));

const CONFIG_GROUPS = [
  '生成编排',
  '供应商接入',
  '计费',
  '功能开关',
  '白名单',
  '混剪',
  '有米云',
  '浏览器登录',
  '飞书通知',
  '工作台',
];

const generationItem = {
  key: 'GENERATION_TIMEOUT_SEC',
  label: '生成超时（秒）',
  group: '生成编排',
  secret: false,
  value: '3600',
  configured: true,
  source: 'database',
  editable: true,
  inputType: 'integer',
  default: '3600',
  minimum: 30,
  maximum: 86400,
};

const whitelistItem = {
  key: 'IMAGE_ASSET_ALLOWED_HOSTS',
  label: '成图 CDN 白名单',
  group: '白名单',
  secret: false,
  value: 'cos.example.com',
  configured: true,
  source: 'database',
  editable: true,
};

function renderPage() {
  const client = createTestQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <OpsPage />
    </QueryClientProvider>,
  );
}

function resetMocks() {
  refreshMock.mockReset();
  configMock.mockReset().mockResolvedValue({
    items: [generationItem, whitelistItem],
    groups: CONFIG_GROUPS,
    envFile: 'var/prod.env',
  });
  updateConfigMock.mockReset();
  tagDimensionsMock.mockReset().mockResolvedValue({
    configured: [],
    dimensions: [],
    source: 'default',
    editable: true,
  });
  updateTagDimensionsMock.mockReset();
}

describe('运维页 · 分类分页', () => {
  beforeEach(resetMocks);

  it('按服务端分组装配分类页签，默认停在「生成编排」，只露当前分类的配置项', async () => {
    renderPage();

    const generationTab = await screen.findByRole('button', { name: '生成编排' });
    expect(generationTab).toHaveAttribute('aria-pressed', 'true');
    for (const label of ['模型与计费', '内容与资产', '账号与通知', '标签维度', '驱动目录']) {
      expect(screen.getByRole('button', { name: label })).toBeInTheDocument();
    }
    expect(await screen.findByRole('textbox', { name: '生成超时（秒）' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: '成图 CDN 白名单' })).not.toBeInTheDocument();
  });

  it('切到「内容与资产」才显示该分类的配置项', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('textbox', { name: '生成超时（秒）' });

    await user.click(screen.getByRole('button', { name: '内容与资产' }));

    expect(await screen.findByRole('textbox', { name: '成图 CDN 白名单' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: '生成超时（秒）' })).not.toBeInTheDocument();
  });

  it('服务端出现未归类的新分组时落进「其他配置」，不会在页面消失', async () => {
    configMock.mockResolvedValue({ items: [], groups: ['生成编排', '神秘分组'], envFile: 'var/prod.env' });
    renderPage();

    expect(await screen.findByRole('button', { name: '其他配置' })).toBeInTheDocument();
  });

  it('切到「标签维度」显示标签维度面板', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('button', { name: '标签维度' });

    await user.click(screen.getByRole('button', { name: '标签维度' }));

    expect(await screen.findByRole('region', { name: '任务中心标签维度' })).toBeInTheDocument();
  });
});

describe('运维页 · 刷新驱动目录', () => {
  beforeEach(resetMocks);

  it('「驱动目录」页明说刷新是进程级的、改已加载文件要重启', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole('button', { name: '驱动目录' }));

    expect(await screen.findByText(/进程级/)).toBeInTheDocument();
    expect(screen.getByText(/改已加载的文件不热替换/)).toBeInTheDocument();
  });

  it('刷新成功：把本次结果摊开，不假装能查历史', async () => {
    const user = userEvent.setup();
    refreshMock.mockResolvedValue({
      added: ['new-provider'],
      kept: ['bailian', 'agnes'],
      changedFiles: ['drivers/agnes.py'],
      missingHandlers: [],
      errors: [],
      operator: 'u-1',
      refreshedAt: '2026-11-24T21:00:00+00:00',
    });
    renderPage();
    await user.click(await screen.findByRole('button', { name: '驱动目录' }));

    await user.click(screen.getByRole('button', { name: '刷新驱动目录' }));

    expect(await screen.findByRole('region', { name: '刷新结果' })).toBeInTheDocument();
    expect(screen.getByText('new-provider')).toBeInTheDocument();
    expect(screen.getByText('drivers/agnes.py')).toBeInTheDocument();
    expect(screen.getByText('无')).toBeInTheDocument(); // missingHandlers 为空
    expect(screen.queryByText(/刷新历史/)).not.toBeInTheDocument();
  });

  it('刷新失败：错误一直挂着，不清空上一次结果', async () => {
    const user = userEvent.setup();
    refreshMock.mockRejectedValueOnce(new ApiError('刷新被拒', 403));
    renderPage();
    await user.click(await screen.findByRole('button', { name: '驱动目录' }));

    await user.click(screen.getByRole('button', { name: '刷新驱动目录' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('刷新被拒');
    expect(screen.queryByRole('region', { name: '刷新结果' })).not.toBeInTheDocument();
  });
});
