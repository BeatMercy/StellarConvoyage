<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'

const props = defineProps({
  data: { type: Object, default: null },
  height: { type: String, default: '260px' },
  loading: { type: Boolean, default: false },
  seriesName: { type: String, default: '0AMV' },
  color: { type: String, default: COLORS.amber },
})

function movingAverage(values, window) {
  return values.map((value, index) => {
    if (index < window - 1) return null
    const slice = values.slice(index - window + 1, index + 1)
    if (slice.some((item) => typeof item !== 'number')) return null
    return Number((slice.reduce((sum, item) => sum + item, 0) / window).toFixed(2))
  })
}

const option = computed(() => {
  const payload = props.data
  const series = payload?.series?.[0]
  if (!payload?.dates?.length || !series) return {}
  const values = series.values || []
  const ma5 = movingAverage(values, 5)
  const ma20 = movingAverage(values, 20)
  const labelInterval = Math.max(1, Math.ceil(payload.dates.length / 7))
  const spanMs = Date.parse(payload.dates[payload.dates.length - 1]) - Date.parse(payload.dates[0])
  const longRange = spanMs > 3 * 365 * 24 * 3600 * 1000
  const labelFormatter = longRange
    ? (value) => String(value).slice(0, 4)
    : (value) => `${String(value).slice(2, 4)}/${String(value).slice(5, 7)}`

  return {
    animationDuration: 420,
    textStyle: { fontFamily: FONT },
    grid: { left: 50, right: 16, top: 28, bottom: 26 },
    legend: {
      top: -2,
      right: 0,
      icon: 'roundRect',
      itemWidth: 14,
      itemHeight: 3,
      itemGap: 14,
      textStyle: { color: COLORS.muted, fontSize: 10, fontFamily: FONT },
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: 'rgba(238, 212, 158, 0.4)', width: 1 } },
      formatter: (params) => {
        if (!params?.length) return ''
        const rows = params
          .filter((item) => typeof item.value === 'number')
          .map(
            (item) =>
              `<div style="display:flex;align-items:center;gap:6px;margin-top:3px">` +
              `<span style="width:6px;height:6px;border-radius:50%;background:${item.color}"></span>` +
              `<span style="color:#e4e8e8">${item.seriesName}</span>` +
              `<span style="margin-left:auto;font-family:${MONO};color:#fafdfc">${Math.round(item.value).toLocaleString('zh-CN')}</span>` +
              `</div>`,
          )
          .join('')
        return `<div style="font-family:${MONO};color:#e4e8e8;font-size:10.5px">${params[0].axisValue}</div>${rows}`
      },
    },
    xAxis: {
      type: 'category',
      data: payload.dates,
      boundaryGap: false,
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: {
        color: COLORS.dim,
        fontSize: 9,
        fontFamily: MONO,
        interval: labelInterval,
        hideOverlap: true,
        formatter: labelFormatter,
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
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
    series: [
      {
        name: props.seriesName,
        type: 'line',
        data: values,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 2, color: props.color },
        itemStyle: { color: props.color },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: `${props.color}2e` },
              { offset: 1, color: `${props.color}03` },
            ],
          },
        },
      },
      {
        name: 'MA5',
        type: 'line',
        data: ma5,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 1.2, color: COLORS.blue, type: 'dashed' },
        itemStyle: { color: COLORS.blue },
        connectNulls: false,
      },
      {
        name: 'MA20',
        type: 'line',
        data: ma20,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 1.2, color: COLORS.violet, type: 'dashed' },
        itemStyle: { color: COLORS.violet },
        connectNulls: false,
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
