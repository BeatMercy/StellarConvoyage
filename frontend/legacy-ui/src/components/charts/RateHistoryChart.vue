<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'

const props = defineProps({
  data: { type: Object, default: null },
  height: { type: String, default: '300px' },
  loading: { type: Boolean, default: false },
})

const option = computed(() => {
  const payload = props.data
  if (!payload || !payload.dates?.length) return {}
  const values = payload.series.flatMap((item) => item.values.filter((v) => typeof v === 'number'))
  const maxValue = Math.ceil(Math.max(...values, 4.5) + 0.4)
  const minValue = Math.max(0, Math.floor(Math.min(...values) - 0.3))
  const labelInterval = Math.max(1, Math.ceil(payload.dates.length / 8))

  const series = payload.series.map((item, index) => ({
    name: item.shortName,
    type: 'line',
    data: item.values,
    showSymbol: false,
    symbol: 'none',
    smooth: false,
    lineStyle: { width: item.id === 'DGS10' ? 1.9 : 1.35, color: item.color },
    itemStyle: { color: item.color },
    emphasis: { focus: 'series' },
    connectNulls: false,
    ...(index === 0
      ? {
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: 'rgba(186, 148, 148, 0.35)', type: 'dashed', width: 1 },
            data: [
              { yAxis: 1.5, label: { formatter: '水位一', color: COLORS.dim, fontSize: 9, position: 'insideEndTop' } },
              { yAxis: 3, label: { formatter: '水位二', color: COLORS.dim, fontSize: 9, position: 'insideEndTop' } },
              { yAxis: 4.5, label: { formatter: '水位三', color: COLORS.dim, fontSize: 9, position: 'insideEndTop' } },
            ],
          },
        }
      : {}),
  }))

  return {
    animationDuration: 420,
    textStyle: { fontFamily: FONT },
    grid: { left: 46, right: 14, top: 26, bottom: 30 },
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
      axisPointer: { type: 'line', lineStyle: { color: 'rgba(176, 226, 212, 0.35)', width: 1 } },
      formatter: (params) => {
        if (!params?.length) return ''
        const date = params[0].axisValue
        const rows = params
          .filter((item) => typeof item.value === 'number')
          .map(
            (item) =>
              `<div style="display:flex;align-items:center;gap:6px;margin-top:3px">` +
              `<span style="width:6px;height:6px;border-radius:50%;background:${item.color}"></span>` +
              `<span style="color:#e4e8e8">${item.seriesName}</span>` +
              `<span style="margin-left:auto;font-family:${MONO};color:#fafdfc">${item.value.toFixed(2)}%</span>` +
              `</div>`,
          )
          .join('')
        return `<div style="font-family:${MONO};color:#e4e8e8;font-size:10.5px">${date}</div>${rows}`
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
        fontSize: 9.5,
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
        fontSize: 9.5,
        fontFamily: MONO,
        formatter: (value) => `${value.toFixed(1)}%`,
      },
      splitLine: { lineStyle: { color: COLORS.grid } },
    },
    dataZoom: [
      { type: 'inside', start: 0, end: 100, minValueSpan: 8 },
      {
        type: 'slider',
        height: 13,
        bottom: 2,
        borderColor: 'transparent',
        backgroundColor: 'rgba(250, 253, 252, 0.02)',
        fillerColor: 'rgba(176, 226, 212, 0.10)',
        handleStyle: { color: '#b0e2d4', borderColor: '#1e1e25' },
        moveHandleStyle: { color: '#2b2b34' },
        textStyle: { color: COLORS.dim, fontSize: 8.5, fontFamily: MONO },
        dataBackground: {
          lineStyle: { color: 'rgba(186, 148, 148, 0.38)' },
          areaStyle: { color: 'rgba(40, 40, 49, 0.35)' },
        },
        selectedDataBackground: {
          lineStyle: { color: 'rgba(176, 226, 212, 0.5)' },
          areaStyle: { color: 'rgba(176, 226, 212, 0.12)' },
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
