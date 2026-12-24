// 日 K 线价格标记：可见范围内的最高 / 最低价，以及最近 N 个交易日的最高 / 最低价
import { computed, ref, watch } from 'vue'

export const RECENT_DAYS = 30

/**
 * @param {() => Array<{date: string, high: number, low: number}>} getBars 当前 K 线数据
 * @param {import('vue').Ref<number>} initialStart 初始缩放起点（百分比）
 */
export function usePriceMarks(getBars, initialStart) {
  const zoom = ref({ start: 0, end: 100 })

  function resetZoom() {
    zoom.value = { start: Number(initialStart.value) || 0, end: 100 }
  }

  // 数据换了一批（换标的 / 换数据源）时回到初始可见范围
  watch(getBars, resetZoom)
  watch(initialStart, resetZoom, { immediate: true })

  // ECharts dataZoom 事件：记录当前可见范围（百分比）
  function onDataZoom(event) {
    const payload = event?.batch?.[0] || event || {}
    const start = Number(payload.start)
    const end = Number(payload.end)
    if (!Number.isFinite(start) || !Number.isFinite(end)) return
    if (Math.abs(start - zoom.value.start) < 0.01 && Math.abs(end - zoom.value.end) < 0.01) return
    zoom.value = { start, end }
  }

  const marks = computed(() => {
    const bars = getBars() || []
    const count = bars.length
    if (count < 2) return null
    const clamp = (value) => Math.min(count - 1, Math.max(0, value))
    const first = clamp(Math.round((zoom.value.start / 100) * (count - 1)))
    const last = Math.max(first, clamp(Math.round((zoom.value.end / 100) * (count - 1))))
    const pick = (from, to) => {
      let high = from
      let low = from
      for (let index = from; index <= to; index += 1) {
        if (bars[index].high > bars[high].high) high = index
        if (bars[index].low < bars[low].low) low = index
      }
      return {
        high: { index: high, date: bars[high].date, value: bars[high].high },
        low: { index: low, date: bars[low].date, value: bars[low].low },
      }
    }
    const recentFrom = Math.max(0, count - RECENT_DAYS)
    return {
      count,
      visible: pick(first, last),
      recent: {
        ...pick(recentFrom, count - 1),
        from: bars[recentFrom].date,
        to: bars[count - 1].date,
      },
    }
  })

  return { zoom, marks, onDataZoom }
}
