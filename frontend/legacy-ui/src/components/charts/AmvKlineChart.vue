<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'

const props = defineProps({
  items: { type: Array, default: () => [] },
  height: { type: String, default: '520px' },
  loading: { type: Boolean, default: false },
})

const UP = '#f6465d'
const DOWN = '#0ecb81'

const option = computed(() => {
  const items = props.items || []
  if (!items.length) return {}
  const dates = items.map((item) => item.date)
  const candles = items.map((item) => [item.open, item.close, item.low, item.high])
  const changes = items.map((item) => item.changePct)
  const latest = items[items.length - 1]
  const zoomStart = items.length > 180 ? Math.max(0, 100 - (180 / items.length) * 100) : 0
  const spanMs = Date.parse(dates[dates.length - 1]) - Date.parse(dates[0])
  const longRange = spanMs > 3 * 365 * 24 * 3600 * 1000
  const axisFormatter = longRange ? (value) => String(value).slice(0, 4) : (value) => String(value).slice(5)

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: 'rgba(186, 148, 148, 0.52)' } },
      formatter: (params) => {
        if (!params?.length) return ''
        const item = items[params[0].dataIndex]
        if (!item) return ''
        const sign = item.change == null ? '' : item.change >= 0 ? '+' : ''
        const changeColor = item.change == null ? '#e4e8e8' : item.change >= 0 ? UP : DOWN
        const row = (label, value, cls = '') =>
          `<div style="display:flex;justify-content:space-between;gap:18px;margin-top:2px">` +
          `<span style="color:#e4e8e8">${label}</span>` +
          `<span class="mono" style="color:${cls || '#fafdfc'}">${value}</span></div>`
        return (
          `<div style="font-family:${MONO};color:#dcdede;font-size:10px;margin-bottom:5px">${item.date}</div>` +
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
      { left: 58, right: 18, top: 26, height: '64%' },
      { left: 58, right: 18, top: '76%', height: '15%' },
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
          fontSize: 9,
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
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: 9,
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
          fontSize: 9,
          fontFamily: MONO,
          formatter: (value) => `${value.toFixed(1)}%`,
        },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], start: zoomStart, end: 100, zoomOnMouseWheel: true },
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
          lineStyle: { color: 'rgba(238, 212, 158, 0.5)', type: 'dashed', width: 1 },
          label: {
            color: COLORS.amber,
            fontFamily: MONO,
            fontSize: 9,
            formatter: () => latest.close.toLocaleString('zh-CN'),
          },
          data: [{ yAxis: latest.close }],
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
          lineStyle: { color: 'rgba(186, 148, 148, 0.44)', width: 1 },
          label: { show: false },
          data: [{ yAxis: 0 }],
        },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
