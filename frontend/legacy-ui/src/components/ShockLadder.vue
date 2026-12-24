<script setup>
import { computed } from 'vue'
import { fmtNumber, fmtPct, fmtSigned } from '../utils/format'

const props = defineProps({
  ladder: { type: Array, default: () => [] },
})

const maxAbs = computed(() => {
  const values = props.ladder.map((row) => Math.abs(row.changePct || 0))
  return Math.max(...values, 0.001)
})

function shockLabel(bp) {
  if (bp === 0) return '基准'
  return `${bp > 0 ? '+' : ''}${bp}bp`
}

function barWidth(row) {
  return `${(Math.abs(row.changePct || 0) / maxAbs.value) * 100}%`
}
</script>

<template>
  <div class="table-wrap">
    <table class="data-table shock-table">
      <thead>
        <tr>
          <th>利率冲击</th>
          <th class="num">对应利率</th>
          <th class="num">估值</th>
          <th class="num">估值变化</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in ladder" :key="row.shockBp" :class="{ highlight: row.shockBp === 0 }">
          <td>
            <span class="mono" :class="row.shockBp > 0 ? 'negative' : row.shockBp < 0 ? 'positive' : 'accent'">
              {{ shockLabel(row.shockBp) }}
            </span>
          </td>
          <td class="num">{{ fmtPct(row.rate, 2) }}</td>
          <td class="num">{{ fmtNumber(row.value, 0) }}</td>
          <td class="num">
            <span :class="row.changePct >= 0 ? 'positive' : 'negative'">{{ fmtSigned(row.changePct, 2, '%') }}</span>
            <div class="shock-track">
              <span
                class="shock-fill"
                :class="row.changePct >= 0 ? 'positive-bg' : 'negative-bg'"
                :style="{ width: barWidth(row) }"
              ></span>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.shock-table td {
  padding-top: 8px;
  padding-bottom: 8px;
}
.shock-track {
  margin-top: 4px;
  height: 2px;
  border-radius: 2px;
  background: rgba(250, 253, 252, 0.05);
  overflow: hidden;
}
.shock-fill {
  display: block;
  height: 100%;
  border-radius: 2px;
  opacity: 0.75;
}
.positive-bg {
  background: var(--green);
}
.negative-bg {
  background: var(--red);
}
</style>
