<script setup>
defineProps({
  regime: { type: Object, required: true },
})
</script>

<template>
  <div class="regime-wrap">
    <div class="regime-matrix">
      <div></div>
      <div v-for="column in regime.columns" :key="column.direction" class="regime-head">
        {{ column.label }}
      </div>
      <template v-for="row in regime.matrix" :key="row.rateDirection">
        <div class="regime-axis">{{ row.rateLabel }}</div>
        <div
          v-for="cell in row.cells"
          :key="`${row.rateDirection}-${cell.earningsDirection}`"
          class="regime-cell"
          :class="[cell.active ? 'active' : '', cell.active ? `tone-${cell.tone}` : '']"
        >
          <span class="label">{{ cell.label }}</span>
          <span class="sev">S{{ cell.severity }}</span>
        </div>
      </template>
    </div>
    <div class="regime-summary">
      <div class="regime-headline">
        <span class="chip" :class="regime.severity >= 3 ? 'red' : regime.tone === 'opportunity' ? 'green' : 'teal'">
          S{{ regime.severity }} · {{ regime.label }}
        </span>
      </div>
      <p>{{ regime.headline }}</p>
      <div class="regime-meta">
        <span>10Y 20日 {{ regime.rateChangeBp >= 0 ? '+' : '' }}{{ regime.rateChangeBp.toFixed(1) }}bp</span>
        <span>盈利动量 {{ regime.earningsChange >= 0 ? '+' : '' }}{{ regime.earningsChange.toFixed(2) }}pp</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.regime-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.regime-summary p {
  margin: 7px 0 0;
  font-size: 11.5px;
  line-height: 1.65;
  color: var(--muted);
}
.regime-meta {
  margin-top: 8px;
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
  font-family: var(--mono);
  font-size: 9.5px;
  color: var(--dim);
}
</style>
