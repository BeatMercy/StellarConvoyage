<script setup>
/**
 * 页面背景 · 呼吸聚焦
 * ------------------------------------------------------------------
 * 用户在任意输入框里聚焦或敲字时，整个页面的背景亮起一次呼吸。
 * 图层固定在页面最底层（z-index: -1）：压在页面背景之上、所有内容之下，
 * 光晕从当前输入框所在的位置扩散开。
 * 日间 / 夜间两套配色由 CSS 变量切换，组件不关心主题。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

// 空值表示"还没有触发过"：初始不播动画，用户第一次输入时才起
const beat = ref('')
const focusX = ref(50)
const focusY = ref(64)
let lastBeat = 0

const EDITABLE = 'input, textarea, select, [contenteditable="true"], [contenteditable=""]'

function isEditable(target) {
  return target instanceof Element && target.matches(EDITABLE)
}

/** 记录聚焦位置：光晕从输入框所在处扩散 */
function markFocus(target) {
  if (!target || typeof target.getBoundingClientRect !== 'function') return
  const rect = target.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  focusX.value = Math.round(((rect.left + rect.width / 2) / window.innerWidth) * 100)
  focusY.value = Math.round(((rect.top + rect.height / 2) / window.innerHeight) * 100)
}

/**
 * 播放一次呼吸。
 * force=true 用于聚焦（必定触发）；连续敲字按 0.9s 间隔续一次，避免频闪。
 */
function pulse(target, force = false) {
  const now = performance.now()
  if (!force && now - lastBeat < 900) return
  lastBeat = now
  markFocus(target)
  // 两组关键帧名交替，动画才会重新起播
  beat.value = beat.value === 'b' ? 'a' : 'b'
}

function onFocusIn(event) {
  if (!isEditable(event.target)) return
  pulse(event.target, true)
}

function onInput(event) {
  if (!isEditable(event.target)) return
  pulse(event.target, false)
}

onMounted(() => {
  document.addEventListener('focusin', onFocusIn, true)
  document.addEventListener('input', onInput, true)
})

onBeforeUnmount(() => {
  document.removeEventListener('focusin', onFocusIn, true)
  document.removeEventListener('input', onInput, true)
})
</script>

<template>
  <flux-motion
    class="flux-breath"
    effect="pulse"
    css-only
    aria-hidden="true"
    :data-beat="beat"
    :style="{ '--flux-focus-x': focusX + '%', '--flux-focus-y': focusY + '%' }"
  ></flux-motion>
</template>
