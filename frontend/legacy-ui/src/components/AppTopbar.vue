<script setup>
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useSnapshot } from '../composables/useSnapshot'
import { useSync } from '../composables/useSync'
import { fmtDate, timeAgo } from '../utils/format'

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
</script>

<template>
  <header class="topbar">
    <div class="topbar-titles">
      <h1 class="topbar-title">
        {{ title }}
        <span v-if="snapshot" class="chip" :class="snapshot.dataMode === 'live' ? 'green' : 'amber'">
          <i class="live-dot"></i>
          {{ snapshot.dataModeLabel }}
        </span>
      </h1>
      <p class="topbar-sub">{{ subtitle }}</p>
    </div>

    <div class="topbar-actions">
      <span v-if="snapshot?.asOf" class="topbar-date">数据截至 {{ fmtDate(snapshot.asOf, true) }}</span>
      <span class="chip" :title="`最近同步：${lastSyncText}`">
        <span class="dim">同步</span>
        <span class="mono">{{ lastSyncText }}</span>
      </span>
      <button class="btn" :disabled="state.loading" title="刷新行情与信号" @click="onRefresh">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="M20 11a8 8 0 1 0-2.3 6.3" />
          <path d="M20 4v7h-7" />
        </svg>
        刷新
      </button>
      <button class="btn btn-primary" :disabled="syncBusy" @click="onSync">
        <span v-if="syncBusy" class="btn-spin"></span>
        <svg v-else width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 3v12" />
          <path d="m7 10 5 5 5-5" />
          <path d="M4 20h16" />
        </svg>
        {{ syncBusy ? '同步中…' : '同步数据' }}
      </button>
    </div>
  </header>
</template>
