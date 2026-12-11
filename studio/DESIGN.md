---
version: 3.0
name: oura-warm-paper
description: Oura 暖纸设计系统在本仓库的落地契约：奶油纸底、白卡、暖石灰、唯一行动蓝；统一 OPPO Sans（标题与正文同一字族，层级靠字号/字重/色彩）；平面填充 + 发丝线，不用玻璃拟态；昼夜双主题。实现以 tailwind.config.js 与 src/index.css 双主题变量为唯一 token 来源；上游设计来源见仓库根 DESIGN.md。
colors:
  canvas: "light #f7f1e8 / dark #121110"
  surface: "light #ffffff / dark #191918"
  panel: "light #ffffff / dark #201f1d"
  panel-soft: "light #f3ece0 / dark #272521"
  ink: "light #1c1b1a / dark #f7f1e8"
  ink-soft: "light #4a4741 / dark #d6ccbd"
  ink-mute: "light #6f6b64 / dark #a8a5a0"
  line: "light #e1dcd3 / dark #3a3731"
  primary: "light #4a4741 stone / dark #d8cfc0"
  cta: "light #2a72de action blue / dark #2a72de"
  gold: "light #af751b / dark #ddaa61"
  brand: "light #c93a24 / dark #c94a34"
  ok: "light #3f6a48 / dark #8fae8a"
  warn: "light #a2761f / dark #d8ab5e"

typography:
  display: "OPPO Sans, weight 400 (OPPO 无 300；标题用 400/500)"
  body: "OPPO Sans；Noto Sans SC 仅在 OPPO CDN 不可用时离线回退"
  mono: "JetBrains Mono"
  micro: "11px / 1.45"
  meta: "12.5px / 1.5"
  xs: "13.5px / 1.5"
  body-size: "15px / 1.58"
  lead: "17px / 1.45"
  title: "21px / 1.35"
  h1: "32px / 1.2"
  stat: "36px / 1.08"
  hero: "42px / 1.15"

rounded:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 12px
  xl: 24px
  card: 24px
  panel: 24px
  hero: 40px
  pill: 999px
---

# 暖纸 · 设计契约（Oura）

## Overview

这是一张**奶油纸**：默认表面是 `canvas`（#f7f1e8），白卡浮在纸上，
暖石灰做字与描边，全站唯一**行动蓝**只给主按钮。
标题与正文统一 OPPO Sans；标题靠字号/字重建立层级。
平面填充 + 1px 发丝线；不用毛玻璃、不在页底叠渐变；阴影只给浮层与弹窗。

不要用玻璃拟态、蓝紫渐变、满屏药丸；不要把金色放到按钮上。

## Colors

| 角色 | token | 只表示 |
|---|---|---|
| 行动蓝 | `cta` | 主转化按钮（一屏最多一次） |
| 暖石灰 | `primary` | 字标、次级按钮、描边、链接、选中与焦点 |
| 墨黑 | `ink` / `ink-soft` / `ink-mute` | 一切文字与分隔的层级 |
| 芥末金 | `gold` | 点缀、数据、插画与页头细线；不上按钮 |
| 赤陶红 | `brand` / `danger` | 正在跑、失败、排队、报错 |
| 橄榄 | `ok` | 成功与完成 |
| 赭土 | `warn` | 需留意 |
| 黏土棕 | `quote` | 引用高亮（`{{slot}}`、@提及） |
| 奶油纸 | `canvas` / `canvas-deep` | 页面底色，不铺白 |

蓝色只属于主 CTA；颜色本身不承载语义，状态必须同时有文字或图标。

## Typography

- 标题：`font-serif`（兼容别名，实际 OPPO Sans）或 `font-sans`；字重使用 400/500（OPPO 无 300，`font-light` 实际按 400）；页头 `text-h1`，登录大字报 `text-hero`。
- 正文：`font-sans`（OPPO Sans），`text-body`；OPPO CDN 不可用时离线回退 Noto Sans SC。
- 数据：`font-mono`（JetBrains Mono，保留等宽）+ `tabular-nums`（时长、尺寸、计数、时间码）。
- 字号只取上表档位；`text-[Npx]` 不允许。
- 标题使用 400/500；控件与强调不超过 600（600 复用 Medium 文件）；`font-bold` 只给字标。

## Layout

- 间距取 Tailwind 刻度；18px 用 `4.5`（`p-4.5`），不写 `p-[18px]`。
- 卡片内边距 12–24px；让空奶油充当结构，不要用更多色块填满。
- 桌面工作台两栏：主内容 + 400px 操作栏；窄屏操作栏落到内容下方，并提供底部固定操作条。

## Elevation & Depth

- 平面：卡片与面板用白底 + 1px 发丝线，不投影；页面靠色面与世界切换分层。
- 阴影只给浮层、弹窗、悬浮预览，且保持柔和低透明度。
- 层级 token：`z-media(1) / z-overlay(2) / z-drawer(60) / z-popover(150) / z-toast(200)`。
- 封面暗角用 `bg-cover-shade`。

## Shapes

- 动作按钮 = 药丸（`rounded-pill`）；图标按钮 = 圆形。
- 卡片 / 面板 = 24px（`rounded-card` / `rounded-panel`）；输入 = 12px（`rounded-lg`）。
- 徽章 / chip = 4px 小标签（`rounded-xs`）；大媒体可用 40px（`rounded-hero`）。
- 封面兜底使用暖纸渐变；高饱和色块只出现在真实素材里。

## Components

- 主按钮：唯一行动蓝药丸（`bg-cta`）；次级按钮：石灰描边药丸；危险：赤陶红药丸。
- 页签：`block` 变体为石灰实心药丸；`underline` 变体为石灰下划线。
- 表单聚焦：石灰描边 + `ring-primary/70`；错误态用 `danger` 并带文字。
- 页面必须有唯一 `h1`（PageHeader 或登录页表单标题）；层级不跳级。
- 空态、错误、加载、禁用、选中都必须有文字或形状提示，不只靠颜色。
- 所有交互控件必须有可见焦点环与可访问名称。
- 弹窗打开时背景 inert；关闭后焦点归还触发元素；Esc 只关闭最上层。
- Toast 警告/错误停留更久，悬停或键盘聚焦时暂停消失。
- 组件实现位置：`shared/ui/Button`、`IconButton`、`Tabs`、`Segmented`、`Modal`、`Toaster`、`FormField`。
- 表单控件优先用设计系统基元；原生 `<input>/<select>/<textarea>` 只在需要特定语义时使用，并自行保留 label、错误与焦点样式。
- 交互状态：default / hover / focus-visible / active / disabled / loading / empty / error / selected 都要实现；hover 只能做增强，不能是唯一入口。

## Accessibility

- 正文对比度 ≥ 4.5:1，大字 ≥ 3:1；`ink-mute` 在纸面上必须 ≥ 4.5:1。
- 图标按钮必须有 `aria-label`；搜索框不能只用 placeholder 当名称。
- 表单错误要与字段关联（`aria-describedby`），必填项对读屏可见。
- 尊重 `prefers-reduced-motion`；触控目标 ≥ 24×24。

## Do's and Don'ts

**Do**
- 默认奶油纸底；白色只给卡片、输入与浮层。
- 用 token 表达颜色、字号、圆角、阴影、层级。
- 蓝色只给主 CTA；其余动作一律石灰描边药丸。
- 用字号/字重差建立层级，而不是更多颜色。

**Don't**
- 不把行动蓝用于链接、图标或装饰；不把金色放到按钮上。
- 不新增裸十六进制色、任意字号/阴影/层级/渐变。
- 不用毛玻璃、页底渐变或重阴影伪造层级。
- 不用 CSS 阴影伪造卡片层级；不隐藏必要的焦点状态。