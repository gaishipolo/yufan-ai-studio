import { useEffect, useMemo, useState } from 'react';
import { Layers3 } from 'lucide-react';
import {
  Button,
  FormField,
  Modal,
  MultiSelect,
  Notice,
  Select,
  TextInput,
} from '@/shared/ui';
import type { MultiSelectOption } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { useModels } from '@/entities/model/api/model.queries';
import { useLibraryTags } from '@/entities/library/api/library.queries';
import { viewQuery } from '@/entities/library/model/types';
import type { LibraryTagStatOut } from '@/shared/api/schema';
import {
  usePackageScript,
  useUpdateScript,
} from '@app/entities/teardown/api/teardown.queries';
import type {
  ScriptBody,
  ScriptDraft,
  ScriptTask,
} from '@app/entities/teardown/model/types';

/** 默认模型（模型目录里没有时也会兜底列出这一项）。 */
const DEFAULT_MODEL = 'libtv-wan3.0';
const KEY_RE = /^[a-z][a-z0-9_-]{0,39}$/;

const ASPECT_OPTIONS = [
  { value: '9:16', label: '9:16 竖屏' },
  { value: '16:9', label: '16:9 横屏' },
  { value: '1:1', label: '1:1 方形' },
];
const RESOLUTION_OPTIONS = [
  { value: '480P', label: '480P' },
  { value: '720P', label: '720P' },
  { value: '1080P', label: '1080P' },
];

function defaultKeyFor(taskId: string): string {
  return 'td-' + taskId.replace(/[^a-zA-Z0-9]/g, '').toLowerCase().slice(0, 16);
}

/** 按参考槽位角色给资产库标签一个默认候选（找不到就空着，由人选择）。 */
function defaultTagsForRole(role: string, rows: LibraryTagStatOut[]): string[] {
  const tops = rows.filter((tag) => !tag.parentId);
  const pick = (name: string): string[] => {
    const hit =
      tops.find((tag) => tag.name === name) ??
      tops.find((tag) => tag.name.includes(name));
    return hit ? [hit.id] : [];
  };
  if (/服装|服饰|穿搭|造型/.test(role)) return pick('服装');
  if (/产品|主图/.test(role)) return pick('产品');
  if (/人物|角色|模特|主角/.test(role)) return pick('角色');
  if (/场景|背景/.test(role)) return pick('场景');
  return [];
}

/**
 * 「封装为模板」确认弹窗：把当前复刻脚本的提示词存成模板草稿。
 *
 * 槽位策略（用户 2026-12-25 拍板）：每条参考槽位转成一个必填的图片槽位，
 * 不做可选槽位；候选标签由人选择（按角色预选一个资产库标签）。只存草稿，
 * 不发布、不生成视频。
 */
export function PackageTemplateModal({
  task,
  script,
  onClose,
  onPackaged,
}: {
  task: ScriptTask;
  script: ScriptBody;
  onClose: () => void;
  onPackaged?: (draft: ScriptDraft) => void;
}) {
  const models = useModels('video');
  const tagsQuery = useLibraryTags({ ...viewQuery('all'), includePackMembers: true });
  const save = useUpdateScript();
  const pack = usePackageScript();
  const busy = save.isPending || pack.isPending;

  const referenceSlots = useMemo(() => script.referenceSlots ?? [], [script.referenceSlots]);
  const prompt = (script.videoPrompt ?? '').trim();
  const qualityIssues = script.qualityIssues ?? [];

  const [name, setName] = useState(() => script.title.trim() || task.itemTitle.trim() || '复刻模板');
  const [key, setKey] = useState(() => task.templateKey || defaultKeyFor(task.id));
  const [model, setModel] = useState(DEFAULT_MODEL);
  const [duration, setDuration] = useState(() => {
    const raw = Number(task.brief.durationSec || 0);
    return String(raw > 0 ? Math.max(1, Math.floor(raw + 0.5)) : 8);
  });
  const [aspectRatio, setAspectRatio] = useState('9:16');
  const [resolution, setResolution] = useState('720P');
  const [slotTags, setSlotTags] = useState<Record<string, string[]>>({});
  const [error, setError] = useState('');

  /* 资产库标签加载好之后，给还没选过标签的参考槽位填上按角色匹配的默认值。
     只补缺省项：用户清空过的槽位（键已存在、值为空数组）不会被重新填上。 */
  useEffect(() => {
    const rows = tagsQuery.data;
    if (!rows) return;
    setSlotTags((prev) => {
      let changed = false;
      const next = { ...prev };
      for (const slot of referenceSlots) {
        const k = String(slot.index);
        if (k in next) continue;
        next[k] = defaultTagsForRole(slot.role || '', rows);
        changed = true;
      }
      return changed ? next : prev;
    });
  }, [tagsQuery.data, referenceSlots]);

  const modelOptions = useMemo(() => {
    const list = models.map((m) => ({ value: m.id, label: m.label || m.id }));
    if (!list.some((option) => option.value === DEFAULT_MODEL)) {
      list.unshift({ value: DEFAULT_MODEL, label: DEFAULT_MODEL });
    }
    return list;
  }, [models]);

  const tagOptions = useMemo<MultiSelectOption[]>(() => {
    const rows = tagsQuery.data ?? [];
    const byId = new Map(rows.map((tag) => [tag.id, tag]));
    return rows.map((tag) => ({
      value: tag.id,
      label: tag.parentId ? (byId.get(tag.parentId)?.name ?? '') + ' / ' + tag.name : tag.name,
    }));
  }, [tagsQuery.data]);

  const submit = async () => {
    if (!prompt) {
      setError('这条脚本还没有生成的提示词，不能封装为模板');
      return;
    }
    if (!name.trim()) {
      setError('请填写模板名称');
      return;
    }
    const cleanKey = key.trim();
    if (!KEY_RE.test(cleanKey)) {
      setError('模板 key 只能是小写字母开头，由小写字母、数字、下划线或连字符组成，最长 40 字');
      return;
    }
    const seconds = Number(duration);
    if (!Number.isFinite(seconds) || seconds < 1) {
      setError('目标时长需为不小于 1 的数字秒');
      return;
    }
    setError('');
    try {
      /* 先保存当前编辑的提示词：封装接口读的是库里保存下来的脚本。 */
      await save.mutateAsync({ id: task.id, script });
      const cleanedTags: Record<string, string[]> = {};
      for (const slot of referenceSlots) {
        const picked = slotTags[String(slot.index)] ?? [];
        if (picked.length) cleanedTags[String(slot.index)] = picked;
      }
      const data = await pack.mutateAsync({
        id: task.id,
        payload: {
          name: name.trim(),
          key: cleanKey,
          model,
          durationSec: seconds,
          aspectRatio,
          resolution,
          slotTagIds: cleanedTags,
        },
      });
      toast('已保存为模板草稿', 'success');
      onPackaged?.(data);
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : '封装失败');
    }
  };

  return (
    <Modal open onClose={onClose} title="封装为模板" width={760}>
      <div className="flex max-h-[76vh] flex-col gap-3 overflow-y-auto p-4.5">
        <p className="text-meta text-ink-mute">
          {task.itemTitle || '参考视频'} · 提示词 {prompt.length} 字 · 参考槽位{' '}
          {referenceSlots.length} 个
        </p>

        {qualityIssues.length > 0 && (
          <Notice tone="error">
            <p>还有 {qualityIssues.length} 项未通过硬性校验，可以先修再封装：</p>
            <ul className="mt-1 flex flex-col gap-0.5">
              {qualityIssues.map((issue, i) => (
                <li key={i}>{issue}</li>
              ))}
            </ul>
          </Notice>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="模板名称" htmlFor="package-name" required>
            <TextInput
              id="package-name"
              value={name}
              maxLength={160}
              onChange={(e) => setName(e.target.value)}
            />
          </FormField>
          <FormField
            label="模板 key"
            htmlFor="package-key"
            hint="同一 key 再次封装会更新同一条草稿"
            required
          >
            <TextInput
              id="package-key"
              value={key}
              maxLength={40}
              onChange={(e) => setKey(e.target.value)}
            />
          </FormField>
          <FormField label="模型" htmlFor="package-model" required>
            <Select
              id="package-model"
              block
              options={modelOptions}
              value={model}
              onChange={(e) => setModel(e.target.value)}
            />
          </FormField>
          <FormField label="时长（秒）" htmlFor="package-duration" required>
            <TextInput
              id="package-duration"
              type="number"
              min="1"
              step="1"
              value={duration}
              onChange={(e) => setDuration(e.target.value)}
            />
          </FormField>
          <FormField label="画面比例" htmlFor="package-aspect">
            <Select
              id="package-aspect"
              block
              options={ASPECT_OPTIONS}
              value={aspectRatio}
              onChange={(e) => setAspectRatio(e.target.value)}
            />
          </FormField>
          <FormField label="分辨率" htmlFor="package-resolution">
            <Select
              id="package-resolution"
              block
              options={RESOLUTION_OPTIONS}
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
            />
          </FormField>
        </div>

        <section className="flex flex-col gap-2">
          <h3 className="text-meta font-medium text-ink-soft">参考图槽位（必填图片槽位）</h3>
          {referenceSlots.length === 0 ? (
            <p className="text-meta text-ink-mute">
              这条提示词没有声明参考图槽位，会保存为 0 槽位的纯提示词模板。
            </p>
          ) : (
            referenceSlots.map((slot) => {
              const slotKey = String(slot.index);
              return (
                <div
                  key={slotKey}
                  className="flex flex-col gap-2 rounded-lg border border-line-soft bg-panel p-3"
                >
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span className="text-xs font-medium text-ink">
                      参考图 {slot.index} · {slot.role || '参考图' + slot.index}
                    </span>
                    <span className="text-micro text-ink-mute">
                      正文里的「参考图{slot.index}…」会改写成槽位引用，编译时按顺序自动编号
                    </span>
                  </div>
                  {slot.note ? <p className="text-meta text-ink-mute">{slot.note}</p> : null}
                  <FormField label="候选标签（资产库）" htmlFor={'package-tags-' + slotKey}>
                    <MultiSelect
                      id={'package-tags-' + slotKey}
                      options={tagOptions}
                      value={slotTags[slotKey] ?? []}
                      onChange={(values) =>
                        setSlotTags((prev) => ({ ...prev, [slotKey]: values }))
                      }
                      placeholder="选择候选标签（发布前必填）"
                      emptyText="没有可选标签"
                      searchable
                      ariaLabel={'参考图 ' + slot.index + ' 候选标签'}
                    />
                  </FormField>
                </div>
              );
            })
          )}
          {tagsQuery.isError ? (
            <Notice tone="warning">
              资产库标签读取失败（可能缺少「资产库」读权限）：可以先不选，但发布前要在模板封装页给每个槽位补上候选标签。
            </Notice>
          ) : (
            <p className="text-micro text-ink-mute">
              用户要填的图片槽位发布前必须圈至少一个候选标签；草稿阶段可以先空着。
            </p>
          )}
        </section>

        {error && <Notice tone="error">{error}</Notice>}
        <Notice tone="info">
          只保存为模板草稿：不发布、不触发视频生成。之后可在「AI 工作台 → 模板封装」继续测试和发布。
        </Notice>
        <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon={<Layers3 size={13} />}
            loading={busy}
            onClick={() => void submit()}
          >
            确认封装
          </Button>
        </div>
      </div>
    </Modal>
  );
}
