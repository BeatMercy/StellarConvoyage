<script setup>
import { computed } from 'vue'
import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../../utils/theme'

const props = defineProps({
  curve: { type: Array, default: () => [] },
  zones: { type: Array, default: () => [] },
  marketRate: { type: Number, default: null },
  marketValue: { type: Number, default: null },
  marketCap: { type: Number, default: null },
  impliedRate: { type: Number, default: null },
  height: { type: String, default: '320px' },
})

const option = computed(() => {
  const points = (props.curve || []).filter((item) => Number.isFinite(item.value))
  if (!points.length) return {}
  const data = points.map((item) => [Number((item.rate * 100).toFixed(3)), Number(item.value.toFixed(2))])
  const zoneList = props.zones?.length
    ? props.zones
    : [
        { level: 1, shortName: '水位一', color: '#b6e5e7', lowerPct: 0.5, upperPct: 1.5 },
        { level: 2, shortName: '水位二', color: '#c8e3be', lowerPct: 1.5, upperPct: 3.0 },
        { level: 3, shortName: '水位三', color: '#eed49e', lowerPct: 3.0, upperPct: 4.5 },
        { level: 4, shortName: '水位四', color: '#f5b7ae', lowerPct: 4.5, upperPct: 8.5 },
      ]

  const markAreas = zoneList.map((zone) => [
    {
      xAxis: zone.lowerPct ?? 0.5,
      itemStyle: { color: `${zone.color}0e` },
      label: {
        show: true,
        position: 'insideTop',
        color: `${zone.color}cc`,
        fontSize: 9,
        fontFamily: MONO,
        formatter: zone.shortName,
      },
    },
    { xAxis: zone.upperPct ?? 8.5 },
  ])

  const marker =
    Number.isFinite(props.marketRate) && Number.isFinite(props.marketValue)
      ? [
          {
            value: [Number((props.marketRate * 100).toFixed(2)), Number(props.marketValue.toFixed(2))],
            itemStyle: { color: '#fafdfc' },
          },
        ]
      : []

  const markLineData = []
  if (Number.isFinite(props.marketRate)) {
    markLineData.push({
      xAxis: Number((props.marketRate * 100).toFixed(2)),
      lineStyle: { color: 'rgba(250, 253, 252, 0.42)', type: 'dashed', width: 1 },
      label: { show: false },
    })
  }
  if (Number.isFinite(props.marketCap) && props.marketCap > 0) {
    markLineData.push({
      yAxis: props.marketCap,
      lineStyle: { color: 'rgba(238, 212, 158, 0.55)', type: 'dashed', width: 1 },
      label: {
        show: true,
        position: 'insideStartTop',
        formatter: '当前市值',
        color: COLORS.amber,
        fontSize: 9,
        fontFamily: MONO,
      },
    })
  }
  if (Number.isFinite(props.impliedRate)) {
    markLineData.push({
      xAxis: Number((props.impliedRate * 100).toFixed(2)),
      lineStyle: { color: 'rgba(238, 212, 158, 0.55)', type: 'dashed', width: 1 },
      label: { show: false },
    })
  }

  const impliedPoint =
    Number.isFinite(props.impliedRate) && Number.isFinite(props.marketCap) && props.marketCap > 0
      ? [[Number((props.impliedRate * 100).toFixed(2)), Number(props.marketCap.toFixed(2))]]
      : []

  return {
    animationDuration: 500,
    textStyle: { fontFamily: FONT },
    grid: { left: 50, right: 18, top: 18, bottom: 34 },
    tooltip: {
      ...tooltipBase,
      trigger: 'item',
      formatter: (params) => {
        if (!params?.value) return ''
        const [rate, value] = params.value
        const point = points.find((item) => Math.abs(item.rate * 100 - rate) < 0.01)
        const multiple = point?.multiple ? `<div style="color:#e4e8e8;margin-top:2px">估值倍数 ${point.multiple.toFixed(1)}×</div>` : ''
        return (
          `<div style="font-family:${MONO};color:#e4e8e8;font-size:10px">无风险利率</div>` +
          `<div style="font-family:${MONO};font-size:15px;color:#fafdfc;margin-top:2px">${rate.toFixed(2)}%</div>` +
          `<div style="color:#b0e2d4;font-family:${MONO};margin-top:4px">内在价值 ${Math.round(value).toLocaleString('zh-CN')}</div>` +
          multiple
        )
      },
    },
    xAxis: {
      type: 'value',
      min: 0,
      max: 9,
      interval: 1,
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      axisLabel: {
        color: COLORS.dim,
        fontSize: 9,
        fontFamily: MONO,
        formatter: (value) => `${value.toFixed(0)}%`,
      },
      splitLine: { lineStyle: { color: COLORS.grid } },
    },
    yAxis: {
      type: 'log',
      logBase: 10,
      min: (value) => Math.max(10, value.min * 0.75),
      max: (value) =>
        Math.max(value.max, Number.isFinite(props.marketCap) ? props.marketCap : 0) * 1.25,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: COLORS.dim,
        fontSize: 9,
        fontFamily: MONO,
        formatter: (value) => (value >= 1000 ? `${(value / 1000).toFixed(1)}k` : value.toFixed(0)),
      },
      splitLine: { lineStyle: { color: COLORS.grid } },
    },
    series: [
      {
        type: 'line',
        name: '内在价值',
        data,
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 2.4, color: COLORS.fg },
        itemStyle: { color: COLORS.fg },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: 'rgba(186, 148, 148, 0.52)' },
              { offset: 0.55, color: 'rgba(213, 201, 227, 0.13)' },
              { offset: 1, color: 'rgba(186, 148, 148, 0.02)' },
            ],
          },
        },
        markArea: { silent: true, data: markAreas },
        markLine:
          markLineData.length > 0
            ? {
                silent: true,
                symbol: 'none',
                data: markLineData,
              }
            : undefined,
      },
      {
        type: 'effectScatter',
        name: '当前',
        data: marker,
        symbolSize: 8,
        rippleEffect: { scale: 2.6, brushType: 'stroke' },
        itemStyle: { color: COLORS.fg, shadowBlur: 14, shadowColor: 'rgba(186, 148, 148, 1)' },
        z: 5,
        tooltip: { show: false },
      },
      {
        type: 'scatter',
        name: '隐含利率',
        data: impliedPoint,
        symbolSize: 7,
        itemStyle: { color: COLORS.amber, borderColor: '#1e1e25', borderWidth: 1.5 },
        z: 6,
        tooltip: { show: false },
      },
    ],
  }
})
</script>

<template>
  <BaseChart :option="option" :height="height" />
</template>
