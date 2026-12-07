import { useProtectedCoverUrl } from '@/shared/lib/useProtectedCoverUrl';
import { CoverImage } from './CoverImage';

/** 受保护封面：接口地址先取字节，再交给 `<img>`；非接口地址原样使用。 */
export function ProtectedCoverImage({
  src,
  seed,
  alt = '',
  className,
  imgClassName,
}: {
  src?: string | null;
  seed: string;
  alt?: string;
  className?: string;
  imgClassName?: string;
}) {
  return (
    <CoverImage
      src={useProtectedCoverUrl(src)}
      seed={seed}
      alt={alt}
      className={className}
      imgClassName={imgClassName}
    />
  );
}