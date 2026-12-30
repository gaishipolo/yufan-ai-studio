import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Plus, Save, Trash2 } from 'lucide-react';
import {
  Button,
  Chip,
  ErrorState,
  Notice,
  PageHeader,
  Panel,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCreativeScript,
  useTagGroups,
  useUpdateCreativeScript,
} from '@app/entities/teardown/api/teardown.queries';
import type { CreativeScriptOut } from '@/shared/api/schema';

const FALLBACK_SEGMENTS = [
  '场景钩子',
  '对比悬念',
  '痛点共情',
  '引出产品',
  '实测演示',
  '产品介绍',
  '场景痛点',
  '卖点强化',
  '信任背书',
  '价格福利',
  '引导直播间',
  '限时活动',
  '结尾收束',
];
const FALLBACK_CATEGORIES = [
  '口播',
  '剧情',
  '实测对比',
  '反差',
  '开箱测评',
  '伪实拍',
  '混剪',
  '场景种草',
  '其他',
];

interface ShotDraft {
  index: number;
  segment: string;
  durationSec: number;
  speaker: string;
  voiceover: string;
  visualPrompt: string;
}

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  pending_review: '待审',
  changes_requested: '需改',
  approved: '通过',
};

function shotFromApi(shot: {
  index?: number;
  segment?: string;
  durationSec?: number;
  speaker?: string;
  voiceover?: string;
  visualPrompt?: string;
}, fallbackIndex: number): ShotDraft {
  return {
    index: shot.index ?? fallbackIndex,
    segment: shot.segment ?? '',
    durationSec: shot.durationSec ?? 3,
    speaker: shot.speaker ?? '',
    voiceover: shot.voiceover ?? '',
    visualPrompt: shot.visualPrompt ?? '',
  };
}

function blankShot(index: number): ShotDraft {
  return { index, segment: '', durationSec: 5, speaker: '', voiceover: '', visualPrompt: '' };
}

function fromData(data: CreativeScriptOut): ShotDraft[] {
  const shots = (data.body?.shots ?? []).map((s, i) => shotFromApi(s, i + 1));
  return shots.length ? shots : [blankShot(1)];
}

function groupNames(
  groups: { name: string; tags?: { name: string; active?: boolean; sortOrder?: number }[] }[] | undefined,
  groupName: string,
  fallback: string[],
): string[] {
  const group = (groups ?? []).find((g) => g.name === groupName);
  const names = (group?.tags ?? [])
    .filter((t) => t.active !== false && t.name)
    .slice()
    .sort((a, b) => (a.sortOrder ?? 0) - (b.sortOrder ?? 0))
    .map((t) => t.name);
  const uniq = Array.from(new Set(names));
  return uniq.length ? uniq : fallback;
}

export default function ScriptDeskPage() {
  const { scriptId } = useParams();
  const navigate = useNavigate();
  const canManage = useCan('teardown:manage');
  const scriptQ = useCreativeScript(scriptId);
  const groupsQ = useTagGroups();
  const update = useUpdateCreativeScript();

  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('');
  const [shots, setShots] = useState<ShotDraft[]>([blankShot(1)]);
  const [dirty, setDirty] = useState(false);
  const loadedForRef = useRef('');

  useEffect(() => {
    const data = scriptQ.data;
    if (!data || loadedForRef.current === data.id) return;
    loadedForRef.current = data.id;
    setTitle(data.title ?? '');
    setCategory(data.category ?? '');
    setShots(fromData(data));
    setDirty(false);
  }, [scriptQ.data]);

  const segmentOptions = useMemo(() => {
    const names = groupNames(groupsQ.data, '结构段落名', FALLBACK_SEGMENTS);
    return [{ value: '', label: '未标段落' }, ...names.map((n) => ({ value: n, label: n }))];
  }, [groupsQ.data]);

  const categoryOptions = useMemo(() => {
    const names = groupNames(groupsQ.data, '创意形式', FALLBACK_CATEGORIES);
    return [{ value: '', label: '未分类' }, ...names.map((n) => ({ value: n, label: n }))];
  }, [groupsQ.data]);

  const patchShot = (i: number, patch: Partial<ShotDraft>) => {
    setShots((prev) => prev.map((s, idx) => (idx === i ? { ...s, ...patch } : s)));
    setDirty(true);
  };
  const addShot = () => {
    setShots((prev) => [...prev, blankShot(prev.length + 1)]);
    setDirty(true);
  };
  const removeShot = (i: number) => {
    if (shots.length <= 1) return;
    setShots((prev) => prev.filter((_, idx) => idx !== i).map((s, idx) => ({ ...s, index: idx + 1 })));
    setDirty(true);
  };

  const save = () => {
    const data = scriptQ.data;
    if (!data) return;
    update.mutate(
      {
        id: data.id,
        body: {
          title: title.trim(),
          category,
          body: { shots: shots.map((s, i) => ({ ...s, index: i + 1 })) },
        },
      },
      {
        onSuccess: () => {
          setDirty(false);
          toast('已保存', 'success');
        },
        onError: (e) => toast(e instanceof Error ? e.message : '保存失败', 'error'),
      },
    );
  };

  if (scriptQ.isLoading) {
    return (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-10 w-60" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (scriptQ.isError) {
    return (
      <ErrorState
        title="脚本加载失败"
        error={scriptQ.error}
        onRetry={() => void scriptQ.refetch()}
      />
    );
  }
  const data = scriptQ.data;
  if (!data) return null;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="写作台"
        meta={
          <span className="flex items-center gap-2">
            <Chip>{STATUS_LABEL[data.status ?? 'draft'] ?? '草稿'}</Chip>
            <span>{data.ownerName || '—'}</span>
          </span>
        }
        actions={
          <div className="flex items-center gap-1.5">
            <Button size="sm" icon={<ArrowLeft size={13} />} onClick={() => navigate('/teardown/scripts')}>
              返回列表
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon={<Save size={13} />}
              loading={update.isPending}
              disabled={!canManage || !dirty}
              title={!canManage ? '需要管理权限' : undefined}
              onClick={save}
            >
              保存
            </Button>
          </div>
        }
      />

      {!canManage && <Notice tone="warning">只读：修改脚本需要「管理权限」（teardown:manage）。</Notice>}

      <Panel className="flex flex-col gap-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_180px]">
          <div className="flex flex-col gap-1">
            <span className="text-meta text-ink-mute">标题</span>
            <input
              aria-label="标题"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                setDirty(true);
              }}
              maxLength={160}
              placeholder="未命名脚本"
              disabled={!canManage}
              className="w-full rounded-lg border border-line bg-panel px-3 py-2 text-title font-semibold text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
            />
          </div>
          <div className="flex flex-col gap-1">
            <span className="text-meta text-ink-mute">分类（创意形式）</span>
            <Select
              aria-label="分类"
              block
              value={category}
              disabled={!canManage}
              onChange={(e) => {
                setCategory(e.target.value);
                setDirty(true);
              }}
              options={categoryOptions}
            />
          </div>
        </div>

        <div className="flex flex-col gap-2.5">
          {shots.map((shot, i) => (
            <article
              key={shot.index + '-' + i}
              className="rounded-lg border border-line-soft bg-panel-soft/40 p-3"
            >
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="text-meta font-medium text-ink">镜 {i + 1}</span>
                <Select
                  aria-label={`第 ${i + 1} 镜段落`}
                  value={shot.segment}
                  disabled={!canManage}
                  onChange={(e) => patchShot(i, { segment: e.target.value })}
                  options={segmentOptions}
                />
                <label className="flex items-center gap-1 text-meta text-ink-mute">
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={shot.durationSec}
                    disabled={!canManage}
                    onChange={(e) => patchShot(i, { durationSec: Number(e.target.value) || 0 })}
                    aria-label={`第 ${i + 1} 镜时长（秒）`}
                    className="w-16 rounded-lg border border-line bg-panel px-2 py-1 text-meta text-ink outline-none focus:border-primary focus:ring-2 focus:ring-primary/70"
                  />
                  秒
                </label>
                <TextInput
                  value={shot.speaker}
                  disabled={!canManage}
                  onChange={(e) => patchShot(i, { speaker: e.target.value })}
                  placeholder="说话人"
                  aria-label={`第 ${i + 1} 镜说话人`}
                  maxLength={40}
                  className="w-28"
                />
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Trash2 size={13} />}
                  disabled={!canManage || shots.length <= 1}
                  onClick={() => removeShot(i)}
                >
                  删除
                </Button>
              </div>
              <textarea
                rows={2}
                value={shot.voiceover}
                disabled={!canManage}
                onChange={(e) => patchShot(i, { voiceover: e.target.value })}
                placeholder="台词（口播）"
                aria-label={`第 ${i + 1} 镜台词`}
                maxLength={2000}
                className={inputCls}
              />
              <input
                value={shot.visualPrompt}
                disabled={!canManage}
                onChange={(e) => patchShot(i, { visualPrompt: e.target.value })}
                placeholder="拍摄要求 / 画面"
                aria-label={`第 ${i + 1} 镜拍摄要求`}
                maxLength={2000}
                className={inputCls + ' mt-2'}
              />
            </article>
          ))}
        </div>

        <div>
          <Button size="sm" icon={<Plus size={13} />} disabled={!canManage} onClick={addShot}>
            加一个分镜
          </Button>
        </div>
      </Panel>
    </div>
  );
}
