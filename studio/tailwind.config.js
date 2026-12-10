/** @type {import('tailwindcss').Config} */
const rgb = (token) => `rgb(var(--c-${token}) / <alpha-value>)`;

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        /* ── 昼夜双主题光学玻璃色盘（值由 src/index.css :root / [data-theme="dark"] 驱动） ──
           白天：暖石灰岩画布 + 纯净水晶磨砂玻璃 + 深浓缩棕墨 + 哑光香槟金点睛
           黑夜：阳极氧化黑曜石 + 烟熏光学玻璃 + 暖象牙白字 + 古铜香槟金点睛 */
        canvas: rgb('canvas'),
        'canvas-deep': rgb('canvas-deep'),
        surface: rgb('surface'),
        panel: rgb('panel'),
        'panel-soft': rgb('panel-soft'),
        ink: {
          DEFAULT: rgb('ink'),
          soft: rgb('ink-soft'),
          mute: rgb('ink-mute'),
        },
        line: {
          DEFAULT: rgb('line'),
          soft: rgb('line-soft'),
          strong: rgb('line-strong'),
        },
        /* 行动与选中：白天为深浓缩棕（白字 16:1），黑夜为哑光古铜金（白字 ≥ 4.7:1） */
        primary: {
          DEFAULT: rgb('primary'),
          deep: rgb('primary-deep'),
          soft: rgb('primary-soft'),
          line: rgb('primary-line'),
        },
        /* 主按钮雕塑色：白天深浓缩棕配象牙字，黑夜温润象牙白配黑曜石字 */
        cta: {
          DEFAULT: rgb('cta'),
          deep: rgb('cta-deep'),
          ink: rgb('cta-ink'),
        },
        /* 哑光香槟金点缀色：克制点睛（激活微光、进度条、聚焦、Logo 质感） */
        gold: {
          DEFAULT: rgb('gold'),
          deep: rgb('gold-deep'),
          soft: rgb('gold-soft'),
          line: rgb('gold-line'),
        },
        /* 警示与进行中：暖赤陶红（与金棕同源暖调，不破坏整体克制感） */
        brand: {
          DEFAULT: rgb('brand'),
          deep: rgb('brand-deep'),
          soft: rgb('brand-soft'),
          line: rgb('brand-line'),
        },
        ok: rgb('ok'),
        'ok-deep': rgb('ok-deep'),
        'ok-soft': rgb('ok-soft'),
        'ok-line': rgb('ok-line'),
        warn: rgb('warn'),
        'warn-deep': rgb('warn-deep'),
        'warn-soft': rgb('warn-soft'),
        'warn-line': rgb('warn-line'),
        danger: rgb('danger'),
        'danger-deep': rgb('danger-deep'),
        'danger-soft': rgb('danger-soft'),
        'danger-line': rgb('danger-line'),
        quote: rgb('quote'),
        stage: rgb('stage'),
        scrim: rgb('scrim'),
      },
      /* 放大后的 OPPO Sans 字阶（解决旧版 10-13px 长时间盯屏吃力的问题） */
      fontSize: {
        micro: ['11px', { lineHeight: '1.45' }],
        meta: ['12.5px', { lineHeight: '1.5' }],
        xs: ['13.5px', { lineHeight: '1.5' }],
        body: ['15px', { lineHeight: '1.58' }],
        lead: ['17px', { lineHeight: '1.45' }],
        num: ['16.5px', { lineHeight: '1.3' }],
        title: ['21px', { lineHeight: '1.35' }],
        section: ['25px', { lineHeight: '1.3' }],
        display: ['28px', { lineHeight: '1.25' }],
        h1: ['32px', { lineHeight: '1.2' }],
        stat: ['36px', { lineHeight: '1.08' }],
        hero: ['42px', { lineHeight: '1.15' }],
      },
      /* 全站主字体切换为 OPPO Sans（免费商用，Text/Display 光学调校 + 等宽数字），
         保留 Noto Sans SC / 系统字体作为离线兜底，等宽数据仍走 JetBrains Mono。 */
      fontFamily: {
        sans: [
          '"OPPO Sans"',
          '"OPPO Sans 4.0"',
          '"Noto Sans SC"',
          '-apple-system',
          'BlinkMacSystemFont',
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          'sans-serif',
        ],
        serif: [
          '"OPPO Sans"',
          '"OPPO Sans 4.0"',
          '"Noto Serif SC"',
          '"PingFang SC"',
          '"Microsoft YaHei"',
          'sans-serif',
        ],
        mono: [
          '"JetBrains Mono"',
          '"OPPO Sans"',
          'ui-monospace',
          'SFMono-Regular',
          'Menlo',
          'Consolas',
          'monospace',
        ],
      },
      /* 光学玻璃圆角刻度：从硬直角升级为温润建筑圆角（与 check-visual-tokens.mjs 同步） */
      borderRadius: {
        xs: '6px',
        sm: '8px',
        md: '10px',
        lg: '12px',
        xl: '14px',
        '2xl': '16px',
        '3xl': '20px',
        hero: '32px',
        card: '16px',
        panel: '20px',
        pill: '999px',
      },
      boxShadow: {
        card: 'var(--shadow-card)',
        float: 'var(--shadow-float)',
        pop: 'var(--shadow-pop)',
        ring: '0 0 0 3px rgb(var(--c-gold) / 0.24)',
        selected: '0 0 0 2px rgb(var(--c-gold) / 0.55)',
        well: 'inset 0 1px 0 var(--glass-specular)',
        thumb: '0 2px 6px rgba(20, 14, 8, 0.14)',
        'inset-soft': 'inset 0 1px 2px rgba(20, 14, 8, 0.08)',
        avatar: '0 4px 12px rgba(20, 14, 8, 0.22)',
        badge: '0 2px 6px rgba(20, 14, 8, 0.28)',
        switch: '0 2px 6px rgba(20, 14, 8, 0.14)',
        'ink-soft': '0 2px 6px rgba(20, 14, 8, 0.22)',
        after: '0 2px 4px rgba(0, 0, 0, 0.2)',
        'pick-on': '0 0 0 1.5px rgba(255, 255, 255, .92), 0 2px 8px rgba(14, 10, 6, .34)',
        'pick-off': '0 0 0 1.5px rgba(255, 255, 255, .82), 0 2px 6px rgba(14, 10, 6, .28)',
      },
      spacing: {
        4.5: '1.125rem',
      },
      backgroundImage: {
        'cover-shade':
          'linear-gradient(180deg, rgba(10,8,6,.22) 0%, rgba(10,8,6,0) 32%, rgba(10,8,6,.56) 100%)',
        'login-glow':
          'radial-gradient(circle, rgba(203,176,130,.26), transparent 66%)',
        'page-wash':
          'linear-gradient(180deg, rgb(var(--c-surface)) 0%, rgb(var(--c-canvas)) 100%)',
        'gold-rule':
          'linear-gradient(90deg, rgb(var(--c-gold)) 0%, rgb(var(--c-ink) / 0.55) 55%, transparent 100%)',
      },
      zIndex: {
        media: '1',
        overlay: '2',
        drawer: '60',
        popover: '150',
        toast: '200',
      },
      transitionTimingFunction: {
        smooth: 'cubic-bezier(.22, 1, .36, 1)',
      },
      keyframes: {
        fadeIn: {
          from: { opacity: '0' },
          to: { opacity: '1' },
        },
        popIn: {
          from: { opacity: '0', transform: 'translateY(8px) scale(.985)' },
          to: { opacity: '1', transform: 'translateY(0) scale(1)' },
        },
        slideDown: {
          from: { opacity: '0', transform: 'translateY(-6px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        slideUp: {
          from: { opacity: '0', transform: 'translateY(8px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        shimmer: {
          from: { transform: 'translateX(-100%)' },
          to: { transform: 'translateX(100%)' },
        },
      },
      animation: {
        fadeIn: 'fadeIn .24s cubic-bezier(.22,1,.36,1) both',
        popIn: 'popIn .26s cubic-bezier(.22,1,.36,1) both',
        slideDown: 'slideDown .22s cubic-bezier(.22,1,.36,1) both',
        slideUp: 'slideUp .26s cubic-bezier(.22,1,.36,1) both',
        shimmer: 'shimmer 2.1s linear infinite',
      },
    },
  },
  plugins: [],
};
