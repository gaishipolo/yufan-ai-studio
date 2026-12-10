import type { MixcutDedupe, MixcutOrderConfig } from '@/shared/api/schema';

/** 口播去重档位：契约由后端生成（`"off" | "standard" | "strict"`）。 */
export type VoiceoverMode = NonNullable<MixcutDedupe['voiceover']>;

export function voiceoverModeOf(
  config: Pick<MixcutOrderConfig, 'dedupe'>,
): VoiceoverMode {
  return config.dedupe?.voiceover ?? 'off';
}

/**
 * 候选池签名：只有会改变「准备哪些素材」的字段才参与。
 *
 * 产品/框架/段的类别、标签、目录与手选例外变化 → 转写状态失效、需要重新准备；
 * 条数、时长上限、字幕/配乐等运行参数不参与，改它们不重置已就绪的转写。
 */
export function voiceoverPoolSignature(
  productId: string | undefined,
  frameworkId: string | null | undefined,
  config: Pick<MixcutOrderConfig, 'segments'>,
): string {
  return JSON.stringify({
    productId: productId ?? '',
    frameworkId: frameworkId ?? '',
    segments: config.segments.map((segment) => ({
      categoryId: segment.categoryId,
      tagIds: [...(segment.tagIds ?? [])],
      folderIds: [...(segment.folderIds ?? [])],
      includeAssetIds: [...(segment.includeAssetIds ?? [])],
      excludeAssetIds: [...(segment.excludeAssetIds ?? [])],
    })),
  });
}