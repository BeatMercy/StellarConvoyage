// 图表主题：颜色随日 / 夜模式切换，字号与留白随根字号（rem）缩放
import { computed, ref } from 'vue'
import { theme } from '../composables/useTheme'

export const FONT =
  '"Segoe UI Variable Text","Segoe UI","PingFang SC","HarmonyOS Sans SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif'
export const MONO = '"Cascadia Mono","JetBrains Mono",Consolas,monospace'

const LIGHT = {
  text: '#1a1c1e',
  text2: '#1a1c1e',
  muted: '#404754',
  dim: '#6f7786',
  grid: 'rgba(26, 28, 30, 0.08)',
  axis: 'rgba(26, 28, 30, 0.3)',
  track: 'rgba(26, 28, 30, 0.1)',
  border: '#bfc7d4',
  fg: '#2557ba',
  primary: '#2557ba',
  teal: '#00796b',
  blue: '#0277bd',
  violet: '#6a3fb5',
  amber: '#835200',
  red: '#b10e16',
  green: '#007238',
  cyan: '#00838f',
  surface: '#ffffff',
  surfaceSoft: 'rgba(255, 255, 255, 0.98)',
  tooltipBg: 'rgba(255, 255, 255, 0.98)',
  tooltipBorder: '#bfc7d4',
  tooltipShadow: 'rgba(8, 9, 10, 0.2)',
  up: '#e03131',
  down: '#0ca678',
  signalSell: '#0b8a4b',
  signalBuy: '#e03131',
  series: ['#2557ba', '#00897b', '#d93025', '#00a0c6', '#7b3fb8', '#b26a00', '#c2185b', '#2e7d32'],
  zone: ['#0097a7', '#2e7d32', '#b26a00', '#c62828'],
  heat: ['#d93025', '#e8a33d', '#2e9e6b'],
  gauge: ['#2e9e6b', '#7cb342', '#e8a33d', '#ef6c35', '#d93025'],
}

const DARK = {
  text: '#e1e2e6',
  text2: '#e1e2e6',
  muted: '#bfc7d4',
  dim: '#8991a0',
  grid: 'rgba(225, 226, 230, 0.08)',
  axis: 'rgba(225, 226, 230, 0.26)',
  track: 'rgba(225, 226, 230, 0.12)',
  border: '#404754',
  fg: '#a8c7ff',
  primary: '#a8c7ff',
  teal: '#80cbc4',
  blue: '#8ec9ff',
  violet: '#cdb8ff',
  amber: '#fcb762',
  red: '#ffafa5',
  green: '#82df9d',
  cyan: '#80deea',
  surface: '#1a1c1e',
  surfaceSoft: 'rgba(30, 32, 34, 0.98)',
  tooltipBg: 'rgba(40, 42, 45, 0.98)',
  tooltipBorder: '#404754',
  tooltipShadow: 'rgba(0, 0, 0, 0.6)',
  up: '#ff7a85',
  down: '#3ed598',
  signalSell: '#0b8a4b',
  signalBuy: '#e03131',
  series: ['#a8c7ff', '#7fd8cc', '#ff8a80', '#7fd4f0', '#cdb8ff', '#f0bc75', '#ff9ec4', '#9be3a6'],
  zone: ['#80deea', '#a5d6a7', '#f0bc75', '#ef9a9a'],
  heat: ['#ff8a80', '#f0bc75', '#7fd8cc'],
  gauge: ['#7fd8cc', '#a5d6a7', '#f0bc75', '#f59a6c', '#ff8a80'],
}

export const chartTheme = computed(() => (theme.value === 'dark' ? DARK : LIGHT))

/** 读取时取当前主题的值；在 computed 里访问会自动订阅主题变化 */
export const COLORS = new Proxy(
  {},
  {
    get: (_, key) => chartTheme.value[key],
    has: (_, key) => key in chartTheme.value,
  },
)

/* ---------- 缩放：与根字号同步 ---------- */
const uiScale = ref(1)

function updateScale() {
  if (typeof document === 'undefined') return
  const size = parseFloat(getComputedStyle(document.documentElement).fontSize)
  if (Number.isFinite(size) && size > 0) uiScale.value = size / 16
}

if (typeof window !== 'undefined') {
  updateScale()
  let frame = 0
  window.addEventListener('resize', () => {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(updateScale)
  })
}

/** 设计稿（1080p）上的 px 值 → 当前缩放下的 px 值 */
export function px(value) {
  return Math.round(value * uiScale.value * 2) / 2
}

/* ---------- 后端色值 → 主题色 ---------- */
const SERIES_TOKEN = {
  '#fafdfc': 0,
  '#b0e2d4': 1,
  '#f5b7ae': 2,
  '#bcd9ec': 3,
  '#d5c9e3': 4,
  '#eed49e': 5,
  '#e6bfd4': 6,
  '#dcdede': 7,
}

/** 画布用：后端序列色 → 当前主题的具体色值 */
export function seriesColor(hex) {
  const index = SERIES_TOKEN[String(hex || '').toLowerCase()]
  return COLORS.series[index ?? 7]
}

/** DOM 用：后端序列色 → 主题 CSS 变量 */
export function seriesVar(hex) {
  const index = SERIES_TOKEN[String(hex || '').toLowerCase()]
  return `var(--series-${(index ?? 7) + 1})`
}

/** 画布用：主题令牌名（series-1 / zone-4 / primary …）→ 当前主题的具体色值 */
export function tokenColor(name) {
  const match = /^(series|zone)-(\d)$/.exec(String(name || ''))
  if (match) return COLORS[match[1]][Number(match[2]) - 1]
  return COLORS[name] || COLORS.series[0]
}

/** 画布用：水位级别（1-4）→ 当前主题的具体色值 */
export function zoneColor(level) {
  return COLORS.zone[Math.min(4, Math.max(1, Number(level) || 1)) - 1]
}

/* ---------- ECharts 基础配置 ---------- */
// 用 getter 延迟取值：展开（{ ...tooltipBase }）时才读取当前主题，切换日 / 夜后 tooltip 跟着变
export const tooltipBase = {
  get backgroundColor() {
    return COLORS.tooltipBg
  },
  get borderColor() {
    return COLORS.tooltipBorder
  },
  borderWidth: 1,
  get padding() {
    return [px(10), px(12)]
  },
  get extraCssText() {
    return `box-shadow:0 8px 24px ${COLORS.tooltipShadow};border-radius:${px(10)}px;`
  },
  get textStyle() {
    return { color: COLORS.text, fontSize: px(13), fontFamily: FONT }
  },
}

export const axisBase = {
  get axisLine() {
    return { lineStyle: { color: COLORS.axis } }
  },
  axisTick: { show: false },
  get axisLabel() {
    return { color: COLORS.dim, fontSize: px(12), fontFamily: MONO }
  },
  get splitLine() {
    return { lineStyle: { color: COLORS.grid } }
  },
}

export function categoryAxis(extra = {}) {
  return {
    ...axisBase,
    type: 'category',
    boundaryGap: false,
    axisLine: { lineStyle: { color: COLORS.axis } },
    ...extra,
  }
}

export function valueAxis(extra = {}) {
  return {
    ...axisBase,
    type: 'value',
    ...extra,
  }
}

export function legendBase(extra = {}) {
  return {
    top: 0,
    right: 0,
    icon: 'roundRect',
    itemWidth: px(16),
    itemHeight: px(4),
    itemGap: px(16),
    textStyle: { color: COLORS.muted, fontSize: px(13), fontFamily: FONT },
    ...extra,
  }
}

export function dataZoomBase(extra = {}) {
  return {
    type: 'inside',
    start: 0,
    end: 100,
    ...extra,
  }
}
