import { useEffect, useState } from 'react';
import { api } from '@/shared/api/http';

/**
 * 受保护封面：`/api/...` 的地址要带 Bearer 才能读，`<img>` 发不出这个头。
 *
 * 库里的 `coverUrl` 是接口地址（缩略图），不是预签名直链；生产环境关掉匿名访问后
 * 直接塞给 `<img>` 只会得到 401。这里先用带鉴权的请求取字节，再换成 `blob:` URL
 * —— 与 `ArchivedThumbnail` / `/large` 同一条路。
 *
 * 非接口地址（预签名 / blob: / 外部图）保持原样，不做二次请求。
 */
export function useProtectedCoverUrl(src?: string | null): string | undefined {
  const protectedUrl = src && src.startsWith('/api/') ? src : undefined;
  const [objectUrl, setObjectUrl] = useState<string | undefined>();

  useEffect(() => {
    if (!protectedUrl) {
      setObjectUrl(undefined);
      return undefined;
    }
    let cancelled = false;
    let created: string | undefined;
    api
      .get<Blob>(protectedUrl.replace('/api/v1', ''), undefined, {
        responseType: 'blob',
        timeout: 60_000,
      })
      .then((blob) => {
        if (cancelled) return;
        created = URL.createObjectURL(blob);
        setObjectUrl(created);
      })
      .catch(() => {
        if (!cancelled) setObjectUrl(undefined);
      });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
  }, [protectedUrl]);

  return protectedUrl ? objectUrl : (src ?? undefined);
}