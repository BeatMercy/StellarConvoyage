<script setup>
import { computed } from 'vue'

import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'

const props = defineProps({
  bars: { type: Array, default: () => [] },
  signals: { type: Array, default: () => [] },
  height: { type: String, default: '480px' },
  loading: { type: Boolean, default: false },
})

const UP = '#f6465d'
const DOWN = '#0ecb81'

const SIGNAL_COLORS = {
  s1: '#f6465d',
  s2: '#f6465d',
  reduce: '#f6465d',
  buy: '#0ecb81',
  probe: '#0ecb81',
  add: '#0ecb81',
}

const SIGNAL_LABELS = {
  s1: 'S1 放量大阴线',
  s2: 'S2 二次派发',
  reduce: '减仓',
  buy: 'J<0 买点',
  probe: '临界买点',
  add: '超B 加仓',
}

function isSell(kind) {
  return kind === 's1' || kind === 's2' || kind === 'reduce'
}

const option = computed(() => {
  const bars = props.bars || []
  if (!bars.length) return {}

  const dates = bars.map((bar) => bar.date)
  const candles = bars.map((bar) => [bar.open, bar.close, bar.low, bar.high])
  const bbi = bars.map((bar) => bar.bbi)
  const base = bars.map((bar) => bar.base)
  const trend = bars.map((bar) => bar.trend)
  const jLine = bars.map((bar) => bar.j)
  const byDate = new Map(bars.map((bar) => [bar.date, bar]))

  const marks = (props.signals || [])
    .map((signal) => {
      const bar = byDate.get(signal.date)
      if (!bar) return null
      const sell = isSell(signal.kind)
      return {
        name: signal.short,
        value: signal.short,
        coord: [signal.date, sell ? bar.high * 1.018 : bar.low * 0.982],
        symbol: 'circle',
        symbolSize: 21,
        itemStyle: {
          color: SIGNAL_COLORS[signal.kind] || COLORS.teal,
          borderColor: 'rgba(29, 29, 36, 0.85)',
          borderWidth: 1.5,
        },
        label: {
          show: true,
          formatter: () => signal.short,
          color: sell ? '#fafdfc' : '#17171d',
          fontSize: 9,
          fontWeight: 700,
          fontFamily: FONT,
        },
      }
    })
    .filter(Boolean)

  const zoomStart = bars.length > 160 ? Math.max(0, 100 - (160 / bars.length) * 100) : 0
  const labelInterval = Math.max(1, Math.ceil(bars.length / 8))

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    legend: {
      top: 0,
      right: 8,
      icon: 'roundRect',
      itemWidth: 12,
      itemHeight: 3,
      itemGap: 12,
      textStyle: { color: COLORS.muted, fontSize: 10 },
      data: ['BBI', '短期底部', '长期趋势', 'J'],
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: 'rgba(186, 148, 148, 0.52)' } },
      formatter: (params) => {
        if (!params?.length) return ''
        const bar = bars[params[0].dataIndex]
        if (!bar) return ''
        const change = bar.open ? ((bar.close / bar.open - 1) * 100).toFixed(2) : '—'
        const row = (label, value, color = '#fafdfc') =>
          `<div style="display:flex;justify-content:space-between;gap:18px;margin-top:2px">` +
          `<span style="color:#e4e8e8">${label}</span>` +
          `<span class="mono" style="color:${color}">${value}</span></div>`
        const flags = Object.entries(bar.flags || {})
          .filter(([, value]) => value)
          .map(([key]) => SIGNAL_LABELS[key] || key)
        return (
          `<div style="font-family:${MONO};color:#dcdede;font-size:10px;margin-bottom:5px">${bar.date}</div>` +
          row('开', bar.open) +
          row('高', bar.high) +
          row('低', bar.low) +
          row('收', bar.close) +
          row('当日', `${Number(change) >= 0 ? '+' : ''}${change}%`, Number(change) >= 0 ? UP : DOWN) +
          row('J', bar.j ?? '—', COLORS.violet) +
          row('BBI / 底部', `${bar.bbi ?? '—'} / ${bar.base ?? '—'}`, COLORS.blue) +
          (flags.length
            ? `<div style="margin-top:5px;color:${COLORS.amber};font-size:10px">${flags.join(' · ')}</div>`
            : '')
        )
      },
    },
    grid: [
      { left: 58, right: 16, top: 26, height: '60%' },
      { left: 58, right: 16, top: '78%', height: '14%' },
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
          interval: labelInterval,
          formatter: (value) => String(value).slice(5),
        },
        splitLine: { show: false },
      },
    ],
    yAxis: [
      {
        scale: true,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: 9, fontFamily: MONO },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        gridIndex: 1,
        scale: true,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: 9, fontFamily: MONO },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
    ],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: zoomStart, end: 100, zoomOnMouseWheel: true }],
    series: [
      {
        name: 'K 线',
        type: 'candlestick',
        data: candles,
        itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN },
        markPoint: {
          silent: false,
          data: marks,
        },
      },
      {
        name: 'BBI',
        type: 'line',
        data: bbi,
        symbol: 'none',
        lineStyle: { width: 1.2, color: COLORS.blue },
        itemStyle: { color: COLORS.blue },
        z: 3,
      },
      {
        name: '短期底部',
        type: 'line',
        data: base,
        symbol: 'none',
        lineStyle: { width: 1.3, color: COLORS.teal },
        itemStyle: { color: COLORS.teal },
        z: 3,
      },
      {
        name: '长期趋势',
        type: 'line',
        data: trend,
        symbol: 'none',
        lineStyle: { width: 1.1, color: COLORS.amber, type: 'dashed' },
        itemStyle: { color: COLORS.amber },
        z: 2,
      },
      {
        name: 'J',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: jLine,
        symbol: 'none',
        lineStyle: { width: 1.1, color: COLORS.violet },
        itemStyle: { color: COLORS.violet },
        markLine: {
          symbol: 'none',
          silent: true,
          lineStyle: { color: 'rgba(186, 148, 148, 0.49)', width: 1, type: 'dashed' },
          label: { show: false },
          data: [{ yAxis: 0 }, { yAxis: 90 }],
        },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
