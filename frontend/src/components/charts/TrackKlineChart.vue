<script setup>
import { computed } from 'vue'

import BaseChart from '../BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../../utils/theme'
import { usePriceMarks } from '../../composables/usePriceMarks'
import { priceHeadroom, rangeMarkPoints, recentMarkLines } from '../../utils/priceMarks'

const props = defineProps({
  bars: { type: Array, default: () => [] },
  signals: { type: Array, default: () => [] },
  height: { type: String, default: '30rem' },
  loading: { type: Boolean, default: false },
  // Flux Prism 光场：加载等待 + 数据就绪后的完整生成揭示
  flux: { type: Boolean, default: true },
  // 副图指标：dcbp = DCBP 动量底部反转（DC 曲线 + 红柱），kdj = 原 J 线
  subChart: { type: String, default: 'dcbp' },
  // DCBP 选项：是否要求底背离（关掉后只保留 0 轴下方拐头）
  requireDiv: { type: Boolean, default: true },
})

// 价格标记：可见范围最高 / 最低价 + 最近 30 个交易日最高 / 最低位
const initialStart = computed(() => {
  const count = (props.bars || []).length
  return count > 160 ? Math.max(0, 100 - (160 / count) * 100) : 0
})
const { zoom, marks: priceMarks, onDataZoom } = usePriceMarks(() => props.bars || [], initialStart)

const SIGNAL_LABELS = {
  s1: 'S1 放量大阴线',
  s2: 'S2 二次派发',
  reduce: '减仓',
  buy: 'J<0 买点',
  probe: '临界买点',
  add: '超B 加仓',
}

function isSell(kind) {
  return kind === 's1' || kind === 's2' || kind === 'reduce'
}

// 信号泡泡（与缩放无关，固定在各自的 K 线上）
const signalMarks = computed(() => {
  const bars = props.bars || []
  const byDate = new Map(bars.map((bar) => [bar.date, bar]))
  return (props.signals || [])
    .map((signal) => {
      const bar = byDate.get(signal.date)
      if (!bar) return null
      const sell = isSell(signal.kind)
      return {
        name: signal.short,
        value: signal.short,
        coord: [signal.date, sell ? bar.high * 1.018 : bar.low * 0.982],
        symbol: 'circle',
        symbolSize: px(22),
        itemStyle: {
          // 信号泡泡：红买绿卖，白字
          color: sell ? COLORS.signalSell : COLORS.signalBuy,
          borderColor: COLORS.surface,
          borderWidth: px(1.5),
        },
        label: {
          show: true,
          formatter: () => signal.short,
          color: '#ffffff',
          fontSize: px(11),
          fontWeight: 700,
          fontFamily: FONT,
        },
      }
    })
    .filter(Boolean)
})

const signalDates = computed(() => new Set((props.signals || []).map((signal) => signal.date)))

const option = computed(() => {
  const bars = props.bars || []
  if (!bars.length) return {}
  const UP = COLORS.up
  const DOWN = COLORS.down

  const dates = bars.map((bar) => bar.date)
  const candles = bars.map((bar) => [bar.open, bar.close, bar.low, bar.high])
  const bbi = bars.map((bar) => bar.bbi)
  const base = bars.map((bar) => bar.base)
  const trend = bars.map((bar) => bar.trend)
  const jLine = bars.map((bar) => bar.j)
  const isDcbp = props.subChart === 'dcbp'
  const dcLine = bars.map((bar) => bar.dc ?? null)
  // 「要求底背离」开关：开 → dcbpDiv，关 → dcbpAll（旧数据回退到 dcbp）
  const hasDcbpSignal = (bar) => Boolean(props.requireDiv ? (bar.dcbpDiv ?? bar.dcbp) : (bar.dcbpAll ?? bar.dcbp))
  // 红柱：信号日画 0 → DC[拐头前低点]，非信号日为 null
  const dcBars = bars.map((bar, index) => (hasDcbpSignal(bar) ? (index > 0 ? bars[index - 1].dc : bar.dc) ?? null : null))

  const labelInterval = Math.max(1, Math.ceil(bars.length / 8))

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    legend: {
      top: 0,
      right: px(8),
      icon: 'roundRect',
      itemWidth: px(14),
      itemHeight: px(4),
      itemGap: px(14),
      textStyle: { color: COLORS.muted, fontSize: px(13) },
      data: isDcbp ? ['BBI', '短期底部', '长期趋势', 'DC', 'DCBP 红柱'] : ['BBI', '短期底部', '长期趋势', 'J'],
    },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: COLORS.axis } },
      formatter: (params) => {
        if (!params?.length) return ''
        const bar = bars[params[0].dataIndex]
        if (!bar) return ''
        const change = bar.open ? ((bar.close / bar.open - 1) * 100).toFixed(2) : '—'
        const row = (label, value, color = COLORS.text) =>
          `<div style="display:flex;justify-content:space-between;gap:${px(20)}px;margin-top:${px(3)}px">` +
          `<span style="color:${COLORS.muted}">${label}</span>` +
          `<span style="font-family:${MONO};color:${color}">${value}</span></div>`
        const flags = Object.entries(bar.flags || {})
          .filter(([, value]) => value)
          .map(([key]) => SIGNAL_LABELS[key] || key)
        if (isDcbp && hasDcbpSignal(bar)) flags.push('DCBP 底部反转红柱')
        return (
          `<div style="font-family:${MONO};color:${COLORS.dim};font-size:${px(12)}px;margin-bottom:${px(6)}px">${bar.date}</div>` +
          row('开', bar.open) +
          row('高', bar.high) +
          row('低', bar.low) +
          row('收', bar.close) +
          row('当日', `${Number(change) >= 0 ? '+' : ''}${change}%`, Number(change) >= 0 ? UP : DOWN) +
          (isDcbp ? row('DC', bar.dc ?? '—', COLORS.violet) : row('J', bar.j ?? '—', COLORS.violet)) +
          row('BBI / 底部', `${bar.bbi ?? '—'} / ${bar.base ?? '—'}`, COLORS.blue) +
          (flags.length
            ? `<div style="margin-top:${px(6)}px;color:${COLORS.amber};font-size:${px(12)}px">${flags.join(' · ')}</div>`
            : '')
        )
      },
    },
    grid: [
      { left: px(64), right: px(18), top: px(30), height: '60%' },
      { left: px(64), right: px(18), top: '78%', height: '14%' },
    ],
    xAxis: [
      {
        type: 'category',
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: COLORS.axis } },
        axisTick: { show: false },
        axisLabel: { show: false },
        splitLine: { show: false },
      },
      {
        type: 'category',
        gridIndex: 1,
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: COLORS.axis } },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(12),
          fontFamily: MONO,
          interval: labelInterval,
          formatter: (value) => String(value).slice(5),
        },
        splitLine: { show: false },
      },
    ],
    yAxis: [
      {
        scale: true,
        ...priceHeadroom(),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: px(12), fontFamily: MONO },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        gridIndex: 1,
        ...(isDcbp ? { min: -1, max: 1, interval: 0.5 } : { scale: true }),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: px(12), fontFamily: MONO },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
    ],
    dataZoom: [
      {
        type: 'inside',
        xAxisIndex: [0, 1],
        zoomOnMouseWheel: true, // 滚轮缩放
        moveOnMouseMove: true, // 鼠标拖拽平移 X 轴
        moveOnMouseWheel: false, // 滚轮不平移，只缩放
        preventDefaultMouseMove: true, // 拖拽时不触发页面滚动与文本选中
      },
    ],
    series: [
      {
        name: 'K 线',
        type: 'candlestick',
        data: candles,
        itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN },
      },
      {
        name: 'BBI',
        type: 'line',
        data: bbi,
        symbol: 'none',
        lineStyle: { width: px(1.4), color: COLORS.blue },
        itemStyle: { color: COLORS.blue },
        z: 3,
      },
      {
        name: '短期底部',
        type: 'line',
        data: base,
        symbol: 'none',
        lineStyle: { width: px(1.5), color: COLORS.teal },
        itemStyle: { color: COLORS.teal },
        z: 3,
      },
      {
        name: '长期趋势',
        type: 'line',
        data: trend,
        symbol: 'none',
        lineStyle: { width: px(1.3), color: COLORS.amber, type: 'dashed' },
        itemStyle: { color: COLORS.amber },
        z: 2,
      },
      ...(isDcbp
        ? [
            {
              name: 'DC',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 1,
              data: dcLine,
              symbol: 'none',
              lineStyle: { width: px(1.4), color: COLORS.violet },
              itemStyle: { color: COLORS.violet },
              markLine: {
                symbol: 'none',
                silent: true,
                lineStyle: { color: COLORS.axis, width: 1, type: 'dashed' },
                label: { show: false },
                data: [{ yAxis: 0 }],
              },
            },
            {
              name: 'DCBP 红柱',
              type: 'bar',
              xAxisIndex: 1,
              yAxisIndex: 1,
              data: dcBars,
              barWidth: px(7),
              itemStyle: { color: UP },
              z: 2,
            },
          ]
        : [
            {
              name: 'J',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 1,
              data: jLine,
              symbol: 'none',
              lineStyle: { width: px(1.3), color: COLORS.violet },
              itemStyle: { color: COLORS.violet },
              markLine: {
                symbol: 'none',
                silent: true,
                lineStyle: { color: COLORS.axis, width: 1, type: 'dashed' },
                label: { show: false },
                data: [{ yAxis: 0 }, { yAxis: 90 }],
              },
            },
          ]),
    ],
  }
})

// 缩放补丁：只合并可见区间与价格标记，不重建图表（重建会打断拖拽）
const patch = computed(() => {
  if (!(props.bars || []).length) return null
  return {
    dataZoom: [{ start: zoom.value.start, end: zoom.value.end }],
    series: [
      {
        name: 'K 线',
        markPoint: {
          silent: false,
          data: [
            ...signalMarks.value,
            ...rangeMarkPoints(priceMarks.value, { avoid: (mark) => signalDates.value.has(mark.date) }),
          ],
        },
        markLine: {
          silent: true,
          symbol: 'none',
          animation: false,
          data: recentMarkLines(priceMarks.value),
        },
      },
    ],
  }
})
</script>

<template>
  <BaseChart
    :option="option"
    :patch="patch"
    :height="height"
    :loading="loading"
    :flux="flux"
    flux-label="日 K 线与信号生成中"
    @datazoom="onDataZoom"
  />
</template>
