/** @type {import('tailwindcss').Config} */
const rgb = (token) => `rgb(var(--c-${token}) / <alpha-value>)`;

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        /* ── 昼夜双主题纸感色盘（值由 src/index.css :root / [data-theme="dark"] 驱动） ──
           白天：Oura 暖纸奶油 + 白卡 + 暖石灰字 + 行动蓝主按钮 + 芥末金点缀
           黑夜：墨带世界的近黑纸面 + 奶油字 + 金/橄榄点缀，蓝色仍是唯一 CTA */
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
        /* 行动与选中：暖石灰（Oura stone）承担字标、次级药丸、描边与焦点 */
        primary: {
          DEFAULT: rgb('primary'),
          deep: rgb('primary-deep'),
          soft: rgb('primary-soft'),
          line: rgb('primary-line'),
        },
        /* 主按钮 = 唯一行动蓝（Oura action blue）：一屏最多一次 */
        cta: {
          DEFAULT: rgb('cta'),
          deep: rgb('cta-deep'),
          ink: rgb('cta-ink'),
        },
        /* 芥末金/赭土点缀：数据、插画与克制点睛（不上按钮） */
        gold: {
          DEFAULT: rgb('gold'),
          deep: rgb('gold-deep'),
          soft: rgb('gold-soft'),
          line: rgb('gold-line'),
        },
        /* 黏土/错误赤陶：警示与进行中（与金棕同源暖调） */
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
      /* 正文仍用 OPPO Sans（中性无衬线，承担「事实」）；
         标题改用 Noto Serif SC（自托管，含拉丁子集）——
         Oura 的 Editorial New 专有，按设计说明用高对比衬线替代。 */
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
          '"Noto Serif SC"',
          '"Source Han Serif SC"',
          '"Songti SC"',
          '"STSong"',
          'serif',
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
      /* Oura 圆角刻度（与 check-visual-tokens.mjs 同步）：
         小徽章 4 / 小件 8 / 表单 12 / 卡片与面板 24 / 大幅媒体 40 / 药丸 999 */
      borderRadius: {
        xs: '4px',
        sm: '8px',
        md: '12px',
        lg: '12px',
        xl: '24px',
        '2xl': '16px',
        '3xl': '20px',
        hero: '40px',
        card: '24px',
        panel: '24px',
        pill: '999px',
      },
      boxShadow: {
        card: 'var(--shadow-card)',
        float: 'var(--shadow-float)',
        pop: 'var(--shadow-pop)',
        ring: '0 0 0 3px rgb(var(--c-primary) / 0.24)',
        selected: '0 0 0 2px rgb(var(--c-primary) / 0.55)',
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
        /* 奶油纸面是平面：页底不再叠渐变 */
        'page-wash': 'none',
        /* 页头分栏线：石材发丝线，不再是香槟金渐变 */
        'gold-rule':
          'linear-gradient(90deg, rgb(var(--c-primary)) 0%, rgb(var(--c-line-strong)) 60%, transparent 100%)',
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
