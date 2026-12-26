<script setup>
import { computed } from 'vue'

import BaseChart from '../BaseChart.vue'
import { buildIntradayOption } from '../../utils/intradayChartOption'

const props = defineProps({
  bars: { type: Array, default: () => [] },
  result: { type: Object, default: null },
  // 重播进度：只画到该下标（含）
  cursor: { type: Number, default: 0 },
  preClose: { type: Number, default: 0 },
  height: { type: String, default: '33rem' },
  loading: { type: Boolean, default: false },
})

const option = computed(() =>
  buildIntradayOption({
    bars: props.bars,
    result: props.result,
    cursor: props.cursor,
    preClose: props.preClose,
  }),
)
</script>

<template>
  <BaseChart :option="option" :height="height" :loading="loading" />
</template>
