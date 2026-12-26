<script setup>
/**
 * 页面底部 · 呼吸聚焦
 * ------------------------------------------------------------------
 * 用户在任意输入框里聚焦或敲字时，页面底边亮起一次呼吸。
 * 频次：聚焦必触发一次；连续敲字按 0.9s 间隔续一次，避免频闪。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

// 空值表示"还没有触发过"：初始不播动画，用户第一次输入时才起
const beat = ref('')
let lastBeat = 0

const EDITABLE = 'input, textarea, select, [contenteditable="true"], [contenteditable=""]'

function pulse(force = false) {
  const now = performance.now()
  if (!force && now - lastBeat < 900) return
  lastBeat = now
  // 两组关键帧名交替，动画才会重新起播
  beat.value = beat.value === 'b' ? 'a' : 'b'
}

function isEditable(target) {
  return target instanceof Element && target.matches(EDITABLE)
}

function onFocusIn(event) {
  if (!isEditable(event.target)) return
  pulse(true)
}

function onInput(event) {
  if (!isEditable(event.target)) return
  pulse(false)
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
  ></flux-motion>
</template>
