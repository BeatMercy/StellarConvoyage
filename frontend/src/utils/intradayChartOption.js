// 分时做 T 图的 ECharts 配置：纯函数，便于脱离浏览器单测。
import { COLORS, FONT, MONO, px, tooltipBase } from './theme'

const ZONE_GRAY = '#909090'
const TREND_COLOR = '#ffcc66'

function sliceToCursor(array, end, gate) {
  return (array || []).map((value, index) => (index <= end && (!gate || gate[index]) ? value : null))
}

/**
 * @param {{bars: Array, result: object|null, cursor: number, preClose: number, forecast?: object|null}} input
 */
export function buildIntradayOption({
  bars = [],
  result = null,
  cursor = 0,
  preClose = 0,
  forecast = null,
} = {}) {
  if (!bars.length) return {}

  const series = result?.series || {}
  const fseries = forecast?.series || {}
  const levels = forecast?.levels || {}
  const end = Math.max(0, Math.min(bars.length - 1, Number(cursor) || 0))
  const times = bars.map((bar) => bar.time)

  // 纵轴按整日区间固定，重播时不会随已出现的价格反复缩放
  let low = Infinity
  let high = -Infinity
  const track = (value) => {
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return
    if (value < low) low = value
    if (value > high) high = value
  }
  for (const bar of bars) {
    track(bar.low)
    track(bar.high)
    track(bar.close)
  }
  // 目标价只在出现过信号后才有意义，否则会把 0.01 的下限拉进纵轴
  ;(series.qshow || []).forEach((value, index) => {
    if (series.qhas?.[index]) track(value)
  })
  ;(series.sshow || []).forEach((value, index) => {
    if (series.shas?.[index]) track(value)
  })
  if (preClose > 0) track(preClose)
  // 买入区间参与纵轴，否则会画到图外看不见；
  // 加仓深水价离当日区间太远时会把走势压扁，就不画这条线了
  const dayLow = low
  const dayHigh = high
  const zoneLow = levels.buyLow
  const zoneHigh = levels.buyHigh
  if (zoneLow) track(zoneLow)
  if (zoneHigh) track(zoneHigh)
  const addPrice = levels.addPrice
  const addVisible = Boolean(addPrice && addPrice >= dayLow && addPrice <= dayHigh)
  if (addVisible) track(addPrice)
  const bounds = Number.isFinite(low) && Number.isFinite(high)
    ? { min: low - Math.max((high - low) * 0.08, high * 0.001), max: high + Math.max((high - low) * 0.08, high * 0.001) }
    : {}

  const priceData = sliceToCursor(series.close, end)
  const avgData = sliceToCursor(series.avg, end)
  const sellData = sliceToCursor(series.qshow, end, series.qhas)
  const absorbData = sliceToCursor(series.sshow, end, series.shas)
  const entryData = sliceToCursor(series.qent, end, series.qhas)
  const exitData = sliceToCursor(series.sent, end, series.shas)
  const volumeData = sliceToCursor(series.volume, end)
  const txData = sliceToCursor(series.tx, end)
  const bandUpperData = sliceToCursor(fseries.bandUpper, end)
  const bandLowerData = sliceToCursor(fseries.bandLower, end)
  const tSellData = sliceToCursor(fseries.tSell, end)
  const lowZone = sliceToCursor(series.lw, end).map((value) => (value ? 8 : null))
  const highZoneBase = sliceToCursor(series.hw, end).map((value) => (value ? 92 : null))
  const highZone = sliceToCursor(series.hw, end).map((value) => (value ? 8 : null))
  const confirmLow = sliceToCursor(series.lp, end).map((value) => (value ? 12 : null))
  const confirmHighBase = sliceToCursor(series.hp, end).map((value) => (value ? 88 : null))
  const confirmHigh = sliceToCursor(series.hp, end).map((value) => (value ? 12 : null))

  const signals = (result?.signals || []).filter((item) => item.index <= end)
  const buyMarks = signals
    .filter((item) => item.type === 'buy')
    .map((item) => ({ value: [item.index, item.price], signal: item }))
  const sellMarks = signals
    .filter((item) => item.type === 'sell')
    .map((item) => ({ value: [item.index, item.price], signal: item }))
  const touchMarks = (result?.touches || [])
    .filter((item) => item.index <= end)
    .map((item) => ({ value: [item.index, item.price], touch: item }))
  const buyTexts = buyMarks.map((item) => ({ value: [item.value[0], 21] }))
  const sellTexts = sellMarks.map((item) => ({ value: [item.value[0], 84] }))

  // 昨收与加仓深水价：计划价，标在图上做参照
  const priceMarkLines = []
  if (preClose > 0) {
    priceMarkLines.push({
      yAxis: preClose,
      lineStyle: { color: COLORS.dim, type: 'dashed', width: 1 },
      label: {
        show: true,
        position: 'insideEndTop',
        formatter: `昨收 ${preClose.toFixed(2)}`,
        color: COLORS.dim,
        fontSize: px(11),
        fontFamily: MONO,
      },
    })
  }
  if (addVisible) {
    priceMarkLines.push({
      yAxis: addPrice,
      lineStyle: { color: COLORS.cyan, type: 'dashed', width: 1 },
      label: {
        show: true,
        position: 'insideEndBottom',
        formatter: `加仓 ${levels.addPrice.toFixed(2)}`,
        color: COLORS.cyan,
        fontSize: px(11),
        fontFamily: MONO,
      },
    })
  }

  const labelInterval = Math.max(1, Math.ceil(bars.length / 8))
  const buyColor = COLORS.signalBuy
  const sellColor = COLORS.signalSell

  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    tooltip: {
      ...tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: COLORS.axis } },
      formatter: (params) => {
        const index = params?.[0]?.dataIndex
        const bar = bars[index]
        if (!bar) return ''
        const row = (label, value, color = COLORS.text) =>
          `<div style="display:flex;justify-content:space-between;gap:${px(20)}px;margin-top:${px(3)}px">` +
          `<span style="color:${COLORS.muted}">${label}</span>` +
          `<span style="font-family:${MONO};color:${color}">${value}</span></div>`
        const num = (value, digits = 3) =>
          typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
        const change = preClose > 0 ? ((bar.close / preClose - 1) * 100).toFixed(2) : null
        return (
          `<div style="font-family:${MONO};color:${COLORS.dim};font-size:${px(12)}px;margin-bottom:${px(6)}px">${bar.time}</div>` +
          row('现价', num(bar.close), COLORS.text) +
          row('均价', num(series.avg?.[index]), COLORS.amber) +
          (change !== null
            ? row(
                '涨跌',
                `${Number(change) >= 0 ? '+' : ''}${change}%`,
                Number(change) >= 0 ? buyColor : sellColor,
              )
            : '') +
          row('趋势 TX', num(series.tx?.[index], 1), COLORS.amber) +
          row('卖（当前预测）', series.qhas?.[index] ? num(series.qshow?.[index]) : '—', sellColor) +
          row('吸（当前预测）', series.shas?.[index] ? num(series.sshow?.[index]) : '—', buyColor) +
          row('买基准', series.qhas?.[index] ? num(series.qent?.[index]) : '—') +
          row('逃基准', series.shas?.[index] ? num(series.sent?.[index]) : '—') +
          (zoneHigh ? row('买入区间', `${num(zoneLow)} ~ ${num(zoneHigh)}`, COLORS.teal) : '') +
          (fseries.tBuy?.[index] ? row('做T买价锚', num(fseries.tBuy[index]), COLORS.teal) : '') +
          (fseries.tSell?.[index] ? row('做T卖价锚', num(fseries.tSell[index]), COLORS.violet) : '') +
          (fseries.netBp?.[index] != null
            ? row('扣费后净空间', `${num(fseries.netBp[index], 0)} bp`, COLORS.violet)
            : '') +
          row('成交量', `${((bar.volume || 0) / 100).toFixed(0)} 手`)
        )
      },
    },
    grid: [
      { left: px(66), right: px(18), top: px(26), height: '52%' },
      { left: px(66), right: px(18), top: '63%', height: '9%' },
      { left: px(66), right: px(18), top: '76%', height: '17%' },
    ],
    xAxis: [0, 1, 2].map((gridIndex) => ({
      type: 'category',
      gridIndex,
      data: times,
      boundaryGap: false,
      axisLine: { lineStyle: { color: COLORS.axis } },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel:
        gridIndex === 2
          ? { color: COLORS.dim, fontSize: px(12), fontFamily: MONO, interval: labelInterval }
          : { show: false },
    })),
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        scale: true,
        ...bounds,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: COLORS.dim,
          fontSize: px(12),
          fontFamily: MONO,
          formatter: (value) => value.toFixed(2),
        },
        splitLine: { lineStyle: { color: COLORS.grid } },
      },
      {
        type: 'value',
        gridIndex: 1,
        splitNumber: 2,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { show: false },
        splitLine: { show: false },
      },
      {
        type: 'value',
        gridIndex: 2,
        min: 0,
        max: 100,
        interval: 50,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLORS.dim, fontSize: px(12), fontFamily: MONO },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '价格',
        type: 'line',
        data: priceData,
        showSymbol: false,
        lineStyle: { width: px(2), color: COLORS.primary },
        itemStyle: { color: COLORS.primary },
        markLine: priceMarkLines.length
          ? { silent: true, symbol: 'none', data: priceMarkLines }
          : undefined,
        markArea:
          zoneHigh && zoneLow
            ? {
                silent: true,
                itemStyle: { color: COLORS.teal, opacity: 0.14 },
                label: {
                  show: true,
                  position: 'insideTopLeft',
                  formatter: '买入区间',
                  color: COLORS.teal,
                  fontSize: px(11),
                  fontFamily: MONO,
                },
                data: [
                  [
                    { xAxis: 0, yAxis: zoneLow },
                    { xAxis: times.length - 1, yAxis: zoneHigh },
                  ],
                ],
              }
            : undefined,
      },
      {
        name: '均价',
        type: 'line',
        data: avgData,
        showSymbol: false,
        lineStyle: { width: px(1.5), color: COLORS.amber },
        itemStyle: { color: COLORS.amber },
      },
      {
        name: '可达上沿',
        type: 'line',
        data: bandUpperData,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: 1, type: 'dotted', color: COLORS.dim, opacity: 0.6 },
        itemStyle: { color: COLORS.dim },
        tooltip: { show: false },
      },
      {
        name: '可达下沿',
        type: 'line',
        data: bandLowerData,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: 1, type: 'dotted', color: COLORS.dim, opacity: 0.6 },
        itemStyle: { color: COLORS.dim },
        tooltip: { show: false },
      },
      {
        name: '做T卖锚',
        type: 'line',
        data: tSellData,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: px(1.5), type: 'dashed', color: COLORS.violet },
        itemStyle: { color: COLORS.violet },
        endLabel: {
          show: true,
          formatter: (params) => `卖锚 ${Number(params.value).toFixed(2)}`,
          color: COLORS.violet,
          fontSize: px(12),
          fontFamily: MONO,
        },
      },
      {
        name: '卖',
        type: 'line',
        data: sellData,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: px(1.5), color: sellColor },
        itemStyle: { color: sellColor },
        endLabel: {
          show: true,
          formatter: (params) => `卖 ${Number(params.value).toFixed(3)}`,
          color: sellColor,
          fontSize: px(12),
          fontFamily: MONO,
        },
      },
      {
        name: '吸',
        type: 'line',
        data: absorbData,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: px(1.5), color: buyColor },
        itemStyle: { color: buyColor },
        endLabel: {
          show: true,
          formatter: (params) => `吸 ${Number(params.value).toFixed(3)}`,
          color: buyColor,
          fontSize: px(12),
          fontFamily: MONO,
        },
      },
      {
        name: '买基准',
        type: 'line',
        data: entryData,
        showSymbol: false,
        lineStyle: { width: 1, type: 'dotted', color: COLORS.muted },
        itemStyle: { color: COLORS.muted },
      },
      {
        name: '逃基准',
        type: 'line',
        data: exitData,
        showSymbol: false,
        lineStyle: { width: 1, type: 'dotted', color: COLORS.muted },
        itemStyle: { color: COLORS.muted },
      },
      {
        name: '买',
        type: 'scatter',
        data: buyMarks,
        symbol: 'triangle',
        symbolSize: px(11),
        itemStyle: { color: buyColor },
        label: {
          show: true,
          position: 'bottom',
          formatter: '买',
          color: buyColor,
          fontSize: px(12),
          fontWeight: 700,
          fontFamily: FONT,
        },
        tooltip: { show: false },
      },
      {
        name: '逃',
        type: 'scatter',
        data: sellMarks,
        symbol: 'triangle',
        symbolRotate: 180,
        symbolSize: px(11),
        itemStyle: { color: sellColor },
        label: {
          show: true,
          position: 'top',
          formatter: '逃',
          color: sellColor,
          fontSize: px(12),
          fontWeight: 700,
          fontFamily: FONT,
        },
        tooltip: { show: false },
      },
      {
        name: '触及',
        type: 'scatter',
        data: touchMarks,
        symbol: 'circle',
        symbolSize: px(6),
        itemStyle: { color: COLORS.surface, borderColor: COLORS.amber, borderWidth: px(1.5) },
        tooltip: { show: false },
      },
      {
        name: '成交量',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: volumeData,
        barWidth: px(2),
        itemStyle: { color: COLORS.track },
      },
      {
        name: '趋势',
        type: 'line',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: txData,
        showSymbol: false,
        lineStyle: { width: px(2), color: TREND_COLOR },
        itemStyle: { color: TREND_COLOR },
        markLine: {
          silent: true,
          symbol: 'none',
          data: [
            { yAxis: 13, lineStyle: { color: COLORS.dim, width: 1 } },
            { yAxis: 90, lineStyle: { color: COLORS.dim, width: 1 } },
            { yAxis: 50, lineStyle: { color: COLORS.grid, width: 1, type: 'dashed' } },
          ],
          label: { show: false },
        },
      },
      {
        name: '低位观察',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: lowZone,
        barWidth: px(2),
        itemStyle: { color: ZONE_GRAY },
        tooltip: { show: false },
      },
      {
        name: '高位观察底',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        stack: 'highZone',
        data: highZoneBase,
        barWidth: px(2),
        itemStyle: { color: 'transparent' },
        tooltip: { show: false },
        silent: true,
      },
      {
        name: '高位观察',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        stack: 'highZone',
        data: highZone,
        barWidth: px(2),
        itemStyle: { color: ZONE_GRAY },
        tooltip: { show: false },
      },
      {
        name: '低位确认',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: confirmLow,
        barWidth: px(2),
        itemStyle: { color: '#4040ff' },
        tooltip: { show: false },
      },
      {
        name: '高位确认底',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        stack: 'confirmZone',
        data: confirmHighBase,
        barWidth: px(2),
        itemStyle: { color: 'transparent' },
        tooltip: { show: false },
        silent: true,
      },
      {
        name: '高位确认',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        stack: 'confirmZone',
        data: confirmHigh,
        barWidth: px(2),
        itemStyle: { color: '#66cc44' },
        tooltip: { show: false },
      },
      {
        name: '买字',
        type: 'scatter',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: buyTexts,
        symbol: 'none',
        label: {
          show: true,
          formatter: '买',
          color: buyColor,
          fontSize: px(11),
          fontWeight: 700,
          fontFamily: FONT,
        },
        tooltip: { show: false },
        silent: true,
      },
      {
        name: '逃字',
        type: 'scatter',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: sellTexts,
        symbol: 'none',
        label: {
          show: true,
          formatter: '逃',
          color: sellColor,
          fontSize: px(11),
          fontWeight: 700,
          fontFamily: FONT,
        },
        tooltip: { show: false },
        silent: true,
      },
    ],
  }
}
