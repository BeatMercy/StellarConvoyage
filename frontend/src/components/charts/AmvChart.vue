<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tokenColor, tooltipBase } from '../../utils/theme'

const props = defineProps({
  data: { type: Object, default: null },
  height: { type: String, default: '16rem' },
  loading: { type: Boolean, default: false },
  seriesName: { type: String, default: '0AMV' },
  // 主题令牌名：series-1 … series-8
  color: { type: String, default: 'series-6' },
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
  const line = tokenColor(props.color)

  return {
    animationDuration: 420,
    textStyle: { fontFamily: FONT },
    grid: { left: px(58), right: px(18), top: px(32), bottom: px(28) },
    legend: {
      top: 0,
      right: 0,
      icon: 'roundRect',
      itemWidth: px(16),
      itemHeight: px(4),
      itemGap: px(16),
      textStyle: { color: COLORS.muted, fontSize: px(13), fontFamily: FONT },
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: COLORS.axis, width: 1 } },
      formatter: (params) => {
        if (!params?.length) return ''
        const rows = params
          .filter((item) => typeof item.value === 'number')
          .map(
            (item) =>
              `<div style="display:flex;align-items:center;gap:${px(8)}px;margin-top:${px(4)}px">` +
              `<span style="width:${px(8)}px;height:${px(8)}px;border-radius:50%;background:${item.color}"></span>` +
              `<span style="color:${COLORS.muted}">${item.seriesName}</span>` +
              `<span style="margin-left:auto;font-family:${MONO};color:${COLORS.text}">${Math.round(item.value).toLocaleString('zh-CN')}</span>` +
              `</div>`,
          )
          .join('')
        return `<div style="font-family:${MONO};color:${COLORS.muted};font-size:${px(12)}px">${params[0].axisValue}</div>${rows}`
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
        fontSize: px(12),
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
        fontSize: px(12),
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
        lineStyle: { width: px(2), color: line },
        itemStyle: { color: line },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: `${line}30` },
              { offset: 1, color: `${line}00` },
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
        lineStyle: { width: px(1.4), color: COLORS.blue, type: 'dashed' },
        itemStyle: { color: COLORS.blue },
        connectNulls: false,
      },
      {
        name: 'MA20',
        type: 'line',
        data: ma20,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: px(1.4), color: COLORS.violet, type: 'dashed' },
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
