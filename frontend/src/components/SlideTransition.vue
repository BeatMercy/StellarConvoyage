<script setup>
import { computed } from 'vue'
import { fadeEnter, fadeLeave, pageEnter, pageLeave, tabEnter, tabLeave } from '../directives/motion'

const props = defineProps({
  // page-slide-next | page-slide-prev | page-fade | tab-slide-next | tab-slide-prev
  name: { type: String, default: 'tab-slide-next' },
  // 路由用默认（进出场重叠），页内 Tab 用 out-in
  mode: { type: String, default: undefined },
})

const isPage = computed(() => props.name.startsWith('page-'))
const isFade = computed(() => props.name === 'page-fade')
const direction = computed(() => (props.name.endsWith('prev') ? -1 : 1))

function onEnter(el, done) {
  if (isFade.value) fadeEnter(el, done)
  else if (isPage.value) pageEnter(el, direction.value, done)
  else tabEnter(el, direction.value, done)
}

function onLeave(el, done) {
  if (isFade.value) fadeLeave(el, done)
  else if (isPage.value) pageLeave(el, direction.value, done)
  else tabLeave(el, direction.value, done)
}
</script>

<template>
  <Transition :name="name" :mode="mode" :css="false" @enter="onEnter" @leave="onLeave">
    <slot />
  </Transition>
</template>
