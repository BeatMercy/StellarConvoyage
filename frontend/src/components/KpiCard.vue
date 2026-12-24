<script setup>
import { computed } from 'vue'
import Sparkline from './Sparkline.vue'
import { signClass } from '../utils/format'

const props = defineProps({
  label: { type: String, required: true },
  value: { type: [String, Number], default: '—' },
  unit: { type: String, default: '' },
  badge: { type: String, default: '' },
  deltaText: { type: String, default: '' },
  deltaValue: { type: Number, default: null },
  deltaInvert: { type: Boolean, default: false },
  // 价格涨跌语义：走 K 线的红涨绿跌，而不是指标的好坏配色
  deltaCandle: { type: Boolean, default: false },
  hint: { type: String, default: '' },
  // 主题色令牌名，如 series-1 / zone-4 / primary
  accent: { type: String, default: 'primary' },
  spark: { type: Array, default: () => [] },
})

const accentVar = computed(() => `var(--${props.accent})`)

const deltaClass = computed(() => {
  if (props.deltaCandle) {
    if (typeof props.deltaValue !== 'number' || !Number.isFinite(props.deltaValue)) return 'muted'
    if (props.deltaValue === 0) return 'muted'
    return props.deltaValue > 0 ? 'tk-up' : 'tk-down'
  }
  return signClass(props.deltaValue, props.deltaInvert)
})
</script>

<template>
  <div class="kpi" :style="{ '--accent': accentVar }">
    <div class="kpi-top">
      <span class="kpi-label">{{ label }}</span>
      <span v-if="badge" class="kpi-badge">{{ badge }}</span>
    </div>
    <div class="kpi-value">
      {{ value }}
      <span v-if="unit" class="kpi-unit">{{ unit }}</span>
    </div>
    <div class="kpi-foot">
      <div>
        <div class="kpi-delta" :class="deltaClass">{{ deltaText || '—' }}</div>
        <div v-if="hint" class="kpi-hint">{{ hint }}</div>
      </div>
      <Sparkline v-if="spark.length > 1" :values="spark" :color="accentVar" :width="88" :height="30" />
    </div>
  </div>
</template>
