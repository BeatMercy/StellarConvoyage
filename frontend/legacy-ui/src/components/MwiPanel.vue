<script setup>
import { computed } from 'vue'
import BaseChart from './BaseChart.vue'
import { COLORS, FONT, MONO, tooltipBase } from '../utils/theme'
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
        center: ['50%', '60%'],
        radius: '98%',
        startAngle: 214,
        endAngle: -34,
        min: 0,
        max: 100,
        splitNumber: 4,
        axisLine: {
          lineStyle: {
            width: 11,
            color: [
              [0.2, '#b6e5e7'],
              [0.4, '#c8e3be'],
              [0.6, '#eed49e'],
              [0.8, '#eeb97e'],
              [1, '#f5b7ae'],
            ],
          },
        },
        pointer: {
          length: '54%',
          width: 4,
          itemStyle: { color: '#fafdfc', shadowBlur: 10, shadowColor: 'rgba(250, 253, 252, 0.5)' },
        },
        axisTick: {
          distance: -11,
          length: 4,
          splitNumber: 2,
          lineStyle: { color: 'rgba(250, 253, 252, 0.18)', width: 1 },
        },
        splitLine: {
          distance: -13,
          length: 7,
          lineStyle: { color: 'rgba(250, 253, 252, 0.34)', width: 1 },
        },
        axisLabel: { show: false },
        detail: {
          offsetCenter: [0, '18%'],
          formatter: () => value.toFixed(1),
          color: '#fafdfc',
          fontSize: 26,
          fontWeight: 600,
          fontFamily: MONO,
        },
        title: {
          offsetCenter: [0, '56%'],
          color: COLORS.muted,
          fontSize: 9.5,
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
    <BaseChart :option="gaugeOption" height="176px" />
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

<style scoped>
.mwi-panel {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.mwi-legend {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 2px 2px 0;
}
.mwi-row {
  display: grid;
  grid-template-columns: 82px minmax(0, 1fr) 46px;
  align-items: center;
  gap: 9px;
}
.mwi-label {
  font-size: 10.5px;
  color: var(--muted);
}
.mwi-track {
  height: 5px;
  border-radius: 3px;
  background: rgba(250, 253, 252, 0.05);
  overflow: hidden;
}
.mwi-fill {
  display: block;
  height: 100%;
  border-radius: 3px;
  opacity: 0.85;
  transition: width 500ms cubic-bezier(0.2, 0.7, 0.2, 1);
}
.mwi-fill.base {
  background: rgba(186, 148, 148, 0.61);
}
.mwi-num {
  font-family: var(--mono);
  font-size: 10.5px;
  text-align: right;
}
.mwi-base {
  opacity: 0.75;
}
.mwi-note {
  margin-top: 10px;
  font-size: 9.5px;
  line-height: 1.6;
  color: var(--dim);
}
</style>
