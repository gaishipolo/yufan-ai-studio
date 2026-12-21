import { useMixcutVoiceoverTerms } from '@app/entities/mixcut/api/mixcut.queries';
import { ApiError } from '@/shared/api/types';
import { Notice, Panel } from '@/shared/ui';

/**
 * 口播词表（只读）：ASR 校对中反复出现的错误形式 → 正确形式 → 备注。
 *
 * 第一版是后端静态内容（ADR-0010 决策 5）：只展示，不参与判重，也不写入
 * ASR prompt；歧义项标注「待确认」。这里不做编辑/保存入口——没有 CRUD，
 * 也没有版本化。
 */
export default function VoiceoverTermsSection() {
  const query = useMixcutVoiceoverTerms();
  const terms = query.data ?? [];

  return (
    <Panel className="p-4">
      <section aria-label="口播词表">
        <h2 className="text-lead font-semibold tracking-[.2px] text-ink">
          口播词表（只读）
        </h2>
        <p className="mt-0.5 text-micro text-ink-mute">
          ASR 校对中反复出现的错误形式；仅展示，不参与判重。歧义项标注「待确认」。
        </p>

        {query.isLoading && <p className="mt-4 text-meta text-ink-mute">加载词表中…</p>}
        {query.isError && (
          <Notice tone="error" title="词表读取失败" className="mt-3">
            {query.error instanceof ApiError ? query.error.message : '请查看后端日志'}
          </Notice>
        )}

        {!query.isLoading && !query.isError && terms.length === 0 && (
          <p className="mt-4 text-meta text-ink-mute">暂无词表。</p>
        )}

        {!query.isLoading && !query.isError && terms.length > 0 && (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full border-collapse text-left text-meta">
              <thead>
                <tr className="border-b border-line-soft text-ink-soft">
                  <th scope="col" className="py-2 pr-4 font-medium">
                    错误形式
                  </th>
                  <th scope="col" className="py-2 pr-4 font-medium">
                    正确形式
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    备注
                  </th>
                </tr>
              </thead>
              <tbody>
                {terms.map((term) => (
                  <tr
                    key={term.wrong}
                    className="border-b border-line-soft/60 align-top last:border-0"
                  >
                    <td className="py-2 pr-4 text-ink">{term.wrong}</td>
                    <td className="py-2 pr-4 text-ink">{term.correct}</td>
                    <td className="py-2 text-ink-mute">{term.note || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </Panel>
  );
}