<script setup>
import { computed } from 'vue'
import BaseChart from './BaseChart.vue'
import { COLORS, FONT, MONO, px, tooltipBase } from '../utils/theme'
import { fmtSigned } from '../utils/format'

const props = defineProps({
  mwi: { type: Object, required: true },
})

const gaugeOption = computed(() => {
  const value = Number(props.mwi?.value ?? 0)
  return {
    textStyle: { fontFamily: FONT },
    series: [
      {
        type: 'gauge',
        center: ['50%', '62%'],
        radius: '96%',
        startAngle: 214,
        endAngle: -34,
        min: 0,
        max: 100,
        splitNumber: 4,
        axisLine: {
          lineStyle: {
            width: px(12),
            color: [
              [0.2, COLORS.gauge[0]],
              [0.4, COLORS.gauge[1]],
              [0.6, COLORS.gauge[2]],
              [0.8, COLORS.gauge[3]],
              [1, COLORS.gauge[4]],
            ],
          },
        },
        pointer: {
          length: '54%',
          width: px(4),
          itemStyle: { color: COLORS.text },
        },
        axisTick: {
          distance: -px(12),
          length: px(4),
          splitNumber: 2,
          lineStyle: { color: COLORS.axis, width: 1 },
        },
        splitLine: {
          distance: -px(14),
          length: px(8),
          lineStyle: { color: COLORS.axis, width: 1 },
        },
        axisLabel: { show: false },
        detail: {
          offsetCenter: [0, '18%'],
          formatter: () => value.toFixed(1),
          color: COLORS.text,
          fontSize: px(30),
          fontWeight: 600,
          fontFamily: MONO,
        },
        title: {
          offsetCenter: [0, '58%'],
          color: COLORS.muted,
          fontSize: px(13),
          fontFamily: FONT,
        },
        data: [{ value, name: props.mwi?.level || '' }],
        animationDuration: 700,
      },
    ],
    tooltip: { ...tooltipBase, show: false },
  }
})

const maxContribution = computed(() => {
  const values = (props.mwi?.components || []).map((item) => Math.abs(item.contribution || 0))
  return Math.max(...values, 1)
})

function barWidth(component) {
  return `${Math.min(100, (Math.abs(component.contribution || 0) / maxContribution.value) * 100)}%`
}

function barColor(component) {
  if (component.direction === 'support') return COLORS.green
  return component.key === 'risk' ? COLORS.amber : COLORS.red
}
</script>

<template>
  <div class="mwi-panel">
    <BaseChart :option="gaugeOption" height="11.5rem" />
    <div class="mwi-legend">
      <div v-for="component in mwi.components" :key="component.key" class="mwi-row">
        <span class="mwi-label">{{ component.label }}</span>
        <div class="mwi-track">
          <span class="mwi-fill" :style="{ width: barWidth(component), background: barColor(component) }"></span>
        </div>
        <span class="mwi-num" :class="component.contribution >= 0 ? 'negative' : 'positive'">
          {{ fmtSigned(component.contribution, 1) }}
        </span>
      </div>
      <div class="mwi-row mwi-base">
        <span class="mwi-label">结构基准</span>
        <div class="mwi-track"><span class="mwi-fill base" :style="{ width: `${mwi.offset}%` }"></span></div>
        <span class="mwi-num dim">{{ fmtSigned(mwi.offset, 1) }}</span>
      </div>
    </div>
    <p class="mwi-note">
      高读数 = 高压紧缩水位。输入：10Y {{ (mwi.inputs.rate * 100).toFixed(2) }}% ·
      盈利增长 {{ (mwi.inputs.growth * 100).toFixed(1) }}% ·
      风险溢价 {{ (mwi.inputs.riskPremium * 100).toFixed(2) }}%
    </p>
  </div>
</template>
