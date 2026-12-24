// 交易前必看：悬浮轮播用的经验短句，模块级缓存，整个应用只取一次。

import { ref } from 'vue'

import { api } from '../api/client'

const tips = ref([])
const loaded = ref(false)
let pending = null

function fetchOnce() {
  if (loaded.value || pending) return pending
  pending = api
    .get('/api/lessons')
    .then((payload) => {
      tips.value = Array.isArray(payload?.tips) ? payload.tips : []
      loaded.value = true
    })
    .catch(() => {
      // 悬浮提示属于锦上添花，接口失败就静默降级为不展示
      loaded.value = true
    })
    .finally(() => {
      pending = null
    })
  return pending
}

export function useLessonsTips() {
  return { tips, loaded, ensureTips: fetchOnce }
}
