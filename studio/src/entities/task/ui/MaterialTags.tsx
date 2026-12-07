import { Chip } from '@/shared/ui';

/**
 * 任务卡标题下方的素材标签。
 *
 * 只摆标签名（短名）：素材名太长，一行放不下；分类才是扫一眼能用的信息。
 *
 * **全部摊开、允许换行**，不收成「两枚 +N」—— 与资产卡同一口径（CODE_STYLE
 * 3.4）：标签是这张卡上唯一的素材上下文，藏起来就等于没有；真实数据里
 * 一条任务的标签也就三五个。
 */
export function MaterialTags({ tags }: { tags?: string[] }) {
  const names = tags ?? [];
  if (names.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-x-1 gap-y-1.5">
      {names.map((name) => (
        <Chip key={name}>{name}</Chip>
      ))}
    </div>
  );
}
