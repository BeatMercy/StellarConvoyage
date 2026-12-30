<script setup>
import { computed, onMounted, ref, watch } from 'vue'

import { api } from '../api/client'
import { useSnapshot } from '../composables/useSnapshot'
import { useSync } from '../composables/useSync'
import { useToast } from '../composables/useToast'
import { useTabSlide } from '../composables/useTabSlide'
import SlideTransition from '../components/SlideTransition.vue'
import { fmtNumber, fmtSigned } from '../utils/format'

import KpiCard from '../components/KpiCard.vue'
import PanelCard from '../components/PanelCard.vue'
import ScreenerPanel from '../components/ScreenerPanel.vue'
import SourceBadge from '../components/SourceBadge.vue'
import AmvKlineChart from '../components/charts/AmvKlineChart.vue'

const { push } = useToast()
const { state, refresh: refreshSnapshot } = useSnapshot()
const { state: syncState, triggerSeries } = useSync()

const origin = window.location.origin
const sources = ref([])
const source = ref('compass')
const items = ref([])
const loading = ref(false)
const range = ref('MAX')

const ranges = [
  { key: '3M', label: '3M', days: 90 },
  { key: '1Y', label: '1Y', days: 365 },
  { key: '3Y', label: '3Y', days: 1095 },
  { key: 'MAX', label: 'MAX', days: null },
]

// 数据源 / 区间 Tab 切换时，K 线按选项顺序左右平移
const viewIndex = computed(
  () =>
    Math.max(0, sources.value.findIndex((item) => item.id === source.value)) * 10 +
    ranges.findIndex((item) => item.key === range.value),
)
const viewTransition = useTabSlide(viewIndex)

const sourceMeta = computed(() => sources.value.find((item) => item.id === source.value) || null)
const latest = computed(() => items.value[items.value.length - 1] || null)
const previous = computed(() => (items.value.length > 1 ? items.value[items.value.length - 2] : null))

const filteredItems = computed(() => {
  if (!items.value.length || range.value === 'MAX') return items.value
  const option = ranges.find((item) => item.key === range.value)
  if (!option?.days) return items.value
  const lastDate = new Date(`${items.value[items.value.length - 1].date}T00:00:00`)
  const cutoff = new Date(lastDate.getTime() - option.days * 24 * 3600 * 1000)
  return items.value.filter((item) => new Date(`${item.date}T00:00:00`) >= cutoff)
})

const spark = computed(() => items.value.slice(-60).map((item) => item.close))

const stats = computed(() => {
  const last = latest.value
  if (!last) return null
  const values = items.value
  const change20 = values.length > 21 ? last.close - values[values.length - 21].close : null
  const change20Pct = values.length > 21 && values[values.length - 21].close
    ? (last.close / values[values.length - 21].close - 1) * 100
    : null
  const window60 = values.slice(-60)
  const high60 = Math.max(...window60.map((item) => item.close))
  const low60 = Math.min(...window60.map((item) => item.close))
  const position60 = high60 > low60 ? ((last.close - low60) / (high60 - low60)) * 100 : null
  const up = last.changePct == null ? true : last.changePct >= 0
  return {
    change20,
    change20Pct,
    high60,
    low60,
    position60,
    up,
    amplitude: last.amplitudePct,
  }
})

const tableItems = computed(() => items.value.slice(-30).reverse())

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    push('已复制到剪贴板', 'success')
  } catch {
    push('复制失败，请手动选择', 'error')
  }
}

async function loadSources() {
  const result = await api.get('/api/amv/sources')
  sources.value = (result.sources || []).filter((item) => item.count > 0)
  if (sources.value.length && !sources.value.some((item) => item.id === source.value)) {
    source.value = sources.value[0].id
  }
}

async function loadKline() {
  loading.value = true
  try {
    const result = await api.get('/api/amv/kline', { source: source.value })
    items.value = result.items || []
  } catch (error) {
    push(error.message, 'error')
    items.value = []
  } finally {
    loading.value = false
  }
}

async function syncAmv() {
  await triggerSeries(['AMV'], {
    label: '0AMV 同步',
    onDone: async (run) => {
      await refreshSnapshot(true)
      await loadSources()
      await loadKline()
      const detail = run?.detail || {}
      const skipped = (detail.skipped || []).find((item) => String(item).startsWith('0AMV'))
      if (skipped) {
        push(skipped + '（右侧选股已后台刷新）', 'info', 8000)
        return
      }
      const failed = (detail.errors || [])[0]
      const ok = run.status === 'success' || run.status === 'partial'
      if (failed) {
        push(failed, 'error', 8000)
        return
      }
      push(
        (run.message || (ok ? '0AMV 同步完成' : '0AMV 同步失败')) + '（右侧选股已在后台更新）',
        ok ? 'success' : 'error',
        6000,
      )
    },
  })
}

async function switchSource(id) {
  if (source.value === id) return
  source.value = id
  range.value = 'MAX'
  await loadKline()
}

onMounted(async () => {
  try {
    await loadSources()
    await loadKline()
  } catch (error) {
    push(error.message, 'error')
  }
})

watch(
  () => state.data?.sync?.lastRun?.id,
  (value, previous) => {
    if (value && value !== previous) {
      loadSources().then(loadKline)
    }
  },
)
</script>

<template>
  <div v-if="loading && !items.length" class="stack">
    <div class="kpi-grid stagger-mask">
      <div v-for="n in 5" :key="n" class="skeleton skeleton-kpi"></div>
    </div>
    <div class="skeleton skeleton-block" style="height: 32rem"></div>
  </div>

  <div v-else-if="!latest" class="panel">
    <div class="empty">
      <p>暂无 0AMV 数据，请先在数据中心检查 AMV / AMV_MODEL。</p>
    </div>
  </div>

  <div v-else class="stack fade-in">
    <div class="kpi-grid">
      <KpiCard
        label="0AMV 收盘"
        :value="fmtNumber(latest.close, 1)"
        unit="点"
        :badge="sourceMeta?.label || ''"
        :delta-text="`${fmtSigned(latest.change, 0)} / ${fmtSigned(latest.changePct, 2, '%')}`"
        :delta-value="latest.changePct"
        delta-candle
        :hint="latest.date"
        accent="series-6"
        :spark="spark"
      />
      <KpiCard
        label="当日涨跌幅"
        :value="latest.changePct == null ? '—' : `${latest.changePct >= 0 ? '+' : ''}${latest.changePct.toFixed(2)}%`"
        :delta-text="`${fmtSigned(latest.change, 0)} 点`"
        :delta-value="latest.changePct"
        delta-candle
        hint="收盘价相对前收"
        :accent="stats?.up ? 'candle-up' : 'candle-down'"
        :spark="spark"
      />
      <KpiCard
        label="日内振幅"
        :value="latest.amplitudePct == null ? '—' : `${latest.amplitudePct.toFixed(2)}%`"
        :delta-text="`${fmtNumber(latest.high, 1)} / ${fmtNumber(latest.low, 1)}`"
        hint="最高 / 最低相对前收"
        accent="series-5"
      />
      <KpiCard
        label="20 日涨幅"
        :value="stats?.change20Pct == null ? '—' : `${stats.change20Pct >= 0 ? '+' : ''}${stats.change20Pct.toFixed(2)}%`"
        :delta-text="`${fmtSigned(stats?.change20, 0)} 点`"
        :delta-value="stats?.change20Pct"
        delta-candle
        hint="20 个交易日"
        accent="series-4"
        :spark="spark"
      />
      <KpiCard
        label="60 日位置"
        :value="stats?.position60 == null ? '—' : `${stats.position60.toFixed(0)}%`"
        :delta-text="`${fmtNumber(stats?.low60, 0)} ~ ${fmtNumber(stats?.high60, 0)}`"
        hint="区间低位 → 高位"
        accent="series-2"
      />
    </div>

    <PanelCard
      title="0AMV 日 K 线"
      :subtitle="sourceMeta?.description || '活跃市值日线 · 含涨跌幅与日内振幅'"
    >
      <template #actions>
        <button class="btn btn-primary btn-sm" :disabled="syncState.running" @click="syncAmv">
          <span v-if="syncState.running" class="btn-spin"></span>{{ syncState.running ? '同步中…' : '同步 0AMV' }}
        </button>
        <div class="segmented">
          <button
            v-for="item in sources"
            :key="item.id"
            :class="{ active: source === item.id }"
            @click="switchSource(item.id)"
          >
            {{ item.label }}
          </button>
        </div>
        <div class="segmented">
          <button
            v-for="item in ranges"
            :key="item.key"
            :class="{ active: range === item.key }"
            @click="range = item.key"
          >
            {{ item.label }}
          </button>
        </div>
      </template>

      <SlideTransition :name="viewTransition" mode="out-in">
        <AmvKlineChart :key="`${source}-${range}`" :items="filteredItems" :loading="loading" height="32rem" />
      </SlideTransition>

      <template #footer>
        <span>
          {{ sourceMeta?.sourceLabel }} · {{ sourceMeta?.first }} ~ {{ sourceMeta?.last }} ·
          {{ sourceMeta?.count }} 个交易日
        </span>
        <span>日 K：开 / 高 / 低 / 收；下方为当日涨跌幅 · 滚轮缩放 · 拖拽平移</span>
      </template>
    </PanelCard>

    <PanelCard
      title="右侧选股"
      subtitle="每日随 0AMV 同步产出：短期趋势已上穿长期趋势，或差距 ≤ 1%"
    >
      <ScreenerPanel kind="right-side" />
    </PanelCard>

    <div class="grid-12">
      <div class="col-8">
        <PanelCard title="最近 30 个交易日" subtitle="0AMV 日 K 明细">
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>日期</th>
                  <th class="num">开盘</th>
                  <th class="num">最高</th>
                  <th class="num">最低</th>
                  <th class="num">收盘</th>
                  <th class="num">涨跌幅</th>
                  <th class="num">日内</th>
                  <th class="num">振幅</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in tableItems" :key="row.date">
                  <td class="mono">{{ row.date }}</td>
                  <td class="num">{{ fmtNumber(row.open, 1) }}</td>
                  <td class="num">{{ fmtNumber(row.high, 1) }}</td>
                  <td class="num">{{ fmtNumber(row.low, 1) }}</td>
                  <td class="num">{{ fmtNumber(row.close, 1) }}</td>
                  <td class="num" :class="row.changePct >= 0 ? 'tk-up' : 'tk-down'">
                    {{ fmtSigned(row.changePct, 2, '%') }}
                  </td>
                  <td class="num" :class="row.intradayPct >= 0 ? 'tk-up' : 'tk-down'">
                    {{ fmtSigned(row.intradayPct, 2, '%') }}
                  </td>
                  <td class="num">{{ row.amplitudePct == null ? '—' : `${row.amplitudePct.toFixed(2)}%` }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </PanelCard>
      </div>

      <div class="col-4">
        <PanelCard title="数据接口" subtitle="查询 · 导出 · SQLite 持久化">
          <div class="api-list">
            <div class="api-row">
              <span class="method">GET</span>
              <code>/api/amv/kline?source={{ source }}&amp;limit=30</code>
              <button class="btn btn-ghost btn-xs" @click="copy(`${origin}/api/amv/kline?source=${source}&limit=30`)">复制</button>
            </div>
            <div class="api-row">
              <span class="method">GET</span>
              <code>/api/amv/latest?source={{ source }}</code>
              <button class="btn btn-ghost btn-xs" @click="copy(`${origin}/api/amv/latest?source=${source}`)">复制</button>
            </div>
            <div class="api-row">
              <span class="method">GET</span>
              <code>/api/amv/export.csv?source={{ source }}</code>
              <a class="btn btn-ghost btn-xs" :href="`/api/amv/export.csv?source=${source}`">下载</a>
            </div>
          </div>
          <div class="api-note">
            <span class="badge" :class="source === 'model' ? 'eastmoney_all_a' : 'compass_screenshot'">
              <i class="badge-dot"></i>{{ sourceMeta?.sourceLabel }}
            </span>
            <p>OHLC 已持久化在本地 SQLite 的 <code>candles</code> 表，重启服务不会丢失；查询接口按日期返回开高低收、涨跌、涨跌幅和日内振幅。</p>
          </div>
          <div class="api-meta">
            <span>数据中</span><b>{{ sourceMeta?.sourceLabel }}</b>
            <span>覆盖</span><b>{{ sourceMeta?.first }} ~ {{ sourceMeta?.last }}</b>
            <span>观测</span><b>{{ sourceMeta?.count }} 条</b>
          </div>
        </PanelCard>
      </div>
    </div>
  </div>
</template>
