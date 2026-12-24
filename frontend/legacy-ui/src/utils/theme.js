export const FONT =
  '"Segoe UI","PingFang SC","Microsoft YaHei","Hiragino Sans GB",sans-serif'
export const MONO = '"Cascadia Mono","JetBrains Mono",Consolas,monospace'

export const COLORS = {
  text: '#fafdfc',
  text2: '#fafdfc',
  muted: '#e4e8e8',
  dim: '#dcdede',
  grid: 'rgba(250, 253, 252, 0.07)',
  axis: 'rgba(250, 253, 252, 0.18)',
  border: 'rgba(186, 148, 148, 0.42)',
  fg: '#fafdfc',
  rose: '#d6b3b3',
  teal: '#b0e2d4',
  blue: '#bcd9ec',
  violet: '#d5c9e3',
  amber: '#eed49e',
  red: '#f5b7ae',
  green: '#c8e3be',
  cyan: '#b6e5e7',
  surface: '#1e1e25',
  surfaceSoft: 'rgba(36, 36, 44, 0.94)',
}

/** 图表系列色板：前景色打头，玫瑰 / 青瓷 / 天蓝等对比色依次展开 */
export const SERIES = [
  '#fafdfc',
  '#c8e3be',
  '#f5b7ae',
  '#bcd9ec',
  '#eed49e',
  '#d5c9e3',
  '#b6e5e7',
  '#e6bfd4',
]

export const tooltipBase = {
  backgroundColor: 'rgba(28, 28, 36, 0.97)',
  borderColor: 'rgba(186, 148, 148, 0.42)',
  borderWidth: 1,
  padding: [10, 12],
  extraCssText:
    'box-shadow:0 22px 48px -22px rgba(6, 6, 9,0.95);border-radius:12px;backdrop-filter:blur(10px);',
  textStyle: { color: COLORS.text, fontSize: 11.5, fontFamily: FONT },
}

export const axisBase = {
  axisLine: { lineStyle: { color: COLORS.axis } },
  axisTick: { show: false },
  axisLabel: { color: COLORS.dim, fontSize: 10, fontFamily: MONO },
  splitLine: { lineStyle: { color: COLORS.grid } },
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
    itemWidth: 14,
    itemHeight: 3,
    itemGap: 14,
    textStyle: { color: COLORS.muted, fontSize: 10.5, fontFamily: FONT },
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
