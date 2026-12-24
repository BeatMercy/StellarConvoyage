<script setup>
import { computed } from 'vue'

import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'

const props = defineProps({
  rows: { type: Array, default: () => [] },
  height: { type: String, default: '17rem' },
  loading: { type: Boolean, default: false },
})

function fmtShare(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return `${(Number(value) / 1e6).toFixed(2)} 百万股`
}

function fmtPct(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return `${Number(value).toFixed(2)}%`
}

const option = computed(() => {
  const rows = props.rows || []
  if (!rows.length) return {}
  const dates = rows.map((row) => row.date)
  const volumes = rows.map((row) => (Number.isFinite(row.totalVolume) ? row.totalVolume / 1e6 : null))
  const offShares = rows.map((row) => row.offShare ?? null)
  const shortRatios = rows.map((row) => row.shortRatio ?? null)
  const labelInterval = Math.max(1, Math.ceil(rows.length / 7))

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
      data: ['场外成交量', '场外占比', '短售占比'],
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
        return (
          `<div style="font-family:${MONO};color:${COLORS.dim};font-size:${px(12)}px;margin-bottom:${px(6)}px">${row.date}</div>` +
          item('场外成交量', fmtShare(row.totalVolume)) +
          item('场外占比', fmtPct(row.offShare), COLORS.amber) +
          item('场外短售量', fmtShare(row.shortVolume)) +
          item('短售占比', fmtPct(row.shortRatio), COLORS.violet) +
          (row.dailyVolume != null ? item('当日总成交量', fmtShare(row.dailyVolume)) : '')
        )
      },
    },
    grid: { left: px(62), right: px(48), top: px(38), bottom: px(28) },
    xAxis: [
      {
        type: 'category',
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
        type: 'value',
        name: '百万股',
        nameTextStyle: { color: COLORS.dim, fontSize: px(11), fontFamily: FONT },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: px(11), fontFamily: MONO },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        type: 'value',
        name: '%',
        nameTextStyle: { color: COLORS.dim, fontSize: px(11), fontFamily: FONT },
        min: 0,
        max: 100,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: px(11), fontFamily: MONO, formatter: '{value}%' },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '场外成交量',
        type: 'bar',
        data: volumes,
        yAxisIndex: 0,
        barMaxWidth: px(18),
        itemStyle: { color: COLORS.blue, opacity: 0.72, borderRadius: [px(3), px(3), 0, 0] },
      },
      {
        name: '场外占比',
        type: 'line',
        data: offShares,
        yAxisIndex: 1,
        symbol: 'circle',
        symbolSize: px(4),
        connectNulls: false,
        lineStyle: { width: px(2), color: COLORS.amber },
        itemStyle: { color: COLORS.amber },
        z: 3,
      },
      {
        name: '短售占比',
        type: 'line',
        data: shortRatios,
        yAxisIndex: 1,
        symbol: 'none',
        connectNulls: false,
        lineStyle: { width: px(1.8), color: COLORS.violet, type: 'dashed' },
        itemStyle: { color: COLORS.violet },
        z: 2,
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
