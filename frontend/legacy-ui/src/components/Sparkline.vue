<script setup>
import { computed } from 'vue'

const props = defineProps({
  values: { type: Array, default: () => [] },
  color: { type: String, default: '#b0e2d4' },
  width: { type: Number, default: 72 },
  height: { type: Number, default: 24 },
})

let counter = 0
const uid = `spark-${Date.now()}-${(counter += 1)}-${Math.random().toString(36).slice(2, 7)}`

const points = computed(() => (props.values || []).filter((value) => Number.isFinite(value)))

const geometry = computed(() => {
  const values = points.value
  if (values.length < 2) return { line: '', area: '' }
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const pad = 2
  const coords = values.map((value, index) => {
    const x = (index / (values.length - 1)) * props.width
    const y = props.height - pad - ((value - min) / span) * (props.height - pad * 2)
    return [x, y]
  })
  const line = coords.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(2)},${y.toFixed(2)}`).join(' ')
  const area = `${line} L${props.width},${props.height} L0,${props.height} Z`
  return { line, area }
})
</script>

<template>
  <svg
    class="kpi-spark"
    :width="width"
    :height="height"
    :viewBox="`0 0 ${width} ${height}`"
    preserveAspectRatio="none"
    aria-hidden="true"
  >
    <defs>
      <linearGradient :id="uid" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" :stop-color="color" stop-opacity="0.28" />
        <stop offset="100%" :stop-color="color" stop-opacity="0" />
      </linearGradient>
    </defs>
    <path v-if="geometry.area" :d="geometry.area" :fill="`url(#${uid})`" />
    <path
      v-if="geometry.line"
      :d="geometry.line"
      fill="none"
      :stroke="color"
      stroke-width="1.4"
      stroke-linecap="round"
      stroke-linejoin="round"
      opacity="0.9"
    />
  </svg>
</template>
