---
version: 2.0
name: yufan-studio-optical-gold-glass
description: 昼夜双主题光学玻璃视觉契约：白天暖石灰岩水晶磨砂，黑夜阳极氧化黑曜石烟熏玻璃；OPPO Sans 放大字阶，哑光香槟金克制点睛，微动效尊重 prefers-reduced-motion。实现以 tailwind.config.js 与 src/index.css 双主题变量为唯一 token 来源。
colors:
  canvas: "light #efece6 / dark #0b0a09"
  surface: "light #f5f2ec / dark #14110f (glass-stage)"
  panel: "light #fffefb / dark #1b1714 (glass-panel)"
  ink: "light #1a1714 / dark #f5efe6"
  ink-soft: "light #544a41 / dark #cec2b2"
  ink-mute: "light #766b60 / dark #9b8e7e"
  gold: "light #a37b43 / dark #cfaf7b"
  cta: "light #221912 / dark #f3ece1"
  brand: "light #b24224 / dark #c95336"
  ok: "light #38684a / dark #4d8763"
  warn: "light #926a2a / dark #b88b42"

typography:
  fontFamily: "OPPO Sans (primary) + JetBrains Mono (tabular data)"
  micro: "11px / 1.45"
  meta: "12.5px / 1.5"
  xs: "13.5px / 1.5"
  body: "15px / 1.58"
  lead: "17px / 1.45"
  title: "21px / 1.35"
  h1: "32px / 1.2"
  stat: "36px / 1.08"
  hero: "42px / 1.15"

rounded:
  xs: 6px
  sm: 8px
  md: 10px
  lg: 12px
  xl: 14px
  card: 16px
  panel: 20px
  pill: 999px
---

# 纸感编辑部 · 设计契约

## Overview

这是一张**纸**，不是蓝白后台。暖纸做底、墨黑做字与实心块、朱红是唯一彩色；
标题用宋体，数据用等宽，界线用发丝线。界面服务于视频工作流：浏览素材、填模板、
盯任务、看用量，信息密度高但层级必须一眼可扫。

不要引入蓝紫渐变、玻璃拟态、满屏药丸；不要用颜色替代文字状态。

## Colors

| 角色 | token | 只表示 |
|---|---|---|
| 墨黑 | `primary` / `cta` | 行动、选中、登录 |
| 朱红 | `brand` / `danger` | 正在跑、失败、排队、报错 |
| 暖褐 | `quote` | 引用高亮（`{{slot}}`、@提及） |
| 土黄 / 墨绿 | `warn` / `ok` | 需留意 / 成功 |
| 中性 | `ink-soft` / `ink-mute` / `line` | 一切内容与分隔 |

朱红是全站唯一彩色；颜色本身不承载语义，状态必须同时有文字或图标。

## Typography

- 标题：`font-serif`（Noto Serif SC）；页头 `text-h1`，登录大字报 `text-hero`。
- 正文：`font-sans`（Noto Sans SC），`text-body` 13px。
- 数据：`font-mono` + `tabular-nums`（时长、尺寸、计数、时间码）。
- 字号只取上表档位；`text-[Npx]` 不允许。
- 字重不超过 600；`font-bold` 只给字标与行内强调。

## Layout

- 间距取 Tailwind 刻度；18px 用 `4.5`（`p-4.5`），不写 `p-[18px]`。
- 卡片内边距 12px 左右；同一屏内不要在直角与药丸之间反复切换形状语言。
- 桌面工作台两栏：主内容 + 400px 操作栏；窄屏操作栏落到内容下方，并提供底部固定操作条。

## Elevation & Depth

- 阴影只给浮层、弹窗、悬浮预览；面板与卡片用发丝线 + 纸色差，不投影。
- 层级 token：`z-media(1) / z-overlay(2) / z-drawer(60) / z-popover(150) / z-toast(200)`。
- 封面暗角用 `bg-cover-shade`；启动底色用 `bg-page-wash`。

## Shapes

- 圆角：角标/徽章 2px，按钮/输入 3px，卡片/面板 4px，圆物用 `rounded-full`。
- **chip 例外**：筛选/标签类 chip 可用 `rounded-pill`；动作按钮、页签、状态角标仍用直角。
- 封面兜底使用暖纸渐变；高饱和色块只出现在真实素材里。

## Components

- 页面必须有唯一 `h1`（PageHeader 或登录页表单标题）；层级不跳级。
- 空态、错误、加载、禁用、选中都必须有文字或形状提示，不只靠颜色。
- 所有交互控件必须有可见焦点环（`ring-primary/70`）与可访问名称。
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
- 用 token 表达颜色、字号、圆角、阴影、层级。
- 用布局和字号差建立层级，而不是加更多颜色。
- 浮层出现时锁背景，关闭后把焦点还给触发元素。

**Don't**
- 不新增裸十六进制色、任意字号/阴影/层级/渐变。
- 不用 CSS 阴影伪造卡片层级；不把动作按钮做成药丸。
- 不用弹窗做页面跳转；不隐藏必要的焦点状态。