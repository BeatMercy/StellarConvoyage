<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'

const props = defineProps({
  heatmap: { type: Object, default: null },
  height: { type: String, default: '20rem' },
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
  const [worst, middle, best] = COLORS.heat
  const tone = (value) => (value < -10 ? worst : value < -5 ? middle : best)

  return {
    animationDuration: 380,
    textStyle: { fontFamily: FONT },
    grid: { left: px(52), right: px(18), top: px(12), bottom: px(52) },
    tooltip: {
      ...tooltipBase,
      formatter: (params) => {
        const [xi, yi, value] = params.value
        return (
          `<div style="color:${COLORS.muted};font-size:${px(12)}px">永续增长 g = ${yLabels[yi]}%</div>` +
          `<div style="color:${COLORS.muted};font-size:${px(12)}px;margin-top:${px(3)}px">无风险利率 r = ${xLabels[xi]}%</div>` +
          `<div style="font-family:${MONO};font-size:${px(18)}px;margin-top:${px(5)}px;color:${tone(value)}">${value.toFixed(2)}%</div>` +
          `<div style="color:${COLORS.dim};font-size:${px(12)}px;margin-top:${px(3)}px">25bp 上行冲击</div>`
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
        fontSize: px(12),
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
        fontSize: px(12),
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
      itemWidth: px(12),
      itemHeight: px(130),
      text: ['-22%', '0%'],
      textStyle: { color: COLORS.dim, fontSize: px(12), fontFamily: MONO },
      inRange: { color: COLORS.heat },
    },
    series: [
      {
        type: 'heatmap',
        data,
        itemStyle: { borderColor: COLORS.surface, borderWidth: px(1.5) },
        emphasis: { itemStyle: { borderColor: COLORS.text, borderWidth: px(1) } },
        progressive: 0,
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" />
</template>
