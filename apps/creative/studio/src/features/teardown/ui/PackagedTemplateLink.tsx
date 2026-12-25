import { ExternalLink } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import type { ScriptDraft } from '@app/entities/teardown/model/types';

/**
 * 已封装为模板后的入口：跳到 AI 工作台的模板封装页修改。
 *
 * 跳转地址由后端用全局配置的 AI 工作台地址拼好（templateEditUrl），前端不再读个人资料；
 * 没配全局地址时只说明状态，不给链接。模板归属封装时登录的那个工作台账号，去工作台修改需用该账号登录。
 */
export function PackagedTemplateLink({
  script,
  className,
}: {
  script: Pick<ScriptDraft, 'templateKey' | 'templateName' | 'templateEditUrl'>;
  className?: string;
}) {
  if (!script.templateKey) return null;
  const href = (script.templateEditUrl ?? '').trim();
  if (!href) {
    return (
      <span
        className={cn('text-meta text-ink-mute', className)}
        title="请管理员在运维面板 → 工作台 里配置「AI 工作台地址」后再跳转"
      >
        已封装（未配置 AI 工作台地址）
      </span>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={script.templateName ? '模板：' + script.templateName : '去 AI 工作台修改模板'}
      className={cn(
        'inline-flex items-center gap-1 text-meta text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
        className,
      )}
    >
      <ExternalLink size={13} />
      已封装，去工作台修改
    </a>
  );
}
