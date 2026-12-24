<script setup>
import * as echarts from 'echarts'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  option: { type: Object, default: () => ({}) },
  // 增量补丁：合并进当前配置而不重建图表。
  // 缩放 / 拖拽这类高频更新走这里，避免重建导致 dataZoom 的拖拽状态丢失。
  patch: { type: Object, default: null },
  // CSS 高度，建议使用 rem 以随视口缩放
  height: { type: String, default: '18rem' },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['datazoom'])

const el = ref(null)
let chart = null
let observer = null

function applyPatch() {
  if (!chart || !props.patch) return
  chart.setOption(props.patch, { lazyUpdate: false })
}

function render() {
  if (!chart) return
  chart.setOption(props.option || {}, { notMerge: true, lazyUpdate: false })
  applyPatch()
}

onMounted(() => {
  if (!el.value) return
  chart = echarts.init(el.value, null, { renderer: 'canvas' })
  render()
  chart.on('datazoom', (event) => emit('datazoom', event))
  observer = new ResizeObserver(() => {
    if (chart) chart.resize()
  })
  observer.observe(el.value)
})

watch(
  () => props.option,
  () => render(),
  { deep: true },
)

watch(
  () => props.patch,
  () => applyPatch(),
  { deep: true },
)

onBeforeUnmount(() => {
  if (observer) observer.disconnect()
  if (chart) {
    chart.dispose()
    chart = null
  }
})
</script>

<template>
  <div class="chart-shell" :style="{ height }">
    <div ref="el" class="chart-canvas"></div>
    <div v-if="loading" class="chart-loading">
      <span class="spinner"></span>
    </div>
  </div>
</template>
