<script setup>
import * as echarts from 'echarts'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { COLORS } from '../utils/theme'
import { resetFlux, revealFlux } from '../vendor/flux-motion'

const props = defineProps({
  option: { type: Object, default: () => ({}) },
  // 增量补丁：合并进当前配置而不重建图表。
  // 缩放 / 拖拽这类高频更新走这里，避免重建导致 dataZoom 的拖拽状态丢失。
  patch: { type: Object, default: null },
  // CSS 高度，建议使用 rem 以随视口缩放
  height: { type: String, default: '18rem' },
  loading: { type: Boolean, default: false },
  // Flux Prism：加载时播放「等待」光场，数据就绪后播放完整「生成」揭示
  flux: { type: Boolean, default: false },
  fluxLabel: { type: String, default: '图表生成中' },
})

const emit = defineEmits(['datazoom'])

const el = ref(null)
const fluxEl = ref(null)
let chart = null
let observer = null
let fluxToken = 0
let settleTimer = 0

const hasData = computed(() => {
  const series = props.option?.series || []
  return series.some((item) => (Array.isArray(item.data) ? item.data.length : item.data) > 0)
})

function applyPatch() {
  if (!chart || !props.patch) return
  chart.setOption(props.patch, { lazyUpdate: false })
}

function render() {
  if (!chart) return
  chart.setOption(props.option || {}, { notMerge: true, lazyUpdate: false })
  applyPatch()
}

/* ============================================================
   Flux Prism 光场：等待 → 生成
   ============================================================ */
function fluxWait() {
  const target = fluxEl.value
  if (!target) return
  resetFlux(target)
  target.classList.remove('is-settled')
}

async function fluxReveal() {
  const target = fluxEl.value
  if (!target || !chart) return
  const token = ++fluxToken
  // 等 ECharts 画完这一帧再截图，否则拿到的是上一份数据
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  if (token !== fluxToken) return
  if (!hasData.value) {
    // 没有数据可揭示（例如标的还没有日线）：收起光场
    target.classList.add('is-settled')
    return
  }
  let url = ''
  try {
    url = chart.getDataURL({ pixelRatio: 2, backgroundColor: COLORS.surface })
  } catch (error) {
    url = ''
  }
  if (!url) {
    target.classList.add('is-settled')
    return
  }
  await revealFlux(target, url, props.fluxLabel)
  // 兜底：切后台 / 动画被暂停时收不到 flux-end，超过时限就先收起光场
  if (settleTimer) clearTimeout(settleTimer)
  settleTimer = setTimeout(() => {
    settleTimer = 0
    fluxEl.value?.classList.add('is-settled')
  }, 7000)
}

function onFluxEnd() {
  if (settleTimer) {
    clearTimeout(settleTimer)
    settleTimer = 0
  }
  fluxEl.value?.classList.add('is-settled')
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
  if (props.flux) {
    if (props.loading) fluxWait()
    else fluxReveal()
  }
})

watch(
  () => props.loading,
  (value) => {
    if (!props.flux) return
    if (value) fluxWait()
    else fluxReveal()
  },
)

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
  if (settleTimer) clearTimeout(settleTimer)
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
    <div v-if="loading && !flux" class="chart-loading">
      <span class="spinner"></span>
    </div>
    <flux-motion
      v-if="flux"
      ref="fluxEl"
      class="chart-flux"
      effect="wait"
      role="img"
      :aria-label="fluxLabel"
      @flux-end="onFluxEnd"
    ></flux-motion>
  </div>
</template>
