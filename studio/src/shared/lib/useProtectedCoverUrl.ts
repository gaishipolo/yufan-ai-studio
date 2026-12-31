import { useEffect, useState } from 'react';
import { api } from '@/shared/api/http';

/** 受保护封面的加载态：无地址 / 取字节中 / 可显示 / 取字节失败。 */
export type ProtectedCoverStatus = 'empty' | 'loading' | 'ready' | 'failed';

export interface ProtectedCoverState {
  url: string | undefined;
  status: ProtectedCoverStatus;
}

/**
 * 受保护封面：`/api/...` 的地址要带 Bearer 才能读，`<img>` 发不出这个头。
 *
 * 库里的 `coverUrl` 是接口地址（缩略图），不是预签名直链；生产环境关掉匿名访问后
 * 直接塞给 `<img>` 只会得到 401。这里先用带鉴权的请求取字节，再换成 `blob:` URL
 * —— 与 `ArchivedThumbnail` / `/large` 同一条路。
 *
 * 非接口地址（预签名 / blob: / 外部图）保持原样，不做二次请求。
 *
 * 返回 `{ url, status }`：需要区分「没有封面」与「取字节失败」的调用方（素材卡
 * 「无权预览」）读 `status`；只需要地址的调用方继续用 `useProtectedCoverUrl`。
 */
export function useProtectedCoverState(src?: string | null): ProtectedCoverState {
  const protectedUrl = src && src.startsWith('/api/') ? src : undefined;
  const [state, setState] = useState<ProtectedCoverState>(() =>
    protectedUrl
      ? { url: undefined, status: 'loading' }
      : { url: src ?? undefined, status: src ? 'ready' : 'empty' },
  );

  useEffect(() => {
    if (!protectedUrl) {
      setState({ url: src ?? undefined, status: src ? 'ready' : 'empty' });
      return undefined;
    }
    let cancelled = false;
    let created: string | undefined;
    // 换 src 时上一张 object URL 已经在 cleanup 里 revoke：不能把它留在 loading 态
    // （审查 P3-17——<img src=已撤销地址> 会立刻加载失败、封面闪空）。
    setState({ url: undefined, status: 'loading' });
    api
      .get<Blob>(protectedUrl.replace('/api/v1', ''), undefined, {
        responseType: 'blob',
        timeout: 60_000,
      })
      .then((blob) => {
        if (cancelled) return;
        created = URL.createObjectURL(blob);
        setState({ url: created, status: 'ready' });
      })
      .catch(() => {
        if (!cancelled) setState({ url: undefined, status: 'failed' });
      });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
  }, [protectedUrl, src]);

  return state;
}

/**
 * 受保护封面的地址（旧入口，返回值语义不变）：取字节失败时为 `undefined`，
 * 非接口地址原样返回。需要区分失败与无地址时用 `useProtectedCoverState`。
 */
export function useProtectedCoverUrl(src?: string | null): string | undefined {
  return useProtectedCoverState(src).url;
}
