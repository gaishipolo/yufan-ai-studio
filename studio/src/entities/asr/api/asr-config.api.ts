import { api } from '@/shared/api/http';
import type {
  AsrProviderOut,
  AsrProvidersOut,
  AsrProviderSaveIn,
} from '@/shared/api/schema';

/** 语音识别供应商配置 API：密钥明文永不回显，只有掩码与指纹。 */
export const asrConfigApi = {
  list: () => api.get<AsrProvidersOut>('/asr-config/providers'),
  save: (payload: AsrProviderSaveIn) =>
    api.put<AsrProviderOut>('/asr-config/providers', payload),
  remove: (name: string) => api.delete<AsrProvidersOut>(`/asr-config/providers/${name}`),
  /** 保存默认供应商与降级顺序：第一项为默认；本地由后端自动补在末尾。 */
  saveChain: (providers: string[]) =>
    api.put<AsrProvidersOut>('/asr-config/chain', { providers }),
};

export type { AsrProviderOut, AsrProvidersOut, AsrProviderSaveIn };
