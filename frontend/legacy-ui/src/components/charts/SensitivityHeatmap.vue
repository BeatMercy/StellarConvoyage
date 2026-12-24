<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'

const props = defineProps({
  heatmap: { type: Object, default: null },
  height: { type: String, default: '320px' },
})

const option = computed(() => {
  const payload = props.heatmap
  if (!payload?.rates?.length) return {}
  const data = []
  payload.values.forEach((row, yi) => {
    row.forEach((value, xi) => {
      if (typeof value === 'number' && Number.isFinite(value)) {
        data.push([xi, yi, value])
      }
    })
  })

  const xLabels = payload.rates.map((rate) => `${(rate * 100).toFixed(1)}`)
  const yLabels = payload.growths.map((growth) => `${(growth * 100).toFixed(1)}`)

  return {
    animationDuration: 380,
    textStyle: { fontFamily: FONT },
    grid: { left: 44, right: 16, top: 10, bottom: 44 },
    tooltip: {
      ...tooltipBase,
      formatter: (params) => {
        const [xi, yi, value] = params.value
        return (
          `<div style="color:#e4e8e8;font-size:10px">永续增长 g = ${yLabels[yi]}%</div>` +
          `<div style="color:#e4e8e8;font-size:10px;margin-top:2px">无风险利率 r = ${xLabels[xi]}%</div>` +
          `<div style="font-family:${MONO};font-size:16px;margin-top:4px;color:${value < -10 ? '#f5b7ae' : value < -5 ? '#eed49e' : '#b0e2d4'}">${value.toFixed(2)}%</div>` +
          `<div style="color:#dcdede;font-size:9.5px;margin-top:2px">25bp 上行冲击</div>`
        )
      },
    },
    xAxis: {
      type: 'category',
      data: xLabels,
      splitArea: { show: false },
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: {
        color: COLORS.dim,
        fontSize: 9,
        fontFamily: MONO,
        interval: 3,
        formatter: (value) => `${value}%`,
      },
    },
    yAxis: {
      type: 'category',
      data: yLabels,
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: {
        color: COLORS.dim,
        fontSize: 9,
        fontFamily: MONO,
        interval: 3,
        formatter: (value) => `${value}%`,
      },
    },
    visualMap: {
      min: -22,
      max: 0,
      calculable: false,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      itemWidth: 10,
      itemHeight: 110,
      text: ['-22%', '0%'],
      textStyle: { color: COLORS.dim, fontSize: 9, fontFamily: MONO },
      inRange: { color: ['#f5b7ae', '#eed49e', '#b0e2d4'] },
    },
    series: [
      {
        type: 'heatmap',
        data,
        itemStyle: { borderColor: '#1e1e25', borderWidth: 1.5 },
        emphasis: { itemStyle: { borderColor: '#fafdfc', borderWidth: 1, shadowBlur: 8 } },
        progressive: 0,
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" />
</template>
