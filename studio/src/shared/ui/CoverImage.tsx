import { useEffect, useState, type ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';
import { coverGradient } from '@/shared/lib/gradient';

export interface CoverImageProps {
  src?: string;
  /** 兜底渐变的随机种子，一般传 id */
  seed: string;
  alt?: string;
  className?: string;
  imgClassName?: string;
  /** 没有封面或封面加载失败时叠在渐变占位上的图标等（默认不渲染）。 */
  fallback?: ReactNode;
}

/** 统一封面：加载失败自动回落为渐变占位，避免破图影响布局 */
export function CoverImage({
  src,
  seed,
  alt = '',
  className,
  imgClassName,
  fallback,
}: CoverImageProps) {
  const [failed, setFailed] = useState(false);

  /* 换图必须重置失败态：素材卡的封面先是远端地址、随后换成鉴权取回的 Blob，
     如果不重置，第一次失败就永久停在渐变占位上，明明拿到了图也不显示。 */
  useEffect(() => setFailed(false), [src]);

  return (
    <div
      className={cn('relative overflow-hidden bg-line-soft', className)}
      style={{ backgroundImage: coverGradient(seed) }}
    >
      {src && !failed && (
        <img
          src={src}
          alt={alt}
          /* 刻意不懒加载：模板库一屏就十几张封面，Edge 的懒加载干预会把视口外的
             图换成占位符并延后 load 事件，用户看到的就是「卡片没有案例」。封面是
             几十 KB 的缩略图，立即加载比省这点流量重要。 */
          onError={() => setFailed(true)}
          className={cn('absolute inset-0 h-full w-full object-cover', imgClassName)}
        />
      )}
      {(!src || failed) && fallback ? (
        <span className="pointer-events-none absolute inset-0 grid place-items-center">
          {fallback}
        </span>
      ) : null}
    </div>
  );
}
