<script setup>
defineProps({
  label: { type: String, required: true },
  value: { type: [String, Number], default: '—' },
  unit: { type: String, default: '' },
  sub: { type: String, default: '' },
  tone: { type: String, default: '' },
})
</script>

<template>
  <div class="mini-metric">
    <div class="label">{{ label }}</div>
    <div class="value" :class="tone">
      {{ value }}<span v-if="unit" class="unit">{{ unit }}</span>
    </div>
    <div v-if="sub" class="sub">{{ sub }}</div>
  </div>
</template>

<style scoped>
.unit {
  margin-left: 3px;
  font-size: 11px;
  color: var(--muted);
  font-weight: 400;
}
</style>
