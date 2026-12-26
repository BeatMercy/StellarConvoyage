<script setup>
import { computed } from 'vue'

import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'

const props = defineProps({
  dates: { type: Array, default: () => [] },
  // [{name, values, color, width, area}]
  series: { type: Array, default: () => [] },
  // [{date, label, side}]，side: buy | sell
  markers: { type: Array, default: () => [] },
  height: { type: String, default: '20rem' },
  loading: { type: Boolean, default: false },
  suffix: { type: String, default: '%' },
})

const palette = [COLORS.primary, COLORS.amber, COLORS.teal, COLORS.violet]

const option = computed(() => {
  const dates = props.dates || []
  if (!dates.length) return {}
  const series = props.series || []

  const markerPoints = (props.markers || [])
    .map((marker) => {
      const index = dates.indexOf(marker.date)
      if (index < 0) return null
      const base = series[0]?.values?.[index]
      return {
        value: [marker.date, typeof marker.value === 'number' ? marker.value : base],
        marker,
      }
    })
    .filter(Boolean)

  const buys = markerPoints.filter((point) => point.marker.side === 'buy')
  const sells = markerPoints.filter((point) => point.marker.side === 'sell')

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    legend: {
      top: 0,
      right: px(8),
      icon: 'roundRect',
      itemWidth: px(16),
      itemHeight: px(4),
      itemGap: px(14),
      textStyle: { color: COLORS.muted, fontSize: px(13), fontFamily: FONT },
      data: series.map((item) => item.name),
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: COLORS.axis } },
      formatter: (params) => {
        if (!params?.length) return ''
        const index = params[0].dataIndex
        const rows = params
          .map((item) => {
            const value = item.value
            if (typeof value !== 'number') return ''
            return (
              `<div style="display:flex;justify-content:space-between;gap:${px(18)}px;margin-top:${px(3)}px">` +
              `<span style="color:${COLORS.muted}">${item.seriesName}</span>` +
              `<span style="font-family:${MONO};color:${item.color}">${value.toFixed(2)}${props.suffix}</span></div>`
            )
          })
          .join('')
        return (
          `<div style="font-family:${MONO};color:${COLORS.dim};font-size:${px(12)}px;margin-bottom:${px(6)}px">${dates[index]}</div>` +
          rows
        )
      },
    },
    grid: { left: px(62), right: px(18), top: px(28), bottom: px(28) },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: {
        color: COLORS.dim,
        fontSize: px(12),
        fontFamily: MONO,
        interval: Math.max(1, Math.ceil(dates.length / 8)),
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
        formatter: (value) => `${value.toFixed(0)}${props.suffix}`,
      },
      splitLine: { lineStyle: { color: COLORS.grid } },
    },
    series: [
      ...series.map((item, index) => ({
        name: item.name,
        type: 'line',
        data: item.values || [],
        showSymbol: false,
        smooth: false,
        lineStyle: { width: px(item.width || 2), color: item.color || palette[index % palette.length] },
        itemStyle: { color: item.color || palette[index % palette.length] },
        areaStyle: item.area
          ? {
              color: {
                type: 'linear',
                x: 0,
                y: 0,
                x2: 0,
                y2: 1,
                colorStops: [
                  { offset: 0, color: 'rgba(37, 87, 186, 0.18)' },
                  { offset: 1, color: 'rgba(37, 87, 186, 0.02)' },
                ],
              },
            }
          : undefined,
      })),
      {
        name: '买',
        type: 'scatter',
        data: buys,
        symbol: 'triangle',
        symbolSize: px(9),
        itemStyle: { color: COLORS.signalBuy },
        label: {
          show: true,
          position: 'bottom',
          formatter: (params) => params.data?.marker?.label || '买',
          color: COLORS.signalBuy,
          fontSize: px(11),
          fontFamily: FONT,
        },
        tooltip: { show: false },
      },
      {
        name: '卖',
        type: 'scatter',
        data: sells,
        symbol: 'triangle',
        symbolRotate: 180,
        symbolSize: px(9),
        itemStyle: { color: COLORS.signalSell },
        label: {
          show: true,
          position: 'top',
          formatter: (params) => params.data?.marker?.label || '卖',
          color: COLORS.signalSell,
          fontSize: px(11),
          fontFamily: FONT,
        },
        tooltip: { show: false },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
