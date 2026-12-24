<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, seriesColor, tooltipBase } from '../../utils/theme'

const props = defineProps({
  data: { type: Object, default: null },
  height: { type: String, default: '19rem' },
  loading: { type: Boolean, default: false },
})

const option = computed(() => {
  const payload = props.data
  if (!payload || !payload.dates?.length) return {}
  const values = payload.series.flatMap((item) => item.values.filter((v) => typeof v === 'number'))
  const maxValue = Math.ceil(Math.max(...values, 4.5) + 0.4)
  const minValue = Math.max(0, Math.floor(Math.min(...values) - 0.3))
  const labelInterval = Math.max(1, Math.ceil(payload.dates.length / 8))

  const series = payload.series.map((item, index) => {
    const color = seriesColor(item.color)
    return {
      name: item.shortName,
      type: 'line',
      data: item.values,
      showSymbol: false,
      symbol: 'none',
      smooth: false,
      lineStyle: { width: item.id === 'DGS10' ? px(2.2) : px(1.6), color },
      itemStyle: { color },
      emphasis: { focus: 'series' },
      connectNulls: false,
      ...(index === 0
        ? {
            markLine: {
              silent: true,
              symbol: 'none',
              lineStyle: { color: COLORS.axis, type: 'dashed', width: 1 },
              data: [
                { yAxis: 1.5, label: { formatter: '水位一', color: COLORS.dim, fontSize: px(12), position: 'insideEndTop' } },
                { yAxis: 3, label: { formatter: '水位二', color: COLORS.dim, fontSize: px(12), position: 'insideEndTop' } },
                { yAxis: 4.5, label: { formatter: '水位三', color: COLORS.dim, fontSize: px(12), position: 'insideEndTop' } },
              ],
            },
          }
        : {}),
    }
  })

  return {
    animationDuration: 420,
    textStyle: { fontFamily: FONT },
    grid: { left: px(52), right: px(16), top: px(30), bottom: px(36) },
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
        const date = params[0].axisValue
        const rows = params
          .filter((item) => typeof item.value === 'number')
          .map(
            (item) =>
              `<div style="display:flex;align-items:center;gap:${px(8)}px;margin-top:${px(4)}px">` +
              `<span style="width:${px(8)}px;height:${px(8)}px;border-radius:50%;background:${item.color}"></span>` +
              `<span style="color:${COLORS.muted}">${item.seriesName}</span>` +
              `<span style="margin-left:auto;font-family:${MONO};color:${COLORS.text}">${item.value.toFixed(2)}%</span>` +
              `</div>`,
          )
          .join('')
        return `<div style="font-family:${MONO};color:${COLORS.muted};font-size:${px(12)}px">${date}</div>${rows}`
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
        formatter: (value) => {
          const text = String(value)
          return text.length >= 7 ? `${text.slice(2, 4)}-${text.slice(5, 7)}` : text
        },
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: minValue,
      max: maxValue,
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
    dataZoom: [
      { type: 'inside', start: 0, end: 100, minValueSpan: 8 },
      {
        type: 'slider',
        height: px(16),
        bottom: px(2),
        borderColor: 'transparent',
        backgroundColor: COLORS.track,
        fillerColor: `${COLORS.primary}24`,
        handleStyle: { color: COLORS.primary, borderColor: COLORS.surface },
        moveHandleStyle: { color: COLORS.axis },
        textStyle: { color: COLORS.dim, fontSize: px(11), fontFamily: MONO },
        dataBackground: {
          lineStyle: { color: COLORS.axis },
          areaStyle: { color: COLORS.track },
        },
        selectedDataBackground: {
          lineStyle: { color: COLORS.primary },
          areaStyle: { color: `${COLORS.primary}1f` },
        },
      },
    ],
    series,
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
