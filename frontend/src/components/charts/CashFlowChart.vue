<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'
import { fmtCompact, fmtPct } from '../../utils/format'

const props = defineProps({
  timeline: { type: Array, default: () => [] },
  height: { type: String, default: '16rem' },
})

const option = computed(() => {
  const rows = props.timeline || []
  if (!rows.length) return {}
  const flowColor = COLORS.series[0]
  const pvColor = COLORS.series[1]
  const rateColor = COLORS.series[5]
  return {
    animationDuration: 400,
    textStyle: { fontFamily: FONT },
    grid: { left: px(56), right: px(52), top: px(34), bottom: px(28) },
    legend: {
      top: 0,
      right: 0,
      icon: 'roundRect',
      itemWidth: px(14),
      itemHeight: px(5),
      itemGap: px(14),
      textStyle: { color: COLORS.muted, fontSize: px(13), fontFamily: FONT },
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'shadow', shadowStyle: { color: COLORS.track } },
      formatter: (params) => {
        const row = rows[params[0].dataIndex]
        const line = (name, value, color) =>
          `<div style="display:flex;gap:${px(10)}px;align-items:center;margin-top:${px(3)}px"><span style="width:${px(8)}px;height:${px(8)}px;border-radius:${px(2)}px;background:${color}"></span><span style="color:${COLORS.muted}">${name}</span><span style="margin-left:auto;font-family:${MONO};color:${COLORS.text}">${value}</span></div>`
        return (
          `<div style="font-family:${MONO};font-size:${px(12)}px;color:${COLORS.muted}">第 ${row.year} 年</div>` +
          line('现金流', fmtCompact(row.cashFlow), flowColor) +
          line('现值', fmtCompact(row.presentValue), pvColor) +
          line('贴现率', fmtPct(row.discountRate), rateColor) +
          line('增长率', fmtPct(row.growth), COLORS.violet)
        )
      },
    },
    xAxis: {
      type: 'category',
      data: rows.map((row) => `Y${row.year}`),
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: { color: COLORS.dim, fontSize: px(12), fontFamily: MONO },
    },
    yAxis: [
      {
        type: 'value',
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(12),
          fontFamily: MONO,
          formatter: (value) => fmtCompact(value),
        },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        type: 'value',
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
    ],
    series: [
      {
        name: '现金流',
        type: 'bar',
        data: rows.map((row) => Number(row.cashFlow.toFixed(2))),
        barWidth: '26%',
        itemStyle: { color: flowColor, borderRadius: [px(4), px(4), 0, 0] },
      },
      {
        name: '现值',
        type: 'bar',
        data: rows.map((row) => Number(row.presentValue.toFixed(2))),
        barWidth: '26%',
        itemStyle: { color: pvColor, borderRadius: [px(4), px(4), 0, 0] },
      },
      {
        name: '贴现率',
        type: 'line',
        yAxisIndex: 1,
        data: rows.map((row) => Number((row.discountRate * 100).toFixed(2))),
        showSymbol: false,
        lineStyle: { width: px(1.6), color: rateColor, type: 'dashed' },
        itemStyle: { color: rateColor },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" />
</template>
