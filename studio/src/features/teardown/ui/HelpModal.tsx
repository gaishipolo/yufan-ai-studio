import { Modal } from '@/shared/ui';

const ROWS: { title: string; body: string }[] = [
  { title: '创意库', body: '左侧按产品、竞品多选筛选；顶部按来源、归属、创意形式、手法与自定义标签筛选。勾选恰好 2 条可拆片对比，勾选任意多条可加入翻拍片单；有拆解权限时可勾选多条点「批量开始拆解」（单次最多 20 条，进行中或不可用视频会自动跳过并列出原因）。' },
  { title: '新建拆解', body: '右上角「新建拆解」打开采集面板：有米云按同行/竞品、赛道/行业、关键词三种入口搜索并勾选多条导入，或上传本地视频（支持一次选择多个，逐个上传并显示进度与失败项）。导入后进入创意库「待拆解」，可在创意库多选批量开始拆解。' },
  { title: '拆解报告', body: '选模板一键拆解后，左侧看视频与口播对照，右侧看「整条怎么搭的」、标签与逐镜头。点结构段、时间轴、逐镜头行或口播句子都会让视频跳到对应时间。' },
  { title: '改标签', body: '标签词表共用一套：在报告页「改标签」里可重选整条标签、结构段落名与阶段属性，也可增删标签（改的是全局词表并同步当前报告，旧报告保留快照）。逐镜头功能标签在表格里直接改。' },
  { title: '修订报告', body: '已拆解报告在详情页点「修订报告」可修改整条/逐镜头字段、卖点举证与画面文字；保存后字段标记「人工修订」，AI 洞察等统计会按新数据自动刷新。' },
  { title: 'AI 洞察', body: '按产品、竞品或归属筛选已拆解视频，自动汇总阶段分布、结构段落、标签与结构公式，并生成带出处视频的常见打法与建议；可勾选打法/建议并选参考视频带入同款脚本。' },
  { title: '产品与竞品', body: '产品、竞品都在本工作台手工维护；「收录创意」可批量设置视频的产品或归属，「查看创意」跳到创意库按它筛选。' },
  { title: '拆片对比', body: '选择两条已完成的拆解报告，按开头、中段、结尾并排对照，并生成 AI 对照结论；可交换左右或刷新对照。' },
  { title: '翻拍片单与同款脚本', body: '翻拍片单收藏待翻拍视频。点「生成同款脚本」生成可编辑脚本，弹窗会带出该报告最近保存的草稿，并可在「历史草稿」下拉切换（每次生成或重写都会新建一条草稿，不覆盖旧草稿）；确认后去生成会打开 /studio 生成工作台并预填提示词与参数，需自己在生成工作台点击提交。' },
];

export function HelpModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Modal open={open} onClose={onClose} title="使用说明" width={680}>
      <div className="flex flex-col gap-3 p-4.5">
        {ROWS.map((row) => (
          <div key={row.title} className="rounded-lg border border-line-soft bg-panel-soft/60 px-3.5 py-2.5">
            <p className="text-xs font-medium text-ink">{row.title}</p>
            <p className="mt-1 text-meta leading-relaxed text-ink-soft">{row.body}</p>
          </div>
        ))}
      </div>
    </Modal>
  );
}
