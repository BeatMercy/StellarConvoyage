<script setup>
import { computed } from 'vue'

const props = defineProps({
  label: { type: String, required: true },
  modelValue: { type: Number, required: true },
  type: { type: String, default: 'percent' }, // percent | number | integer
  min: { type: Number, default: null },
  max: { type: Number, default: null },
  step: { type: Number, default: null },
  digits: { type: Number, default: 2 },
  suffix: { type: String, default: '' },
  hint: { type: String, default: '' },
  showRange: { type: Boolean, default: true },
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue'])

const display = computed({
  get: () => {
    if (!Number.isFinite(props.modelValue)) return 0
    if (props.type === 'percent') return Number((props.modelValue * 100).toFixed(props.digits))
    if (props.type === 'integer') return Math.round(props.modelValue)
    return Number(props.modelValue.toFixed(props.digits))
  },
  set: (value) => {
    if (value === '' || value === null || value === undefined) return
    const numeric = Number(value)
    if (!Number.isFinite(numeric)) return
    let bounded = numeric
    if (Number.isFinite(props.min)) bounded = Math.max(props.min, bounded)
    if (Number.isFinite(props.max)) bounded = Math.min(props.max, bounded)
    if (props.type === 'percent') emit('update:modelValue', Number((bounded / 100).toFixed(6)))
    else if (props.type === 'integer') emit('update:modelValue', Math.round(bounded))
    else emit('update:modelValue', Number(bounded.toFixed(6)))
  },
})

const rangeMin = computed(() => (Number.isFinite(props.min) ? props.min : 0))
const rangeMax = computed(() => (Number.isFinite(props.max) ? props.max : 100))
const rangeStep = computed(() => {
  if (Number.isFinite(props.step)) return props.step
  if (props.type === 'integer') return 1
  if (props.type === 'percent') return 0.1
  return 1
})
const inputStep = computed(() => {
  if (Number.isFinite(props.step)) return props.step
  if (props.type === 'integer') return 1
  return props.type === 'percent' ? 0.1 : 0.01
})
const displaySuffix = computed(() => {
  if (props.suffix) return props.suffix
  return props.type === 'percent' ? '%' : ''
})
</script>

<template>
  <div class="field">
    <div class="field-head">
      <span class="field-label">{{ label }}</span>
      <span class="field-value">
        <input
          v-model.lazy="display"
          class="field-input"
          type="number"
          :min="min ?? undefined"
          :max="max ?? undefined"
          :step="inputStep"
          :disabled="disabled"
        />
        <span v-if="displaySuffix" class="field-suffix">{{ displaySuffix }}</span>
      </span>
    </div>
    <input
      v-if="showRange"
      v-model.number="display"
      class="field-range"
      type="range"
      :min="rangeMin"
      :max="rangeMax"
      :step="rangeStep"
      :disabled="disabled"
    />
    <div v-if="hint" class="field-hint">{{ hint }}</div>
  </div>
</template>
