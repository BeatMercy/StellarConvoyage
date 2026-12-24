<script setup>
import { computed } from 'vue'
import { fmtBp } from '../utils/format'

const props = defineProps({
  items: { type: Array, default: () => [] },
  spread: { type: Object, default: null },
})

const maxValue = computed(() => {
  const values = props.items.map((item) => item.value || 0)
  return Math.max(6.5, ...values) * 1.08
})
</script>

<template>
  <div class="term-wrap">
    <div class="term-list">
      <div v-for="item in items" :key="item.id" class="term-row">
        <span class="term-name">{{ item.label }}</span>
        <div class="term-bar">
          <div
            class="term-fill"
            :style="{ width: `${Math.min(100, ((item.value || 0) / maxValue) * 100)}%`, background: item.color }"
          ></div>
        </div>
        <div>
          <div class="term-value">{{ item.value?.toFixed(2) }}%</div>
          <div class="term-delta">{{ item.change20d == null ? '—' : fmtBp(item.change20d * 100) }}</div>
        </div>
      </div>
    </div>
    <div v-if="spread" class="term-spread">
      <span class="dim">10Y − 2Y</span>
      <span class="mono" :class="spread.inverted ? 'negative' : 'positive'">
        {{ spread.value >= 0 ? '+' : '' }}{{ spread.value.toFixed(2) }}%
      </span>
      <span v-if="spread.inverted" class="chip red">曲线倒挂</span>
    </div>
  </div>
</template>

<style scoped>
.term-spread {
  margin-top: 14px;
  padding-top: 10px;
  border-top: 1px dashed rgba(186, 148, 148, 0.18);
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 10.5px;
}
</style>
