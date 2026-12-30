import { reactive } from 'vue'
import { api } from '../api/client'
import { useSnapshot } from './useSnapshot'
import { useToast } from './useToast'

const state = reactive({
  running: false,
  progress: 0,
  message: '',
  lastRun: null,
  loaded: false,
})

let timer = null
let token = 0
let doneHandler = null

function apply(status) {
  state.running = Boolean(status?.running)
  state.progress = status?.progress ?? 0
  state.message = status?.message ?? ''
  state.lastRun = status?.lastRun ?? state.lastRun
  state.loaded = true
}

export function useSync() {
  const { refresh } = useSnapshot()
  const { push } = useToast()

  async function poll(current) {
    if (current !== token) return
    try {
      const status = await api.get('/api/system/sync/status')
      if (current !== token) return
      const wasRunning = state.running
      apply(status)
      if (status.running) {
        timer = window.setTimeout(() => poll(current), 1300)
        return
      }
      timer = null
      if (wasRunning && status.lastRun) {
        const run = status.lastRun
        const ok = run.status === 'success' || run.status === 'partial'
        const handler = doneHandler
        doneHandler = null
        if (handler) {
          // 页面自己接管提示（例如 0AMV：区分「已更新」「盘中跳过」）
          await handler(run)
        } else {
          push(run.message || (ok ? '数据同步完成' : '数据同步失败'), ok ? 'success' : 'error', 6000)
          await refresh(true)
        }
      }
    } catch (error) {
      timer = null
    }
  }

  async function trigger() {
    if (state.running) return
    try {
      await api.post('/api/system/sync', {})
      state.running = true
      state.message = '同步任务已启动，正在连接数据源…'
      push('已启动数据同步：FRED → 财政部 → 纽约联储', 'info')
      token += 1
      timer = window.setTimeout(() => poll(token), 800)
    } catch (error) {
      push(error.message, 'error')
    }
  }

  async function triggerSeries(seriesIds, options = {}) {
    if (state.running) return
    const label = options.label || '数据同步'
    doneHandler = options.onDone || null
    try {
      await api.post('/api/system/sync', { series: seriesIds, trigger: 'manual' })
      state.running = true
      state.message = '同步任务已启动，正在连接数据源…'
      push(label + '已启动', 'info')
      token += 1
      timer = window.setTimeout(() => poll(token), 800)
    } catch (error) {
      doneHandler = null
      push(error.message, 'error')
    }
  }

  async function refreshStatus() {
    try {
      const status = await api.get('/api/system/sync/status')
      apply(status)
      if (status.running) {
        token += 1
        poll(token)
      }
    } catch (error) {
      /* 顶栏静默失败，由页面主请求提示 */
    }
  }

  return { state, trigger, triggerSeries, refreshStatus }
}
