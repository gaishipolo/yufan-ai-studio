import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Notice, Panel } from '@/shared/ui';
import { driverApi } from '@/entities/model/api/driver.api';
import { CACHE_PREFIX } from '@/shared/api/query-keys';
import { ApiError } from '@/shared/api/types';

/**
 * 任务中心卡片显示哪些标签、能按哪些标签筛选：按**一级标签**配置。
 *
 * 勾了「产品」，任务卡上就只摆产品这个维度下面的二级取值（6030、T35…），
 * 任务中心的标签筛选也只列这些取值；没勾的维度下那些标签既不显示也不能筛。
 * 一个都不勾 = 卡片显示素材上的全部标签，筛选也可选全部 ——
 * 这一项是**收窄**工具，不是开关。
 *
 * 为什么不用运行时配置那一栏的文本框：那里填的是字符串，写错了不报错、
 * 只是卡片上一个标签都不显示。这里勾的是词表里真实存在的一级标签，
 * 后端写入前还会再校验一遍。
 */
export default function TagDimensionsSection() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ['ops', 'tag-dimensions'],
    queryFn: driverApi.tagDimensions,
  });
  const [picked, setPicked] = useState<string[]>([]);
  /* 用户改过之后就别再用服务器的值覆盖草稿。 */
  const [dirty, setDirty] = useState(false);
  /* 刚存下去的那批 id：等服务器回读到它，才算「存住了」。
     在那之前一律用本地这份 —— 否则保存成功后 effect 会拿**保存前**的
     旧数据把刚勾的维度取消掉，看着像没存上。 */
  const [pending, setPending] = useState<string[] | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!query.data) return;
    const server = query.data.configured ?? [];
    if (pending) {
      const same =
        server.length === pending.length &&
        server.every((id) => pending.includes(id));
      if (!same) return;
      setPending(null);
      setDirty(false);
      setPicked(server);
      return;
    }
    if (!dirty) setPicked(server);
  }, [query.data, pending, dirty]);

  const mutation = useMutation({
    mutationFn: (ids: string[]) => driverApi.updateTagDimensions(ids),
    onSuccess: (result) => {
      const ids = result.configured ?? [];
      setPicked(ids);
      setPending(ids);
      setSaved(true);
      /* 让下一次拉取带回服务器上的真值：只有回读到同一批 id，
         这一笔才算真的存住了。 */
      void queryClient.invalidateQueries({ queryKey: ['ops', 'tag-dimensions'] });
      /* 卡片上的标签是**后端随任务一起返回**的：配置一改，任务中心那一屏
         的缓存就是旧的。而 feed 只在「有任务正在跑」时才轮询，没有任务在跑
         时它永远不会自己更新；全局 staleTime 30 秒也救不了 —— 切回页面时
         缓存还没过期，压根不会重新拉。不主动失效的话，用户得整页刷新才看到
         新配置。
         两个前缀都失效：tasks 是任务中心，images 是生图工作台那一屏。
         不用 refetchType: 'all'：那会把历史筛选组合的缓存条目挨个重拉一遍
         （每个组合一次请求）。默认的 'active' 只标脏，下次进页面照常拉。 */
      void queryClient.invalidateQueries({ queryKey: CACHE_PREFIX.tasks });
      void queryClient.invalidateQueries({ queryKey: CACHE_PREFIX.images });
    },
  });

  function toggle(id: string) {
    setSaved(false);
    setDirty(true);
    setPicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  const dimensions = query.data?.dimensions ?? [];
  const editable = query.data?.editable !== false;

  return (
    <Panel className="p-4">
      <section aria-label="任务中心标签维度">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
          <div>
            <h2 className="text-lead font-semibold tracking-[.2px] text-ink">
              任务中心标签维度
            </h2>
            <p className="mt-0.5 text-micro text-ink-mute">
              勾选一级标签，任务卡只显示它下面的二级标签，任务中心也按这些标签筛选
            </p>
          </div>
          <Button
            onClick={() => mutation.mutate(picked)}
            disabled={mutation.isPending || !dirty || !editable}
            aria-label="保存标签维度"
          >
            {mutation.isPending ? '保存中…' : '保存'}
          </Button>
        </div>

        {query.isLoading && <p className="mt-4 text-meta text-ink-mute">加载配置中…</p>}
        {query.isError && (
          <Notice tone="error" title="配置读取失败" className="mt-3">
            {query.error instanceof ApiError ? query.error.message : '请查看后端日志'}
          </Notice>
        )}
        {mutation.isError && (
          <Notice tone="error" title="保存失败" className="mt-3">
            {mutation.error instanceof ApiError ? mutation.error.message : '请查看后端日志'}
          </Notice>
        )}
        {saved && (
          <Notice tone="success" title="已生效" className="mt-3">
            任务中心下次打开即按新配置显示与筛选
          </Notice>
        )}
        {!editable && (
          <Notice tone="info" title="由环境变量提供" className="mt-3">
            这一项由进程环境变量提供，页面改动不会影响生效值
          </Notice>
        )}

        {!query.isLoading && !query.isError && (
          <div className="mt-4 flex flex-col gap-2">
            {dimensions.length === 0 ? (
              <p className="text-meta text-ink-mute">
                素材库里还没有一级标签。先去资产库建标签，再回这里勾选。
              </p>
            ) : (
              dimensions.map((dimension) => {
                const values = dimension.values ?? [];
                return (
                  <label
                    key={dimension.id}
                    className="flex cursor-pointer items-center gap-2.5 rounded-card border border-line-soft bg-panel-soft/60 px-3.5 py-2.5"
                  >
                    <input
                      type="checkbox"
                      className="h-3 w-3 shrink-0 accent-primary"
                      checked={picked.includes(dimension.id)}
                      disabled={!editable}
                      onChange={() => toggle(dimension.id)}
                    />
                    <span className="shrink-0 text-meta font-medium text-ink">
                      {dimension.name}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-micro text-ink-mute">
                      {values.length
                        ? values.map((value) => value.name).join(' · ')
                        : '没有二级取值（它本身就是一个可直接标记的词）'}
                    </span>
                  </label>
                );
              })
            )}
            <p className="text-micro text-ink-mute">
              一个都不勾 = 任务卡显示素材上的全部标签，标签筛选也可选全部（与配置之前一致）。
            </p>
          </div>
        )}
      </section>
    </Panel>
  );
}

