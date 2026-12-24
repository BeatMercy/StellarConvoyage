// 日 K 线价格标记的 ECharts 配置
import { COLORS, MONO, px } from './theme'

function formatPrice(value) {
  return Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function pill(color, text) {
  return {
    show: true,
    formatter: () => text,
    color: '#ffffff',
    backgroundColor: color,
    borderRadius: px(6),
    padding: [px(2), px(6)],
    fontSize: px(11),
    fontWeight: 600,
    fontFamily: MONO,
  }
}

/** 纵轴上下留白，给最高 / 最低价标签腾出位置 */
export function priceHeadroom(ratio = 0.12) {
  return {
    min: (value) => value.min - (value.max - value.min) * ratio,
    max: (value) => value.max + (value.max - value.min) * ratio,
  }
}

/**
 * 可见范围内的最高 / 最低价：在对应 K 线上方 / 下方放价格标签
 * avoid(mark) 为 true 时标签横向让开，避免与同一根 K 线上的信号泡泡重叠
 */
export function rangeMarkPoints(marks, { avoid } = {}) {
  if (!marks) return []
  const dot = {
    symbol: 'circle',
    symbolSize: px(6),
    itemStyle: { color: COLORS.text, borderColor: COLORS.surface, borderWidth: px(1.5) },
  }
  const point = (mark, color, text, position) => {
    const shift = avoid?.(mark) ? (mark.index >= marks.count - 3 ? -1 : 1) * px(30) : 0
    return {
      ...dot,
      name: text,
      coord: [mark.date, mark.value],
      value: mark.value,
      label: { ...pill(color, text), position, distance: px(8), offset: [shift, 0] },
    }
  }
  return [
    point(marks.visible.high, COLORS.signalBuy, `最高 ${formatPrice(marks.visible.high.value)}`, 'top'),
    point(marks.visible.low, COLORS.signalSell, `最低 ${formatPrice(marks.visible.low.value)}`, 'bottom'),
  ]
}

/** 最近 N 个交易日的高 / 低位：在这段 K 线上画水平线，价格标签在线的右端 */
export function recentMarkLines(marks, days = 30) {
  if (!marks) return []
  const segment = (mark, color, text, position) => [
    { coord: [marks.recent.from, mark.value], symbol: 'none' },
    {
      coord: [marks.recent.to, mark.value],
      symbol: 'none',
      lineStyle: { color, type: 'dashed', width: px(1.2) },
      label: { ...pill(color, text), position },
    },
  ]
  return [
    segment(marks.recent.high, COLORS.signalBuy, `${days}日最高 ${formatPrice(marks.recent.high.value)}`, 'insideEndTop'),
    segment(marks.recent.low, COLORS.signalSell, `${days}日最低 ${formatPrice(marks.recent.low.value)}`, 'insideEndBottom'),
  ]
}
