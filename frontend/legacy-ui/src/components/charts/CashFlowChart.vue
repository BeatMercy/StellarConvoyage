<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'
import { fmtCompact, fmtPct } from '../../utils/format'

const props = defineProps({
  timeline: { type: Array, default: () => [] },
  height: { type: String, default: '260px' },
})

const option = computed(() => {
  const rows = props.timeline || []
  if (!rows.length) return {}
  return {
    animationDuration: 400,
    textStyle: { fontFamily: FONT },
    grid: { left: 48, right: 46, top: 30, bottom: 26 },
    legend: {
      top: -2,
      right: 0,
      icon: 'roundRect',
      itemWidth: 12,
      itemHeight: 4,
      itemGap: 12,
      textStyle: { color: COLORS.muted, fontSize: 10, fontFamily: FONT },
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(250, 253, 252, 0.03)' } },
      formatter: (params) => {
        const row = rows[params[0].dataIndex]
        const line = (name, value, color) =>
          `<div style="display:flex;gap:8px;align-items:center;margin-top:2px"><span style="width:6px;height:6px;border-radius:2px;background:${color}"></span><span style="color:#e4e8e8">${name}</span><span style="margin-left:auto;font-family:${MONO};color:#fafdfc">${value}</span></div>`
        return (
          `<div style="font-family:${MONO};font-size:10px;color:#e4e8e8">第 ${row.year} 年</div>` +
          line('现金流', fmtCompact(row.cashFlow), '#fafdfc') +
          line('现值', fmtCompact(row.presentValue), '#b0e2d4') +
          line('贴现率', fmtPct(row.discountRate), '#eed49e') +
          line('增长率', fmtPct(row.growth), '#d5c9e3')
        )
      },
    },
    xAxis: {
      type: 'category',
      data: rows.map((row) => `Y${row.year}`),
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: { color: COLORS.dim, fontSize: 9, fontFamily: MONO },
    },
    yAxis: [
      {
        type: 'value',
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: 9,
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
          fontSize: 9,
          fontFamily: MONO,
          formatter: (value) => `${value.toFixed(1)}%`,
        },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '现金流',
        type: 'bar',
        data: rows.map((row) => Number(row.cashFlow.toFixed(2))),
        barWidth: '26%',
        itemStyle: { color: 'rgba(186, 148, 148, 1)', borderRadius: [3, 3, 0, 0] },
      },
      {
        name: '现值',
        type: 'bar',
        data: rows.map((row) => Number(row.presentValue.toFixed(2))),
        barWidth: '26%',
        itemStyle: { color: 'rgba(176, 226, 212, 0.72)', borderRadius: [3, 3, 0, 0] },
      },
      {
        name: '贴现率',
        type: 'line',
        yAxisIndex: 1,
        data: rows.map((row) => Number((row.discountRate * 100).toFixed(2))),
        showSymbol: false,
        lineStyle: { width: 1.4, color: COLORS.amber, type: 'dashed' },
        itemStyle: { color: COLORS.amber },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" />
</template>
