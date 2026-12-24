<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { circleReveal } from '../directives/motion'

defineProps({
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  flush: { type: Boolean, default: false },
  tight: { type: Boolean, default: false },
  /** 是否允许聚焦放大（下钻） */
  focusable: { type: Boolean, default: true },
})

const slot = ref(null)
const panel = ref(null)
const focused = ref(false)
let origin = null

// 下钻：面板脱离文档流放大，从按钮位置以圆形揭示
async function focus(event) {
  if (focused.value) return
  const rect = event.currentTarget.getBoundingClientRect()
  origin = { clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2 }
  // 保留原高度占位，避免背后的网格塌陷
  slot.value.style.minHeight = `${slot.value.offsetHeight}px`
  focused.value = true
  document.body.classList.add('scroll-locked')
  await nextTick()
  await circleReveal(panel.value, origin)
}

async function collapse() {
  if (!focused.value) return
  await circleReveal(panel.value, origin, { reverse: true, duration: 380 })
  focused.value = false
  slot.value.style.minHeight = ''
  document.body.classList.remove('scroll-locked')
}

function onKeydown(event) {
  if (event.key === 'Escape' && focused.value) collapse()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.body.classList.remove('scroll-locked')
})
</script>

<template>
  <div ref="slot" class="panel-slot">
    <section ref="panel" class="panel" :class="{ 'is-focused': focused }">
      <header v-if="title || $slots.actions || $slots.titleExtra" class="panel-head">
        <div>
          <h2 class="panel-title">
            {{ title }}
            <slot name="titleExtra" />
          </h2>
          <p v-if="subtitle" class="panel-subtitle">{{ subtitle }}</p>
        </div>
        <div v-if="$slots.actions || focusable" class="panel-actions">
          <slot name="actions" />
          <button
            v-if="focusable"
            class="icon-btn panel-focus-btn"
            type="button"
            :title="focused ? '收起（Esc）' : '聚焦放大'"
            :aria-label="focused ? '收起' : '聚焦放大'"
            @click="focused ? collapse() : focus($event)"
          >
            <svg class="icon-expand" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7" />
            </svg>
            <svg class="icon-collapse" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
              <path d="M20 10h-6V4M14 10l7-7M4 14h6v6M10 14l-7 7" />
            </svg>
          </button>
        </div>
      </header>
      <div class="panel-body" :class="{ flush, tight }">
        <slot />
      </div>
      <footer v-if="$slots.footer" class="panel-foot">
        <slot name="footer" />
      </footer>
    </section>

    <Teleport to="body">
      <div v-if="focused" class="focus-scrim" @click="collapse"></div>
    </Teleport>
  </div>
</template>
