<script setup>
import { fmtCompact, fmtNumber, fmtPct } from '../utils/format'

defineProps({
  timeline: { type: Array, default: () => [] },
  summary: { type: Object, default: () => ({}) },
})
</script>

<template>
  <div class="table-wrap dcf-wrap">
    <table class="data-table">
      <thead>
        <tr>
          <th>年度</th>
          <th class="num">增长率</th>
          <th class="num">自由现金流</th>
          <th class="num">贴现率</th>
          <th class="num">折现因子</th>
          <th class="num">现值</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in timeline" :key="row.year">
          <td class="cell-main mono">Y{{ row.year }}</td>
          <td class="num" :class="row.growth >= 0 ? 'positive' : 'negative'">{{ fmtPct(row.growth, 1) }}</td>
          <td class="num">{{ fmtNumber(row.cashFlow, 2) }}</td>
          <td class="num">{{ fmtPct(row.discountRate, 2) }}</td>
          <td class="num dim">{{ row.discountFactor.toFixed(3) }}</td>
          <td class="num">{{ fmtNumber(row.presentValue, 2) }}</td>
        </tr>
      </tbody>
    </table>
    <div class="dcf-summary">
      <div><span class="dim">显式期现值</span><span class="mono">{{ fmtCompact(summary.pvExplicit) }}</span></div>
      <div><span class="dim">终端价值</span><span class="mono">{{ fmtCompact(summary.terminalValue) }}</span></div>
      <div><span class="dim">终端现值</span><span class="mono">{{ fmtCompact(summary.terminalPv) }}</span></div>
      <div><span class="dim">内在价值</span><span class="mono accent">{{ fmtCompact(summary.value) }}</span></div>
    </div>
  </div>
</template>

<style scoped>
.dcf-wrap {
  max-height: 420px;
}
.dcf-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 12px 12px 4px;
  border-top: 1px solid rgba(186, 148, 148, 0.14);
}
.dcf-summary > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 10px;
}
.dcf-summary .mono {
  font-size: 12px;
  color: var(--text);
}
@media (max-width: 760px) {
  .dcf-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
