import { reactive } from 'vue'
import { api } from '../api/client'

const state = reactive({
  data: null,
  loading: false,
  error: null,
  updatedAt: null,
})

let inflight = null

export function useSnapshot() {
  async function refresh(force = false) {
    if (inflight) return inflight
    if (state.data && !force) return state.data
    state.loading = true
    inflight = api
      .get('/api/market/snapshot')
      .then((data) => {
        state.data = data
        state.error = null
        state.updatedAt = new Date().toISOString()
        return data
      })
      .catch((error) => {
        state.error = error.message
        return null
      })
      .finally(() => {
        state.loading = false
        inflight = null
      })
    return inflight
  }

  return { state, refresh }
}
