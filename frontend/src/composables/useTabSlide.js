// Tab 内容平移方向：按选项顺序决定向左还是向右
import { ref, watch } from 'vue'

/**
 * @param {() => number} getIndex 当前选中项在选项序列中的下标
 * @returns {import('vue').Ref<string>} Transition 的 name
 */
export function useTabSlide(getIndex) {
  const name = ref('tab-slide-next')
  watch(getIndex, (to, from) => {
    if (to === from || to < 0 || from < 0) return
    name.value = to > from ? 'tab-slide-next' : 'tab-slide-prev'
  })
  return name
}
