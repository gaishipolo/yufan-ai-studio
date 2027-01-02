import { useEffect, useState } from 'react';
import type { ComplianceCheckOut } from '@/shared/api/schema';
import {
  Button,
  EmptyState,
  ErrorState,
  Panel,
  PanelHeader,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import {
  useComplianceChecks,
  useContentScript,
  useContentScripts,
  useRunComplianceCheck,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { CheckStats, HitList } from './ComplianceHits';

type CheckingMode = 'version' | 'formal' | 'text' | null;

export function PrecheckPanel() {
  const [scriptKeyword, setScriptKeyword] = useState('');
  const keyword = scriptKeyword.trim();
  const scriptsQ = useContentScripts({ scope: 'all', q: keyword, page: 1, pageSize: 100 });
  const scripts = scriptsQ.data?.items ?? [];
  const [scriptId, setScriptId] = useState('');
  const [versionId, setVersionId] = useState('');
  const detailQ = useContentScript(scriptId || undefined, Boolean(scriptId));
  const versions = detailQ.data?.versions ?? [];
  const checksQ = useComplianceChecks({ versionId }, Boolean(versionId));
  const latestFormal = (checksQ.data?.items ?? []).find((item) => item.trigger === 'formal');
  const runCheck = useRunComplianceCheck();
  const [checking, setChecking] = useState<CheckingMode>(null);
  const [result, setResult] = useState<ComplianceCheckOut | null>(null);
  const [testText, setTestText] = useState('');
  const [textResult, setTextResult] = useState<ComplianceCheckOut | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!scriptId) {
      setVersionId('');
      return;
    }
    const list = detailQ.data?.versions ?? [];
    if (list.length === 0) {
      setVersionId('');
      return;
    }
    if (!list.some((item) => item.id === versionId)) {
      setVersionId(detailQ.data?.currentVersion?.id ?? list[0].id);
    }
  }, [scriptId, detailQ.data, versionId]);

  const checkVersion = async (persist: boolean) => {
    if (!versionId) return;
    setError('');
    setChecking(persist ? 'formal' : 'version');
    try {
      const data = await runCheck.mutateAsync({ versionId, persist });
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : '预检失败');
    } finally {
      setChecking(null);
    }
  };

  const checkText = async () => {
    const text = testText.trim();
    if (!text) {
      setError('先贴一段要试跑的文字');
      return;
    }
    setError('');
    setChecking('text');
    try {
      const data = await runCheck.mutateAsync({ text, persist: false });
      setTextResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : '试跑失败');
    } finally {
      setChecking(null);
    }
  };

  const busy = checking !== null;

  return (
    <Panel>
      <PanelHeader title="预检工作台" meta={result ? (result.passed ? '通过' : '未通过') : undefined} />
      <div className="flex flex-col gap-2">
        <TextInput
          aria-label="搜索脚本"
          value={scriptKeyword}
          onChange={(e) => setScriptKeyword(e.target.value)}
          maxLength={80}
          placeholder="按标题搜索脚本"
        />
        <Select
          aria-label="选择脚本"
          value={scriptId}
          options={[
            {
              value: '',
              label: scriptsQ.isLoading
                ? '脚本加载中…'
                : scriptsQ.isError
                  ? '脚本加载失败'
                  : scripts.length
                    ? '选择脚本'
                    : keyword
                      ? '没有匹配的脚本'
                      : '还没有脚本',
            },
            ...scripts.map((script) => ({
              value: script.id,
              label: `${script.title || '未命名脚本'} · v${script.currentVersionNo ?? 0}`,
            })),
          ]}
          onChange={(e) => {
            setScriptId(e.target.value);
            setVersionId('');
            setResult(null);
            setError('');
          }}
        />
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="选择版本"
            value={versionId}
            disabled={!scriptId || versions.length === 0}
            options={[
              {
                value: '',
                label: detailQ.isLoading ? '版本加载中…' : versions.length ? '选择版本' : '暂无可选版本',
              },
              ...versions.map((version) => ({
                value: version.id,
                label:
                  version.id === detailQ.data?.currentVersion?.id
                    ? `v${version.versionNo} · 当前`
                    : `v${version.versionNo}`,
              })),
            ]}
            onChange={(e) => {
              setVersionId(e.target.value);
              setResult(null);
              setError('');
            }}
            className="min-w-32 flex-1"
          />
          <Button
            size="sm"
            disabled={!versionId || busy}
            loading={checking === 'version'}
            onClick={() => void checkVersion(false)}
          >
            预检
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={!versionId || busy}
            loading={checking === 'formal'}
            onClick={() => void checkVersion(true)}
          >
            正式预检
          </Button>
        </div>
        {versionId && (
          <p className="text-meta text-ink-mute">
            {latestFormal
              ? `最近正式预检：${latestFormal.passed ? '通过' : '未通过'}（高 ${latestFormal.high ?? 0} · 中 ${latestFormal.medium ?? 0} · 低 ${latestFormal.low ?? 0}） · ${formatDateTime(latestFormal.createdAt)}`
              : '尚未正式预检'}
          </p>
        )}
        {error && (
          <p role="alert" className="text-meta text-danger">
            {error}
          </p>
        )}
      </div>

      <div className="mt-3">
        {scriptsQ.isError ? (
          <ErrorState
            title="脚本加载失败"
            error={scriptsQ.error}
            onRetry={() => void scriptsQ.refetch()}
          />
        ) : detailQ.isLoading || scriptsQ.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : result ? (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <CheckStats
                high={result.high}
                medium={result.medium}
                low={result.low}
                passed={result.passed}
              />
              <span className="text-meta text-ink-mute">
                {result.trigger === 'formal' ? '正式预检' : '实时预检'} · 扫描 {result.ruleCount ?? 0} 条规则
              </span>
            </div>
            <HitList hits={result.hits} emptyText="没有命中，可以提交送审单" />
          </div>
        ) : (
          <EmptyState
            title="选择一个脚本版本开始预检"
            description="正式预检会保存记录；高风险和中风险清零后才能提交送审单。"
          />
        )}
      </div>

      <div className="mt-4 border-t border-line-soft pt-3">
        <p className="text-meta text-ink-soft">临时文本试跑</p>
        <textarea
          aria-label="临时试跑文本"
          value={testText}
          onChange={(e) => setTestText(e.target.value)}
          rows={2}
          maxLength={8000}
          placeholder="贴一段口播或字幕，只试跑规则，不保存"
          className="mt-1 w-full resize-y rounded-md border border-line bg-panel px-2.5 py-2 text-xs leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
        />
        <div className="mt-1.5 flex justify-end">
          <Button
            size="sm"
            disabled={busy || !testText.trim()}
            loading={checking === 'text'}
            onClick={() => void checkText()}
          >
            试跑
          </Button>
        </div>
        {textResult && (
          <div className="mt-2 flex flex-col gap-2">
            <CheckStats
              high={textResult.high}
              medium={textResult.medium}
              low={textResult.low}
              passed={textResult.passed}
            />
            <HitList hits={textResult.hits} emptyText="没有命中" />
          </div>
        )}
      </div>
    </Panel>
  );
}
