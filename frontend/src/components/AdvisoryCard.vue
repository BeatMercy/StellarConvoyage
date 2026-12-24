<script setup>
import { toneClass } from '../utils/format'

defineProps({
  advisory: { type: Object, required: true },
})
</script>

<template>
  <div class="advisory">
    <div class="stance">
      <span class="stance-badge" :class="toneClass(advisory.tone)">{{ advisory.stance }}</span>
      <span class="chip">风险预算 {{ advisory.riskBudget }}</span>
    </div>
    <p class="advisory-summary">{{ advisory.summary }}</p>
    <div>
      <div class="advisory-block-title">行动清单</div>
      <ul class="advisory-list">
        <li v-for="(item, index) in advisory.actions" :key="`action-${index}`">{{ item }}</li>
      </ul>
    </div>
    <div>
      <div class="advisory-block-title">监测预警</div>
      <ul class="advisory-list alerts">
        <li v-for="(item, index) in advisory.alerts" :key="`alert-${index}`">{{ item }}</li>
      </ul>
    </div>
  </div>
</template>
