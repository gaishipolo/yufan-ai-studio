# 混剪工作台 · 开源参考调研

> 日期：2026-11-30｜配套：[`MIXCUT_WORKBENCH_DESIGN_2026-11-30.md`](./MIXCUT_WORKBENCH_DESIGN_2026-11-30.md)
> 目的：在动手写 ffmpeg 命令与时间线编辑器之前，先看成熟项目怎么解同类问题，避免自造轮子与踩别人踩过的坑。

---

## 0. 结论速览

| 参考项目 | 星数 | 语言 | 许可 | 对我们的用处 |
|---|---|---|---|---|
| [remotion-dev/remotion](https://github.com/remotion-dev/remotion) | 76.7k | TypeScript | **双层许可**（见 §3） | 有 `player` / `timeline-utils` / `transitions` / `studio` 等独立包；前端预览与时间线交互的现成范式 |
| [mifi/editly](https://github.com/mifi/editly) | 5.7k | TypeScript | MIT | **最接近我们场景**：声明式 ffmpeg 视频编辑，`defaults` 块 + 顺序派生时间 |
| [mifi/lossless-cut](https://github.com/mifi/lossless-cut) | 46.5k | TypeScript | GPL-2.0 | 浏览器端无损剪辑；GUI 交互与快捷键参考 |
| [AcademySoftwareFoundation/OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) | 2.1k | C++ | Apache-2.0 | 行业通用的剪辑时间线交换格式；`source_range` 等概念的来源 |
| [Zulko/moviepy](https://github.com/Zulko/moviepy) | 15.2k | Python | MIT | 十年沉淀的编程式剪辑 API；「效果 vs 时间线」的边界教训 |
| [kkroening/ffmpeg-python](https://github.com/kkroening/ffmpeg-python) | 11k | Python | Apache-2.0 | 用 Python 拼 ffmpeg，避免手拼命令行字符串 |
| [snakers4/silero-vad](https://github.com/snakers4/silero-vad) | 10.8k | Python | MIT | 若将来要做音频静音检测，这是现成的 VAD |
| [openvideodev/react-video-editor](https://github.com/openvideodev/react-video-editor) | 1.8k | TypeScript | 非标准 | Remotion + PixiJS 的浏览器剪辑器，时间线编辑器形态参考 |
| [zeeva85/OpenMontage](https://github.com/zeeva85/OpenMontage) | — | — | — | 「配置即工程」的蒙太奇合成工具，配置语法参考 |

**最有价值的一份不是代码，是文档**：
[katana-video/carrot · docs/ir-survey.md](https://github.com/katana-video/carrot/blob/main/docs/ir-survey.md)
—— 横向调研了 Shotstack / Creatomate / editly / MoviePy / OpenTimelineIO / ffmpeg 六套系统「如何把剪辑表达成数据」，
并提炼出 13 条设计原则。那份调研的目标形态与我们高度相似（同样是「把剪辑动作文本化、可被程序生成」）。

---

## 1. 最重要的一条：时间线该用「顺序派生」还是「绝对时间戳」

这是我们方案里还没定死的心脏问题。调研给出的答案是明确的。

### Shotstack（绝对时间）踩的坑

Shotstack 的每个 clip 都带 `start` + `length`（绝对时间）。后果是它的官方文档里挂着一句警告：

> "Do not place clips on a track so that their start or end times overlap. This will result in the clips flickering."

即：**schema 允许表达非法状态，而用户真的会踩到**。调研给这类现象起了个名字 —— **gap/overlap bug class**，
并下了个判断：「文档里的警告就是 schema 的 bug」。

### editly（顺序派生）的做法

editly 的 clip **按顺序播放，不记绝对时间**，时长由第一个视频层决定或显式覆盖。转场是**片段之间**的（`gl-transitions` 词汇表）。

### 结论

> **顺序派生（sequence-derived）优于绝对时间戳。**

理由，按重要性：

1. **不可能有 gap/overlap** —— 序列是**有序列表**，重叠在类型上就无法表达。这是最强的理由。
2. **不需要做算术** —— 输出时间由规划器算，人（或规则）只声明顺序与取段。
3. **和我们的规则形态天然契合** —— 规则产出的就是「顺序 + 取段」，不需要再翻译成绝对时间。

对我们的直接影响：**时间线的数据结构应该是「有序片段列表 + 每段的范围」，不是「带 start/length 的片段数组」。**
方案 §3 里 `mixcut_timeline_segments` 有 `start_offset` 字段，按这个结论**应当去掉** —— 那是绝对时间模型的残留。

---

## 2. 其他几条该直接抄的原则

### 2.1 效果不得改变时间轴（editly / MoviePy 的共同教训）

MoviePy 里 trim 是 clip 的方法，但 speed 是 `vfx.MultiplySpeed` —— **一个改变时长的操作被放进了「效果」桶**。
调研的结论：「十年用户的困惑都源于这条边界模糊」。editly 也有同类坑：
设了 `clip.duration` 就会**静默地把视频变速**去凑时长。

**规则（Principle 3 + 4）**：

- 碰时间轴的（trim / speed / concat / 转场）是**时间线词汇**
- 碰像素/采样的（裁剪 / 缩放 / 滤镜）是**效果**
- **绝不隐式变速** —— 时长对不上就报错，或者显式声明 speed

我们的规则参数里如果出现 `speed`，它必须落在时间线侧，不能混进「效果」字段。
而 `canvas_size`（缩放）属于效果侧 —— **时长不匹配必须报错，不能偷偷变速**。

### 2.2 音频：一种概念一种机制（editly 的反面教材）

editly 有**四种**重叠的音频机制：layer audio、keepSourceAudio、global audioTracks、audioFilePath。灵活，但「一件事四种说法」。

**我们的规则参数表里 `bgm_asset_id` / `bgm_volume` 是两个字段，已经违反这条。** 建议合并为一个 `audio` 对象：
`{ mode: 'source' | 'replace' | 'mix', assetId, volume }`。

### 2.3 `defaults` 块值得抄（editly）

editly 有个 `defaults` 块，放默认转场、默认片段时长等，作者侧去重。我们的规则参数表里
「每条切几秒」「画布尺寸」这类字段，九成工单取值相同 —— 应该能从默认值继承。

### 2.4 符号化标量，而不是表达式语言（carrot 的原则 11）

> `start`/`end`、百分比、负数表示「从末尾算」（Python 切片惯例）构成一个**封闭的联合类型**，
> 由规划器确定性地解析。**不是表达式语言** —— 不要 `"duration - 5"` 这种字符串，那是评测滑坡的起点。

我们的 `segment_source`（`head`/`middle`/`tail`）正是这个模式，方向对。
但**入出点也该符号化**：规则里写 `"from": -5` 表示最后 5 秒，而不是让用户算一个绝对秒数。

### 2.5 语法糖可以要，但规范核心只有一份

carrot 的原则 12：表层可以有糖（`concat: [c1, c2, c3]`），但必须能通过一个**全域确定性的 `normalize()`**
降糖到规范核心。等价性、缓存、渲染都定义在**核心**上，不在表层上。

对我们的意义：规则参数(表层) → 时间线(规范核心) → ffmpeg 命令(执行) 应该是**三段纯函数**，每段可单独 golden test。
这与我们已经定的「渲染命令是纯函数、不放 IO」一致，但更严格：**中间那步 normalize 也要是纯函数**。

---

## 3. Remotion：能力强但许可要当心

Remotion 的包结构印证了「视频能力可以拆得很细」：`player`、`timeline-utils`、`transitions`、`media-utils`、
`studio`、`captions`、`media-parser`、`compositor`…… 前端预览和渲染是分开的。

**但许可是个坑**（原文）：

> - 个人 / ≤3 名员工的营利组织 / 非营利组织 / 评估用途 → 免费，**含商用**
> - 更大规模的营利组织 → **必须购买公司许可**
> - 明确禁止：复制或修改 Remotion 代码来销售、租用、授权、转授权自己的衍生品

也就是说：如果我们的平台是给公司用的商业产品，**不能直接把 Remotion 塞进产品里**。

**但 `player` 作为「参考实现」读它的源码是完全可以的** —— 它的时间线交互、播放头同步、预览流处理是最佳实践样本。

---

## 4. 我们方案要改的地方

### 4.1 时间线模型：去掉绝对时间（据 §1）

`mixcut_timeline_segments` 去掉 `start_offset`，改为：
`track_id, order_index, asset_id, in_point, out_point, speed, volume`
输出时间由渲染时按顺序累加得出。

### 4.2 规则参数：音频合并成一个对象（据 §2.2）

`bgm_asset_id` + `bgm_volume` → `audio: { mode, assetId, volume }`。

### 4.3 规则参数：入出点符号化（据 §2.4）

`segment_source` 从枚举扩成符号表达：`{ from: 0, duration: 3 }` / `{ from: -5 }` / `{ from: 'start' }`。

### 4.4 渲染管线：三段纯函数（据 §2.5）

```
规则参数(surface) → normalize() → 时间线(canonical) → lower() → ffmpeg 计划
```
每段都是纯函数、各自 golden test。**中间那段 normalize 不能省** —— 它是「规则」到「时间线」的唯一转换点。

### 4.5 画布不匹配：报错，不隐式变速（据 §2.1）

片段尺寸不一致时 `scale+pad` 到统一画布（这是效果，合法）；
但**片段时长与规则声明不符时必须报错**，不能像 editly 那样静默变速凑数。

### 4.6 静音检测仍然排除，但记下备选（据 silero-vad）

VAD 有成熟实现（silero-vad, MIT, 10.8k★），将来要做不必从零。**第一版仍排除。**

---

## 5. 参考项目里我们暂时用不上的

- **Remotion / OpenMontage 的 AI 生成管线** —— 它们的价值在「用模型生成视频」，我们是「拼已有素材」，正交。
- **OpenTimelineIO 完整格式** —— 调研的结论是「full OTIO is the wrong weight class for authoring」：
  它为无损 NLE 交换设计，太啰嗦、太多编辑器概念（gap、enabled、marker）。**借它的概念，不用它的格式。**
- **MoviePy** —— 它的价值是那条「效果 vs 时间线」的教训，API 本身是 Python 编程式，不契合我们的 React 前端。

---

## 6. 一句话总结

**别自己发明时间线模型。** 用 editly 的「顺序派生 + defaults」和 Shotstack 的「gap/overlap 是 schema bug」教训定数据模型；
用 Remotion `player` 的源码当时间线交互的最佳实践样本（但不引入它的代码，许可不允许）；
用 carrot 的 ir-survey 那 13 条原则当评审清单 —— 我们方案里每一条数据结构决定，都能拿它对一遍。
