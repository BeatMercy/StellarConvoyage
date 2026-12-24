<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({
  tips: { type: Array, default: () => [] },
  /** right：贴在触发器右侧（侧边栏用）；bottom：贴在触发器下方 */
  placement: { type: String, default: 'right' },
  interval: { type: Number, default: 3400 },
  label: { type: String, default: '盘前经验' },
  hint: { type: String, default: '点击进入案例详情' },
})

// 浮层尺寸随根字号缩放（与样式里的 21.25rem / 10.5rem 对应）
function rem(value) {
  const size = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16
  return value * size
}

const anchor = ref(null)
const open = ref(false)
const index = ref(0)
const style = ref({})

let rotateTimer = null
let hideTimer = null

const total = computed(() => props.tips.length)
const current = computed(() => props.tips[index.value] || '')

function place() {
  // 触发器可能是包一层的 .lc-anchor，取真正的内容元素量尺寸
  const el = anchor.value?.firstElementChild || anchor.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  const vw = window.innerWidth
  const vh = window.innerHeight
  const margin = 12
  const popWidth = rem(21.25)
  const popHeight = rem(10.5)
  const offset = rem(1)

  if (props.placement === 'right') {
    let left = rect.right + offset
    // 右侧放不下就翻到左侧
    if (left + popWidth > vw - margin) left = Math.max(margin, rect.left - popWidth - offset)
    const centerTop = rect.top + rect.height / 2
    const top = Math.min(
      Math.max(centerTop, popHeight / 2 + margin),
      Math.max(popHeight / 2 + margin, vh - popHeight / 2 - margin),
    )
    style.value = { top: `${top}px`, left: `${left}px`, transform: 'translateY(-50%)' }
    return
  }

  // bottom：下方放不下就翻到上方
  const below = rect.bottom + 10
  const top = below + popHeight > vh - margin ? Math.max(margin, rect.top - popHeight - 10) : below
  const left = Math.min(Math.max(margin, rect.left), Math.max(margin, vw - popWidth - margin))
  style.value = { top: `${top}px`, left: `${left}px` }
}

function startRotate() {
  if (rotateTimer || total.value < 2) return
  rotateTimer = setInterval(() => {
    index.value = (index.value + 1) % total.value
  }, props.interval)
}

function stopRotate() {
  if (!rotateTimer) return
  clearInterval(rotateTimer)
  rotateTimer = null
}

function show() {
  if (!total.value) return
  clearTimeout(hideTimer)
  place()
  open.value = true
  startRotate()
}

function hide() {
  clearTimeout(hideTimer)
  // 留一点缓冲，方便鼠标从触发器移到浮层上
  hideTimer = setTimeout(() => {
    open.value = false
    stopRotate()
  }, 140)
}

function keepOpen() {
  clearTimeout(hideTimer)
}

function jump(target) {
  index.value = target
  stopRotate()
  startRotate()
}

function onViewportChange() {
  if (open.value) place()
}

onMounted(() => {
  window.addEventListener('scroll', onViewportChange, true)
  window.addEventListener('resize', onViewportChange)
})

onBeforeUnmount(() => {
  stopRotate()
  clearTimeout(hideTimer)
  window.removeEventListener('scroll', onViewportChange, true)
  window.removeEventListener('resize', onViewportChange)
})
</script>

<template>
  <div
    ref="anchor"
    class="lc-anchor"
    @mouseenter="show"
    @mouseleave="hide"
    @focusin="show"
    @focusout="hide"
  >
    <slot />

    <Teleport to="body">
      <Transition name="lc-pop">
        <div
          v-if="open && total"
          class="lc-pop"
          :style="style"
          role="tooltip"
          @mouseenter="keepOpen"
          @mouseleave="hide"
        >
          <div class="lc-pop-head">
            <span class="lc-pop-kicker">
              <i class="lc-pop-dot"></i>
              {{ label }}
            </span>
            <span class="lc-pop-count mono">{{ index + 1 }} / {{ total }}</span>
          </div>

          <div class="lc-pop-body">
            <Transition name="lc-fade" mode="out-in">
              <p :key="index" class="lc-pop-text">{{ current }}</p>
            </Transition>
          </div>

          <div class="lc-pop-foot">
            <div class="lc-pop-dots">
              <button
                v-for="(tip, dotIndex) in tips"
                :key="dotIndex"
                type="button"
                class="lc-pop-pip"
                :class="{ active: dotIndex === index }"
                :aria-label="`第 ${dotIndex + 1} 条经验`"
                @click.stop.prevent="jump(dotIndex)"
              ></button>
            </div>
            <span class="lc-pop-hint">{{ hint }} →</span>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>
