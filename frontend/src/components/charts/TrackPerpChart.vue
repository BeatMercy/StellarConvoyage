<script setup>
import { computed } from 'vue'

import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'

const props = defineProps({
  rows: { type: Array, default: () => [] },
  height: { type: String, default: '20rem' },
  loading: { type: Boolean, default: false },
})

function fmtNotional(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  const numeric = Number(value)
  if (Math.abs(numeric) >= 1e9) return `${(numeric / 1e9).toFixed(2)}B`
  if (Math.abs(numeric) >= 1e6) return `${(numeric / 1e6).toFixed(1)}M`
  return `${(numeric / 1e3).toFixed(0)}K`
}

const option = computed(() => {
  const rows = props.rows || []
  if (!rows.length) return {}
  const dates = rows.map((row) => row.date)
  const candles = rows.map((row) => [row.open, row.close, row.low, row.high])
  const stockClose = rows.map((row) => row.stockClose ?? null)
  const volumes = rows.map((row) => (Number.isFinite(row.volume) ? row.volume / 1e6 : null))
  const labelInterval = Math.max(1, Math.ceil(rows.length / 8))

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    legend: {
      top: 0,
      right: px(8),
      icon: 'roundRect',
      itemWidth: px(14),
      itemHeight: px(4),
      itemGap: px(14),
      textStyle: { color: COLORS.muted, fontSize: px(13) },
      data: ['暗盘 24/7 日K', '美股收盘价', '暗盘成交量(百万股)'],
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: COLORS.axis } },
      formatter: (params) => {
        if (!params?.length) return ''
        const row = rows[params[0].dataIndex]
        if (!row) return ''
        const item = (label, value, color = COLORS.text) =>
          `<div style="display:flex;justify-content:space-between;gap:${px(22)}px;margin-top:${px(3)}px">` +
          `<span style="color:${COLORS.muted}">${label}</span>` +
          `<span style="font-family:${MONO};color:${color}">${value}</span></div>`
        const weekend = row.weekend ? ' · 周末盘' : ''
        return (
          `<div style="font-family:${MONO};color:${COLORS.dim};font-size:${px(12)}px;margin-bottom:${px(6)}px">${row.date}${weekend}</div>` +
          item('暗盘开', row.open) +
          item('暗盘高', row.high) +
          item('暗盘低', row.low) +
          item('暗盘收', row.close) +
          item('成交量', fmtNotional(row.volume)) +
          item('成交额', `$${fmtNotional(row.notional)}`) +
          (row.stockClose != null ? item('美股收盘', row.stockClose, COLORS.teal) : '') +
          (row.premium != null
            ? item('偏离', `${row.premium > 0 ? '+' : ''}${row.premium.toFixed(2)}%`, COLORS.amber)
            : '')
        )
      },
    },
    grid: [
      { left: px(64), right: px(18), top: px(30), height: '54%' },
      { left: px(64), right: px(18), top: '72%', height: '18%' },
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
        axisLabel: { color: COLORS.dim, fontSize: px(12), fontFamily: MONO },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        gridIndex: 1,
        scale: true,
        splitNumber: 2,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(11),
          fontFamily: MONO,
          showMinLabel: false,
        },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
    ],
    series: [
      {
        name: '暗盘 24/7 日K',
        type: 'candlestick',
        data: candles,
        itemStyle: { color: COLORS.up, color0: COLORS.down, borderColor: COLORS.up, borderColor0: COLORS.down },
        z: 2,
      },
      {
        name: '美股收盘价',
        type: 'line',
        data: stockClose,
        symbol: 'none',
        connectNulls: false,
        lineStyle: { width: px(1.8), color: COLORS.teal, type: 'dashed' },
        itemStyle: { color: COLORS.teal },
        z: 3,
      },
      {
        name: '暗盘成交量(百万股)',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: volumes,
        barMaxWidth: px(12),
        itemStyle: { color: COLORS.violet, opacity: 0.6 },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
