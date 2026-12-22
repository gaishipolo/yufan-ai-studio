import { Mic } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';

/**
 * 语音识别配置入口：通用 HTTP ASR 供应商（同步/异步）+ 本地 faster-whisper 的降级链。
 * 顶级菜单 page:asr 与接口码 asr_config:* 分开声明。
 */
export default defineModule({
  id: 'asr',
  title: '语音识别配置',
  routes: [
    {
      path: 'asr',
      load: () => import('@/pages/asr/AsrConfigPage'),
      permissions: ['page:asr'],
      nav: {
        label: '语音识别配置',
        icon: Mic,
        group: '运维',
        groupOrder: 10,
        order: 3,
      },
    },
  ],
});
