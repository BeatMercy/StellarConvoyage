<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'
import { usePriceMarks } from '../../composables/usePriceMarks'
import { priceHeadroom, rangeMarkPoints, recentMarkLines } from '../../utils/priceMarks'

const props = defineProps({
  items: { type: Array, default: () => [] },
  height: { type: String, default: '32rem' },
  loading: { type: Boolean, default: false },
  // Flux Prism 光场：加载等待 + 数据就绪后的完整生成揭示
  flux: { type: Boolean, default: true },
})

// 价格标记：可见范围最高 / 最低价 + 最近 30 个交易日最高 / 最低位
const initialStart = computed(() => {
  const count = (props.items || []).length
  return count > 180 ? Math.max(0, 100 - (180 / count) * 100) : 0
})
const { zoom, marks: priceMarks, onDataZoom } = usePriceMarks(() => props.items || [], initialStart)

// 最新一根 K 线（收盘参考线用）
const latest = computed(() => {
  const items = props.items || []
  return items.length ? items[items.length - 1] : null
})

const option = computed(() => {
  const items = props.items || []
  if (!items.length) return {}
  const UP = COLORS.up
  const DOWN = COLORS.down
  const dates = items.map((item) => item.date)
  const candles = items.map((item) => [item.open, item.close, item.low, item.high])
  const changes = items.map((item) => item.changePct)
  const last = latest.value
  const spanMs = Date.parse(dates[dates.length - 1]) - Date.parse(dates[0])
  const longRange = spanMs > 3 * 365 * 24 * 3600 * 1000
  const axisFormatter = longRange ? (value) => String(value).slice(0, 4) : (value) => String(value).slice(5)

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: COLORS.axis } },
      formatter: (params) => {
        if (!params?.length) return ''
        const item = items[params[0].dataIndex]
        if (!item) return ''
        const sign = item.change == null ? '' : item.change >= 0 ? '+' : ''
        const changeColor = item.change == null ? COLORS.text : item.change >= 0 ? UP : DOWN
        const row = (label, value, color = COLORS.text) =>
          `<div style="display:flex;justify-content:space-between;gap:${px(20)}px;margin-top:${px(3)}px">` +
          `<span style="color:${COLORS.muted}">${label}</span>` +
          `<span style="font-family:${MONO};color:${color}">${value}</span></div>`
        return (
          `<div style="font-family:${MONO};color:${COLORS.dim};font-size:${px(12)}px;margin-bottom:${px(6)}px">${item.date}</div>` +
          row('开盘', item.open.toLocaleString('zh-CN')) +
          row('最高', item.high.toLocaleString('zh-CN')) +
          row('最低', item.low.toLocaleString('zh-CN')) +
          row('收盘', item.close.toLocaleString('zh-CN')) +
          row('涨跌', `${sign}${item.change == null ? '—' : item.change.toLocaleString('zh-CN')}`, changeColor) +
          row('涨跌幅', item.changePct == null ? '—' : `${sign}${item.changePct.toFixed(2)}%`, changeColor) +
          row('日内', item.intradayPct == null ? '—' : `${item.intradayPct >= 0 ? '+' : ''}${item.intradayPct.toFixed(2)}%`, item.intradayPct >= 0 ? UP : DOWN) +
          row('日内振幅', item.amplitudePct == null ? '—' : `${item.amplitudePct.toFixed(2)}%`)
        )
      },
    },
    grid: [
      { left: px(64), right: px(20), top: px(28), height: '64%' },
      { left: px(64), right: px(20), top: '76%', height: '15%' },
    ],
    xAxis: [
      {
        type: 'category',
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: COLORS.axis } },
        axisTick: { show: false },
        axisLabel: { show: false },
        splitLine: { show: false },
      },
      {
        type: 'category',
        gridIndex: 1,
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: COLORS.axis } },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(12),
          fontFamily: MONO,
          interval: Math.max(1, Math.ceil(dates.length / 8)),
          formatter: axisFormatter,
        },
        splitLine: { show: false },
      },
    ],
    yAxis: [
      {
        scale: true,
        ...priceHeadroom(),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(12),
          fontFamily: MONO,
          formatter: (value) => `${(value / 1000).toFixed(0)}k`,
        },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        gridIndex: 1,
        scale: true,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(12),
          fontFamily: MONO,
          formatter: (value) => `${value.toFixed(1)}%`,
        },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
    ],
    dataZoom: [
      {
        type: 'inside',
        xAxisIndex: [0, 1],
        zoomOnMouseWheel: true, // 滚轮缩放
        moveOnMouseMove: true, // 鼠标拖拽平移 X 轴
        moveOnMouseWheel: false, // 滚轮不平移，只缩放
        preventDefaultMouseMove: true, // 拖拽时不触发页面滚动与文本选中
      },
    ],
    series: [
      {
        name: '0AMV',
        type: 'candlestick',
        data: candles,
        itemStyle: {
          color: UP,
          color0: DOWN,
          borderColor: UP,
          borderColor0: DOWN,
        },
        markLine: {
          symbol: 'none',
          silent: true,
          lineStyle: { color: COLORS.amber, type: 'dashed', width: 1 },
          label: {
            color: COLORS.amber,
            fontFamily: MONO,
            fontSize: px(12),
            formatter: () => last.close.toLocaleString('zh-CN'),
          },
        },
      },
      {
        name: '涨跌幅',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: changes.map((value) => ({
          value,
          itemStyle: { color: value == null ? COLORS.dim : value >= 0 ? UP : DOWN },
        })),
        barWidth: '62%',
        markLine: {
          symbol: 'none',
          silent: true,
          lineStyle: { color: COLORS.axis, width: 1 },
          label: { show: false },
          data: [{ yAxis: 0 }],
        },
      },
    ],
  }
})

// 缩放补丁：只合并可见区间与价格标记，不重建图表（重建会打断拖拽）
const patch = computed(() => {
  if (!latest.value) return null
  return {
    dataZoom: [{ start: zoom.value.start, end: zoom.value.end }],
    series: [
      {
        name: '0AMV',
        markPoint: {
          silent: true,
          data: rangeMarkPoints(priceMarks.value),
        },
        markLine: {
          data: [{ yAxis: latest.value.close }, ...recentMarkLines(priceMarks.value)],
        },
      },
    ],
  }
})
</script>

<template>
  <BaseChart
    :option="option"
    :patch="patch"
    :height="height"
    :loading="loading"
    :flux="flux"
    flux-label="AMV 日 K 线生成中"
    @datazoom="onDataZoom"
  />
</template>
