import LlmConfigPage, { type LlmDebugTab } from '@/pages/llm/LlmConfigPage';
import { capabilitiesOf } from '@/entities/llm/model/capabilities';
import { ClassificationTestPanel } from '@app/features/teardown/ui/ClassificationTestPanel';
import { TeardownDebugPanel } from '@app/features/teardown/ui/TeardownDebugPanel';

/**
 * 混剪/拆解工作台的 LLM 配置页：共享页 + 本产品专属的两个调试页签。
 * - 素材分类测试：只列能力标了「视频」的模型；
 * - 创意拆解调试：带能力过滤（视觉分析只列同时标了 text + image 的模型）。
 * 「随机改写调试」依赖工作台模板模块的接口，只在 AI 工作台出现。
 */
const DEBUG_TABS: LlmDebugTab[] = [
  {
    value: 'classify',
    label: '素材分类测试',
    render: ({ providers }) => {
      /* 分类测试页只列「视频」模型：能力是人工标的，选错模型不能靠上游报错兜底。 */
      const videoModels = providers.flatMap((provider) =>
        (provider.models ?? [])
          .filter((model) => capabilitiesOf(model).includes('video'))
          .map((model) => ({ id: model.id, label: `${model.id} · ${model.upstream}` })),
      );
      const allModelIds = providers.flatMap((provider) =>
        (provider.models ?? []).map((model) => model.id),
      );
      return <ClassificationTestPanel videoModels={videoModels} allModelIds={allModelIds} />;
    },
  },
  {
    value: 'teardown',
    label: '创意拆解调试',
    render: ({ providers }) => {
      const teardownModels = providers.flatMap((provider) =>
        (provider.models ?? []).map((model) => ({
          id: model.id,
          label: model.id + ' · ' + model.upstream,
          capabilities: capabilitiesOf(model),
        })),
      );
      return <TeardownDebugPanel models={teardownModels} />;
    },
  },
];

export default function CreativeLlmConfigPage() {
  return <LlmConfigPage debugTabs={DEBUG_TABS} />;
}
