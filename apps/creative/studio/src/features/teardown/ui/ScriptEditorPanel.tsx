import { AlertTriangle } from 'lucide-react';
import { FormField, TextInput } from '@/shared/ui';
import { STUDIO_PROMPT_LIMIT, buildStudioPrompt } from '@app/entities/teardown/model/format';
import type { ScriptBody } from '@app/entities/teardown/model/types';

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

/** 同款脚本编辑区：标题、分镜与详细提示词，供生成弹窗和翻拍任务编辑共用。 */
export function ScriptEditorPanel({
  script,
  onPatchScript,
  onPatchShot,
}: {
  script: ScriptBody;
  onPatchScript: (part: Partial<ScriptBody>) => void;
  onPatchShot: (index: number, part: Partial<ScriptBody['shots'][number]>) => void;
}) {
  const fallbackPrompt = buildStudioPrompt(script, '竖屏 9:16');
  const prompt = script.videoPrompt?.trim() || fallbackPrompt;
  const tooLong = prompt.length > STUDIO_PROMPT_LIMIT;
  const referenceSlots = script.referenceSlots ?? [];
  const qualityIssues = script.qualityIssues ?? [];

  return (
    <section className="rounded-lg border border-line bg-panel-soft/40 p-3">
      <FormField label="脚本标题" htmlFor="script-title">
        <TextInput
          id="script-title"
          value={script.title}
          onChange={(e) => onPatchScript({ title: e.target.value })}
          maxLength={80}
        />
      </FormField>
      {script.summary && <p className="mt-2 text-meta leading-relaxed text-ink-mute">{script.summary}</p>}

      <div className="mt-3 flex flex-col gap-2.5">
        {script.shots.map((shot, i) => (
          <div key={shot.index} className="rounded-lg border border-line-soft bg-panel p-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-ink">镜 {shot.index}</span>
              <label className="flex items-center gap-1 text-meta text-ink-mute" htmlFor={'shot-dur-' + i}>
                时长
                <TextInput
                  id={'shot-dur-' + i}
                  type="number"
                  step="0.5"
                  min="1"
                  className="h-7 w-16 px-2 text-xs"
                  value={shot.durationSec}
                  onChange={(e) => onPatchShot(i, { durationSec: Number(e.target.value) || 1 })}
                />
                秒
              </label>
            </div>
            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
              <FormField label="口播文案" htmlFor={'shot-voice-' + i}>
                <textarea
                  id={'shot-voice-' + i}
                  rows={2}
                  value={shot.voiceover}
                  onChange={(e) => onPatchShot(i, { voiceover: e.target.value })}
                  className={inputCls}
                />
              </FormField>
              <FormField label="画面提示词" htmlFor={'shot-visual-' + i}>
                <textarea
                  id={'shot-visual-' + i}
                  rows={2}
                  value={shot.visualPrompt}
                  onChange={(e) => onPatchShot(i, { visualPrompt: e.target.value })}
                  className={inputCls}
                />
              </FormField>
            </div>
          </div>
        ))}
      </div>

      <div className="mt-3 border-t border-line-soft pt-2.5">
        <FormField label="详细提示词" htmlFor="script-video-prompt">
          <textarea
            id="script-video-prompt"
            rows={10}
            value={script.videoPrompt ?? ''}
            onChange={(e) => onPatchScript({ videoPrompt: e.target.value })}
            placeholder="生成后按分段格式展示，可继续编辑；留空则回退使用上方分镜拼接的提示词"
            maxLength={8000}
            className={inputCls}
          />
        </FormField>
        {qualityIssues.length > 0 && (
          <ul className="mt-2 flex flex-col gap-1">
            {qualityIssues.map((issue, i) => (
              <li key={i} className="flex items-start gap-1 text-meta text-danger">
                <AlertTriangle size={12} className="mt-0.5 shrink-0" />
                <span className="min-w-0 break-words">{issue}</span>
              </li>
            ))}
          </ul>
        )}
        {referenceSlots.length > 0 && (
          <div className="mt-2 flex flex-col gap-1.5">
            <span className="text-meta text-ink-mute">参考图清单</span>
            <div className="flex min-w-0 flex-col gap-1.5">
              {referenceSlots.map((slot) => (
                <span
                  key={slot.index}
                  className="inline-flex max-w-full min-w-0 items-start rounded-xs border border-line-soft bg-panel-soft px-1.5 py-px text-left text-meta leading-[16px] text-ink-soft"
                >
                  <span className="min-w-0 break-words">
                    {`参考图${slot.index} · ${slot.role}${slot.note ? '：' + slot.note : ''}`}
                  </span>
                </span>
              ))}
            </div>
          </div>
        )}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line-soft pt-2.5">
        <span className={tooLong ? 'font-mono text-meta text-danger' : 'font-mono text-meta text-ink-mute'}>
          提示词 {prompt.length} / {STUDIO_PROMPT_LIMIT} 字
        </span>
        {tooLong && (
          <span className="inline-flex items-center gap-1 text-meta text-danger">
            <AlertTriangle size={12} /> 超过生成工作台上限，请精简口播或画面描述
          </span>
        )}
      </div>
    </section>
  );
}
