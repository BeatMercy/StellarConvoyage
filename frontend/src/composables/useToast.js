import { reactive } from 'vue'

const toasts = reactive([])
let seq = 0

export function useToast() {
  function push(message, type = 'info', ttl = 4200) {
    const id = ++seq
    toasts.push({ id, message, type })
    window.setTimeout(() => {
      const index = toasts.findIndex((item) => item.id === id)
      if (index >= 0) toasts.splice(index, 1)
    }, ttl)
  }
  function dismiss(id) {
    const index = toasts.findIndex((item) => item.id === id)
    if (index >= 0) toasts.splice(index, 1)
  }
  return { toasts, push, dismiss }
}
