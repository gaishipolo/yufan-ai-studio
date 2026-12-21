import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  llmConfigKeys,
  useClassificationModel,
  useSaveClassificationSettings,
} from './classification.queries';

const { modelMock, settingsMock, saveMock } = vi.hoisted(() => ({
  modelMock: vi.fn(),
  settingsMock: vi.fn(),
  saveMock: vi.fn(),
}));

vi.mock('./classification.api', () => ({
  mixcutClassificationApi: {
    classificationModel: modelMock,
    classificationSettings: settingsMock,
    saveClassificationSettings: saveMock,
  },
}));

const SETTINGS = {
  model: 'video-new',
  systemPrompt: '你是分类助手。',
  temperature: 0.2,
  maxTokens: 1024,
  timeoutSec: 120,
  budgetSec: 180,
  customized: true,
};

function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

beforeEach(() => {
  vi.clearAllMocks();
  settingsMock.mockResolvedValue(SETTINGS);
  saveMock.mockResolvedValue(SETTINGS);
});

describe('AI 分类生产配置缓存', () => {
  it('保存后同时失效模型查询：30s 内重开确认弹窗也拿到新模型', async () => {
    // 模型查询带 30s staleTime：只失效配置查询的话，这里会一直停在旧值。
    modelMock.mockResolvedValue({ model: 'video-old' });
    const { client, wrapper } = setup();
    const { result } = renderHook(
      () => ({ model: useClassificationModel(), save: useSaveClassificationSettings() }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.model.data?.model).toBe('video-old'));

    modelMock.mockResolvedValue({ model: 'video-new' });
    await act(async () => {
      await result.current.save.mutateAsync({
        model: 'video-new',
        systemPrompt: SETTINGS.systemPrompt,
        temperature: 0.2,
        maxTokens: 1024,
        timeoutSec: 120,
        budgetSec: 180,
        extraParams: {},
      });
    });

    await waitFor(() => expect(result.current.model.data?.model).toBe('video-new'));
    expect(modelMock).toHaveBeenCalledTimes(2);
    // 完整配置直接写回缓存（同一份数据的完整视图），不用再多打一次读接口。
    expect(client.getQueryData(llmConfigKeys.classificationSettings)).toEqual(SETTINGS);
    expect(settingsMock).not.toHaveBeenCalled();

    client.clear();
  });
});
