<script setup>
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useSnapshot } from '../composables/useSnapshot'
import { useSync } from '../composables/useSync'
import { fmtDate, timeAgo } from '../utils/format'
import { titleEnter, titleLeave } from '../directives/motion'

const emit = defineEmits(['menu', 'theme'])

const route = useRoute()
const { state, refresh } = useSnapshot()
const { state: syncState, trigger, refreshStatus } = useSync()

onMounted(() => {
  if (!state.data) refresh()
  refreshStatus()
})

const title = computed(() => route.meta.title || '估值大盘')
const subtitle = computed(() => route.meta.subtitle || '')
const snapshot = computed(() => state.data)
const syncBusy = computed(() => syncState.running)
const lastSyncText = computed(() => {
  const last = syncState.lastRun?.finishedAt || snapshot.value?.sync?.lastSyncAt
  return last ? timeAgo(last) : '尚未同步'
})

async function onRefresh() {
  await refresh(true)
  refreshStatus()
}

function onSync() {
  trigger()
}

// 主题切换的圆形揭示以按钮中心为圆心
function onTheme(event) {
  const rect = event.currentTarget.getBoundingClientRect()
  emit('theme', { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 })
}
</script>

<template>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="topbar-titles">
        <button class="icon-btn menu-btn" type="button" aria-label="打开导航" @click="emit('menu')">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="M4 6h16M4 12h16M4 18h16" />
          </svg>
        </button>
        <div class="topbar-heading">
          <Transition :css="false" mode="out-in" @enter="titleEnter" @leave="titleLeave">
            <h1 :key="route.path" class="topbar-title">
              {{ title }}
              <span v-if="snapshot" class="chip" :class="snapshot.dataMode === 'live' ? 'green' : 'amber'">
                <i class="live-dot"></i>
                {{ snapshot.dataModeLabel }}
              </span>
            </h1>
          </Transition>
          <Transition :css="false" mode="out-in" @enter="titleEnter" @leave="titleLeave">
            <p :key="route.path" class="topbar-sub">{{ subtitle }}</p>
          </Transition>
        </div>
      </div>

      <div class="topbar-actions">
        <span v-if="snapshot?.asOf" class="topbar-date">数据截至 {{ fmtDate(snapshot.asOf, true) }}</span>
        <span class="chip" :title="`最近同步：${lastSyncText}`">
          <span class="dim">同步</span>
          <span class="mono">{{ lastSyncText }}</span>
        </span>
        <button class="btn btn-tonal" :disabled="state.loading" title="刷新行情与信号" @click="onRefresh">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="M20 11a8 8 0 1 0-2.3 6.3" />
            <path d="M20 4v7h-7" />
          </svg>
          <span>刷新</span>
        </button>
        <button class="btn btn-primary" :disabled="syncBusy" @click="onSync">
          <span v-if="syncBusy" class="btn-spin"></span>
          <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 3v12" />
            <path d="m7 10 5 5 5-5" />
            <path d="M4 20h16" />
          </svg>
          <span>{{ syncBusy ? '同步中…' : '同步数据' }}</span>
        </button>
        <button
          class="icon-btn theme-toggle"
          type="button"
          aria-label="切换日 / 夜间模式"
          title="切换日 / 夜间模式"
          @click="onTheme"
        >
          <svg class="icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z" />
          </svg>
          <svg class="icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M6.3 17.7l-1.4 1.4M19.1 4.9l-1.4 1.4" />
          </svg>
        </button>
      </div>
    </div>
  </header>
</template>
