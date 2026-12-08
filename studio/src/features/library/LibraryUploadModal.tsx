import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, FileUp, Loader2, Upload, X, XCircle } from 'lucide-react';
import { Button, Chip, Modal, MultiSelect } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatBytes } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import type { LibraryAssetOut, LibraryGroupOut, LibraryTagStatOut } from '@/shared/api/schema';
import {
  useCreateShareRequest,
  usePatchAsset,
  useUploadAsset,
} from '@/entities/library/api/library.queries';
import { tagOptions } from '@/entities/library/model/tagTree';
import {
  MAX_BYTES,
  TEXT_MAX_BYTES,
  uploadAcceptFor,
  uploadKindOf,
  type UploadKind,
} from '@/entities/library/model/uploadLimits';

interface UploadItem {
  file: File;
  kind: 'image' | 'audio' | 'video' | 'text' | null;
  status: 'ready' | 'uploading' | 'done' | 'failed';
  ratio: number;
  error?: string;
  /** 文件已经在库里、只是标签没打上：与「上传失败」分开说 */
  tagError?: string;
  /** 文件已经在库里、只是共享没提交成功 */
  shareError?: string;
}

export interface LibraryUploadModalProps {
  open: boolean;
  tags: LibraryTagStatOut[];
  /** 我可选的小组；没有共享权限 / 小组时只提供「不共享」。 */
  groups?: LibraryGroupOut[];
  canShare?: boolean;
  /** 有 direct 时共享立即生效，否则生成申请单。 */
  canShareDirect?: boolean;
  /**
   * 允许上传的类型；不传 = 原有四类全收。
   *
   * 只收部分类型的入口（混剪素材只认同视频）既收窄 `accept`，也在 `pick()` 里
   * 就地拒掉范围外的文件 —— 不靠浏览器遵守 `accept`，因为它只是个筛选建议。
   */
  allowedKinds?: ReadonlyArray<UploadKind>;
  /** 文件类型不在 `allowedKinds` 里时的就地错误文案 */
  unsupportedMessage?: string;
  /**
   * 是否提供「给这批文件统一打标签」。默认开。
   *
   * 关掉时既不渲染标签区，也不发 PATCH：上传入口的调用方可能没有 `library:update`，
   * 也可能根本没有资产库标签上下文（例如混剪入口传的是自己的二级标签，不能混用）。
   */
  enableTags?: boolean;
  /**
   * 每个文件**上传成功后立即**回调（早于打标签 / 共享 / 自动关闭）。
   *
   * 后面两步失败也改变不了「文件已经在库里」：调用方拿它注入已选、刷新本地状态，
   * 不该等整个批处理结束。
   */
  onUploaded?: (asset: LibraryAssetOut) => void;
  onClose: () => void;
}

/** 不传 `allowedKinds` 时的默认：原有四类全收（用常量避免每次渲染新建数组） */
const ALL_UPLOAD_KINDS: ReadonlyArray<UploadKind> = ['image', 'audio', 'video', 'text'];

/** 后端白名单之外的类型提示；`unsupportedMessage` 未传时的兜底 */
const UNSUPPORTED_FILE_MESSAGE =
  '只支持 .png/.jpg/.jpeg/.webp 图片、.mp4 视频、.mp3/.wav 音频与 .txt/.md 文本';

/** 文案里的类型顺序：沿用旧提示「图片、视频、音频或文本」，默认场景逐字不变 */
const KIND_COPY_ORDER: ReadonlyArray<UploadKind> = ['image', 'video', 'audio', 'text'];
const KIND_COPY: Record<UploadKind, string> = {
  image: '图片',
  video: '视频',
  audio: '音频',
  text: '文本',
};

/** 「拖到这里，或选择…」：只说入口真的收的类型，写宽了就是选完必失败 */
function uploadChoiceHint(kinds: ReadonlyArray<UploadKind>): string {
  const labels = KIND_COPY_ORDER.filter((kind) => kinds.includes(kind)).map(
    (kind) => KIND_COPY[kind],
  );
  if (!labels.length) return '拖到这里选择文件';
  const text =
    labels.length === 1
      ? labels[0]
      : `${labels.slice(0, -1).join('、')}或${labels[labels.length - 1]}`;
  return `拖到这里，或选择${text}`;
}

/** 体积/格式提示：同样按可上传类型拼，不列出入口收不了的类型 */
function uploadSizeHint(kinds: ReadonlyArray<UploadKind>): string {
  const sized = KIND_COPY_ORDER.filter((kind) => kind !== 'text' && kinds.includes(kind));
  const parts: string[] = [];
  const only = sized[0];
  if (sized.length === 1 && only) parts.push(`单个${KIND_COPY[only]} ≤ 300 MB`);
  else if (sized.length > 1)
    parts.push(`${sized.map((kind) => KIND_COPY[kind]).join('/')}单个 ≤ 300 MB`);
  if (kinds.includes('text')) parts.push('.txt/.md 为 UTF-8 纯文本、≤ 1 MB');
  return parts.join('，');
}

/** 只接从桌面拖来的文件。素材库内部拖拽用的是自定义 MIME，`Files` 不沾边。 */
const carriesFiles = (dataTransfer: DataTransfer) =>
  Array.from(dataTransfer.types ?? []).includes('Files');

/**
 * 上传弹窗：一次挑多个文件，逐条上传、逐条给结果。
 *
 * **逐条**而不是「一个请求带多个文件」：后端上传接口是单文件流式，前端并发
 * 三条即可；一条失败不影响其余（与批量写同一个原则），失败原因就地显示，
 * 不让用户猜是哪个文件出了问题。
 */
export function LibraryUploadModal({
  open,
  tags,
  groups = [],
  canShare = false,
  canShareDirect = false,
  allowedKinds = ALL_UPLOAD_KINDS,
  unsupportedMessage = UNSUPPORTED_FILE_MESSAGE,
  enableTags = true,
  onUploaded,
  onClose,
}: LibraryUploadModalProps) {
  const input = useRef<HTMLInputElement>(null);
  const upload = useUploadAsset();
  const patch = usePatchAsset();
  const share = useCreateShareRequest();
  const [items, setItems] = useState<UploadItem[]>([]);
  const [tagIds, setTagIds] = useState<string[]>([]);
  /* `personal` / `team` / `group:<id>`。上传是逐条落库的，所以共享在每条
     上传成功之后按同一目标提交，复用「直通 / 审批」既有链路。 */
  const [shareTarget, setShareTarget] = useState('personal');
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  /* 上传成功后的自动关闭定时器：**必须存下来**。
     600ms 内点「关闭」再重新打开，旧定时器照样触发 → 刚选的文件无声消失、
     弹窗自己关掉。关闭 / 卸载时都清掉。 */
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearCloseTimer = () => {
    if (closeTimer.current === null) return;
    clearTimeout(closeTimer.current);
    closeTimer.current = null;
  };

  /* 卸载时清掉：否则定时器在组件没了之后还会跑一次 reset + onClose */
  useEffect(() => clearCloseTimer, []);

  const reset = () => {
    clearCloseTimer();
    setItems([]);
    setTagIds([]);
    setShareTarget('personal');
    setBusy(false);
    setDragOver(false);
    if (input.current) input.current.value = '';
  };

  const close = () => {
    if (busy) return;
    reset();
    onClose();
  };

  const pick = (files: FileList | null) => {
    const next: UploadItem[] = Array.from(files ?? []).map((file) => {
      /* 按**扩展名**判类型，与后端白名单同一份：
         `file.type` 由浏览器随意给（.md 常给空串、.webp 常给 octet-stream），
         照它判会把服务端肯收的合法文件先拒掉，也会放过 .gif/.svg 这种服务端
         必然拒的。 */
      const kind = uploadKindOf(file.name);
      if (!kind) {
        return { file, kind, status: 'failed', ratio: 0, error: UNSUPPORTED_FILE_MESSAGE };
      }
      /* 入口收窄了类型：**不发请求**就地失败。让后端先收下一条，调用方再发现
         它用不了，只会留下一条永远进不了目标库的素材。 */
      if (!allowedKinds.includes(kind)) {
        return { file, kind, status: 'failed', ratio: 0, error: unsupportedMessage };
      }
      if (kind === 'text' && file.size > TEXT_MAX_BYTES) {
        return { file, kind, status: 'failed', ratio: 0, error: '文本文件不能超过 1 MB（UTF-8 纯文本）' };
      }
      if (kind !== 'text' && file.size > MAX_BYTES) {
        return { file, kind, status: 'failed', ratio: 0, error: '单个文件不能超过 300 MB' };
      }
      return { file, kind, status: 'ready', ratio: 0 };
    });
    setItems((previous) => [...previous, ...next]);
  };

  /** 只让「待上传」的项被移除：已上传的在库里了、上传中的请求已经发出，
      给它一个 X 只会让人以为能反悔，点下去什么也没发生 —— 假交互。 */
  const removeReady = (index: number) => {
    setItems((previous) => previous.filter((_, i) => i !== index));
  };

  const start = async () => {
    const targets = items.filter((item) => item.status === 'ready');
    if (!targets.length) return;
    setBusy(true);
    let done = 0;
    let failed = 0;
    let tagFailed = 0;
    let shareFailed = 0;
    let sharedNow = 0;
    let sharePending = 0;
    const shareDestination =
      shareTarget === 'team'
        ? {target: 'team' as const, groupId: ''}
        : shareTarget.startsWith('group:')
          ? {target: 'group' as const, groupId: shareTarget.slice('group:'.length)}
          : null;

    for (const target of targets) {
      const index = items.indexOf(target);
      setItems((previous) =>
        previous.map((item, i) => (i === index ? { ...item, status: 'uploading', ratio: 0 } : item)),
      );

      let asset: LibraryAssetOut;
      try {
        asset = await upload.mutateAsync({
          file: target.file,
          kind: target.kind as 'image' | 'audio' | 'video' | 'text',
          onProgress: (ratio) =>
            setItems((previous) => previous.map((item, i) => (i === index ? { ...item, ratio } : item))),
        });
      } catch (error) {
        failed += 1;
        const message = error instanceof Error ? error.message : '上传失败';
        setItems((previous) =>
          previous.map((item, i) =>
            i === index ? { ...item, status: 'failed', error: message } : item,
          ),
        );
        continue;
      }

      /* 文件此刻已经在库里：先交给调用方（注入已选 / 刷新状态），
         再做打标签、共享 —— 那两步失败也不改变这一条事实。 */
      onUploaded?.(asset);
      const assetId = asset.id;
      const assetStateVersion = asset.stateVersion;

      /* 打标签是**第二段**：文件此时已经在库里了。
         把它并进上传的 try 里，一旦 PATCH 失败就会被整条报成「上传失败」，
         用户重传 → 库里多一条重复素材，而标签其实一个也没打上。 */
      let tagError = '';
      // 打标签会推进资产版本：共享必须带**最新**版本，否则乐观锁会 409。
      let shareVersion = assetStateVersion;
      if (enableTags && tagIds.length) {
        try {
          const tagged = await patch.mutateAsync({ id: assetId, body: { tagIds } });
          shareVersion = tagged.stateVersion ?? shareVersion;
        } catch (error) {
          tagFailed += 1;
          tagError = error instanceof Error ? error.message : '未知原因';
        }
      }

      /* 共享同样放在上传之后：文件已经在库里，失败只影响“共享这一步”，
         不能把整条报成上传失败，否则用户重传会多一条重复素材。 */
      let shareError = '';
      if (shareDestination) {
        try {
          const result = await share.mutateAsync({
            assetId,
            action: 'share',
            target: shareDestination.target,
            groupId: shareDestination.groupId,
            ...(shareVersion !== undefined
              ? {expectedVersion: shareVersion}
              : {}),
          });
          if (result.status === 'approved') sharedNow += 1;
          else sharePending += 1;
        } catch (error) {
          shareFailed += 1;
          shareError = error instanceof Error ? error.message : '未知原因';
        }
      }

      done += 1;
      setItems((previous) =>
        previous.map((item, i) =>
          i === index
            ? { ...item, status: 'done', ratio: 1, tagError, shareError }
            : item,
        ),
      );
    }

    setBusy(false);
    if (done) toast(`已上传 ${done} 个文件`, 'success');
    if (failed) toast(`${failed} 个文件没上传成功`, 'error');
    if (tagFailed) toast(`${tagFailed} 个文件已上传，但标签没打上`, 'error');
    if (sharedNow) toast(`已共享 ${sharedNow} 个文件`, 'success');
    if (sharePending) toast(`${sharePending} 个共享申请已提交，等待审核`, 'success');
    if (shareFailed) toast(`${shareFailed} 个文件已上传，但共享没提交成功`, 'error');
    if (!failed && !tagFailed && !shareFailed) {
      /* 全部成功才自动关闭：有失败时留着让用户看清是哪一条 */
      clearCloseTimer();
      closeTimer.current = setTimeout(() => {
        closeTimer.current = null;
        reset();
        onClose();
      }, 600);
    }
  };

  return (
    <Modal open={open} onClose={close} title={shareTarget === 'personal' ? '上传到个人库' : '上传并共享'} width={620}>
      <div className="space-y-3 p-4.5">
        <input
          ref={input}
          type="file"
          multiple
          accept={uploadAcceptFor(allowedKinds)}
          className="sr-only"
          aria-label="选择上传文件"
          onChange={(event) => {
            pick(event.target.files);
            event.target.value = '';
          }}
        />

        <button
          type="button"
          onClick={() => input.current?.click()}
          disabled={busy}
          /* 桌面文件拖进来是「选择文件」的另一种手势，走同一条 pick()：
             格式 / 大小校验、重复文件、逐条结果全都共用，不在拖拽这条路上
             另写一套 —— 两条路各判一次必然漂移。 */
          onDragOver={(event) => {
            if (!carriesFiles(event.dataTransfer)) return;
            /* 不 preventDefault，浏览器把这次投放当「打开文件」，整页跳走 ——
               弹窗里的标签、待上传列表全丢，且没有任何提示。
               **busy 时也要拦**：那一态只是不收新文件，不能连页面一起赔进去。 */
            event.preventDefault();
            event.dataTransfer.dropEffect = busy ? 'none' : 'copy';
            setDragOver(!busy);
          }}
          onDragLeave={(event) => {
            // 移进子元素也会触发 leave：relatedTarget 还在框内就没真正离开
            if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
            setDragOver(false);
          }}
          onDrop={(event) => {
            if (!carriesFiles(event.dataTransfer)) return;
            event.preventDefault();
            setDragOver(false);
            if (busy) return;
            pick(event.dataTransfer.files);
          }}
          className={cn(
            'flex w-full flex-col items-center justify-center gap-1.5 rounded-card border border-dashed px-4 py-7 transition',
            dragOver
              ? 'border-primary bg-primary-soft text-ink'
              : 'border-line-strong bg-panel-soft text-ink-soft hover:border-primary-line hover:bg-white',
            busy && 'cursor-not-allowed opacity-60',
          )}
        >
          <FileUp size={22} className="text-ink-mute" />
          <span className="text-body font-medium">{uploadChoiceHint(allowedKinds)}</span>
          {/* 「可多选」删掉 —— `input multiple` 说的是同一件事，
              而**大小与格式上限**是猜不到的约束，要留。 */}
          <span className="text-body text-ink-mute">{uploadSizeHint(allowedKinds)}</span>
        </button>

        {enableTags && (
          <div>
            {/* 「给这批文件统一打标签」= 这批文件**共用**这组标签。
                「统一」两个字是这里唯一的语义 —— 单条打标在卡片上的 ＋ 里，
                两个入口长得一样，得靠这几个字区分开。 */}
            <div className="mb-1 text-body text-ink-soft">给这批文件统一打标签（可选）</div>
            <MultiSelect
              options={tagOptions(tags)}
              value={tagIds}
              onChange={setTagIds}
              placeholder="未选择标签"
              emptyText="还没有可用标签"
              disabled={busy}
              ariaLabel="上传标签"
              /* 标签词表几十条，翻列表找一条很慢；搜索框放在下拉列表上方。 */
              searchable
              searchPlaceholder="搜索标签，如 6036 / 正面图"
            />
          </div>
        )}

        {canShare && (
          <fieldset className="space-y-1.5" disabled={busy}>
            <legend className="mb-1 text-body text-ink-soft">上传后共享</legend>
            <div className="flex flex-wrap gap-1.5">
              {[
                {key: 'personal', label: '不共享（仅自己）'},
                {key: 'team', label: '团队（全员可见）'},
                ...groups.map((group) => ({
                  key: `group:${group.id}`,
                  label: `小组 · ${group.name || group.id}`,
                })),
              ].map((option) => (
                <label
                  key={option.key}
                  className={cn(
                    'flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-meta transition',
                    shareTarget === option.key
                      ? 'border-primary-line bg-primary-soft/40 text-ink'
                      : 'border-line-soft bg-panel text-ink-soft hover:border-line-strong',
                  )}
                >
                  <input
                    type="radio"
                    name="upload-share-target"
                    checked={shareTarget === option.key}
                    onChange={() => setShareTarget(option.key)}
                  />
                  {option.label}
                </label>
              ))}
            </div>
            {shareTarget !== 'personal' && (
              <p className="text-micro text-ink-mute">
                {canShareDirect
                  ? '共享立即生效。'
                  : '共享需要审批；文件会先留在个人库，审批通过后才对目标范围可见。'}
              </p>
            )}
          </fieldset>
        )}

        {items.length > 0 && (
          <ul className="max-h-[260px] space-y-1.5 overflow-auto">
            {items.map((item, index) => (
              <li
                key={`${item.file.name}-${index}`}
                className="rounded-lg border border-line-soft bg-panel p-2"
              >
                <div className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate text-body text-ink">{item.file.name}</span>
                  <span className="text-body text-ink-mute">{formatBytes(item.file.size)}</span>
                  {item.status === 'uploading' && <Loader2 size={13} className="animate-spin text-primary" />}
                  {item.status === 'done' && <CheckCircle2 size={13} className="text-ok" />}
                  {item.status === 'failed' && <XCircle size={13} className="text-danger" />}
                  {item.status === 'ready' && (
                    <button
                      type="button"
                      aria-label={`移除 ${item.file.name}`}
                      title="从待上传列表移除"
                      onClick={() => removeReady(index)}
                      className="rounded p-0.5 text-ink-mute transition hover:bg-panel-soft hover:text-danger"
                    >
                      <X size={13} />
                    </button>
                  )}
                </div>
                {item.status === 'uploading' && (
                  <div className="mt-1 h-1 overflow-hidden rounded-pill bg-line-soft">
                    <div
                      className="h-full rounded-pill bg-primary transition-all"
                      style={{ width: `${Math.round(item.ratio * 100)}%` }}
                    />
                  </div>
                )}
                {item.status === 'failed' && item.error && (
                  <p className="mt-1 text-body text-danger">{item.error}</p>
                )}
                {/* 文件已在库里，只是标签没打上：与「上传失败」分开显示 */}
                {item.status === 'done' && item.tagError && (
                  <p className="mt-1 text-body text-warn">
                    标签没打上：{item.tagError}
                  </p>
                )}
                {item.status === 'done' && item.shareError && (
                  <p className="mt-1 text-body text-warn">
                    共享没提交上：{item.shareError}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}

        <div className="flex items-center gap-1.5 border-t border-line-soft pt-3">
          <Chip>{items.filter((item) => item.status === 'ready').length} 个待上传</Chip>
          <Button size="sm" variant="ghost" className="ml-auto" onClick={close} disabled={busy}>
            关闭
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon={<Upload size={13} />}
            loading={busy}
            disabled={!items.some((item) => item.status === 'ready')}
            onClick={() => void start()}
          >
            开始上传
          </Button>
        </div>
      </div>
    </Modal>
  );
}
