/**
 * 任务卡封面上的素材标签。
 *
 * 只摆标签名（短名）：素材名太长，一行放不下；分类才是扫一眼能用的信息。
 *
 * **全部摊开、允许换行**，不收成「两枚 +N」—— 与资产卡同一口径（CODE_STYLE
 * 3.4）：标签是这张卡上唯一的素材上下文，藏起来就等于没有。
 *
 * 为什么压在封面上而不是正文区：正文区一旦被标签撑高，同排卡片里
 * 「没有标签」的那些就会在标题与数据行之间留出一大片空洞（看着像塌陷），
 * 而「标签很多」的那些挤成三行。标签挪到封面后，正文区只剩标题与
 * 「模型 / 时间 / 花费」，结构固定，卡片等高、基线也对得上。
 */
export function MaterialTags({ tags }: { tags?: string[] }) {
  const names = tags ?? [];
  if (names.length === 0) return null;
  return (
    <div className="absolute inset-x-2 bottom-7 flex flex-wrap items-start gap-1">
      {names.map((name) => (
        <span
          key={name}
          className="rounded-xs border border-white/15 bg-scrim/60 px-1.5 py-px text-meta leading-[16px] text-white backdrop-blur-[6px]"
        >
          {name}
        </span>
      ))}
    </div>
  );
}

