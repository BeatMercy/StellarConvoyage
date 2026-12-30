<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import PanelCard from '../components/PanelCard.vue'

const { push } = useToast()
const router = useRouter()

const tasks = ref([])
const loading = ref(true)
const triggering = ref({})
let timer = null

const groups = computed(() => {
  const buckets = new Map()
  for (const task of tasks.value) {
    if (!buckets.has(task.group)) buckets.set(task.group, [])
    buckets.get(task.group).push(task)
  }
  return [...buckets.entries()].map(([name, items]) => ({ name, items }))
})

const anyRunning = computed(() => tasks.value.some((task) => task.running))

function lastText(task) {
  const run = task.lastRun
  if (!run) return '还没跑过'
  const when = String(run.created_at || '').replace('T', ' ').slice(0, 16)
  const summary = run.summary || {}
  const hits = summary.hits != null ? ` · 命中 ${summary.hits} 只` : ''
  const candidates = summary.candidates != null ? ` · 候选 ${summary.candidates} 只` : ''
  return `${when} · ${run.status || '—'}${candidates}${hits}`
}

async function load() {
  try {
    const payload = await api.get('/api/tasks')
    tasks.value = payload.tasks || []
  } catch (error) {
    push(error.message, 'error')
  } finally {
    loading.value = false
  }
}

async function trigger(task) {
  triggering.value = { ...triggering.value, [task.key]: true }
  try {
    await api.post('/api/tasks/run', { key: task.key }, null, 60000)
    push(`${task.label} 已开始执行`, 'success')
    await load()
  } catch (error) {
    push(error.message, 'error')
  } finally {
    triggering.value = { ...triggering.value, [task.key]: false }
  }
}

function openPool(task) {
  if (!task.groupKey) return
  router.push({ path: '/track', query: { group: task.groupKey } })
}

onMounted(async () => {
  await load()
  timer = setInterval(load, 4000)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<template>
  <div class="stack fade-in">
    <PanelCard title="任务管理" subtitle="后台会跑的任务集中在这里：自动任务看排期，手动任务一点就跑">
      <template #actions>
        <button class="btn btn-ghost btn-sm" :disabled="loading" @click="load">刷新</button>
      </template>

      <div v-if="loading" class="skeleton skeleton-block" style="height: 12rem"></div>

      <div v-else class="stack">
        <section v-for="group in groups" :key="group.name" class="tk-task-group">
          <h3>{{ group.name }}</h3>
          <div class="tk-task-grid">
            <article v-for="task in group.items" :key="task.key" class="tk-task">
              <header>
                <b>{{ task.label }}</b>
                <span class="chip" :class="task.auto ? 'teal' : 'amber'">{{ task.auto ? '自动' : '手动' }}</span>
              </header>
              <p class="text-xs text-muted">{{ task.description }}</p>
              <p class="text-xs mono dim">排期：{{ task.schedule }}</p>
              <p v-if="task.nextRunAt" class="text-xs dim">
                下次：{{ String(task.nextRunAt).replace('T', ' ') }}
              </p>
              <p class="text-xs" :class="task.running ? 'tk-up' : 'dim'">
                {{ task.running ? '执行中…' : lastText(task) }}
              </p>
              <p v-if="task.state?.error" class="text-xs tk-down">{{ task.state.error }}</p>
              <div class="tk-task-actions">
                <button
                  class="btn btn-primary btn-sm"
                  :disabled="task.running || triggering[task.key]"
                  @click="trigger(task)"
                >
                  {{ task.running || triggering[task.key] ? '执行中…' : '立即运行' }}
                </button>
                <button v-if="task.groupKey" class="btn btn-ghost btn-sm" @click="openPool(task)">
                  查看选股池
                </button>
              </div>
            </article>
          </div>
        </section>

        <p class="text-xs text-muted">
          选股结果会落到长期跟踪的动态分组里（DCBP 选股池 / 右侧趋势选股 / ROI 现金流选股 / 趋势买点选股），点「查看选股池」直接跳转分析。
        </p>
      </div>
    </PanelCard>
  </div>
</template>