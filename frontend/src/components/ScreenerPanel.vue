<script setup>
import { computed, onMounted, ref, watch } from 'vue'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import { fmtNumber, fmtSigned } from '../utils/format'

const props = defineProps({
  kind: { type: String, default: 'right-side' },
  tabs: { type: Boolean, default: false },
})

const { push } = useToast()

const KINDS = [
  { key: 'right-side', label: '右侧趋势' },
  { key: 'roi', label: 'ROI 现金流' },
  { key: 'deep-buy', label: '趋势买点' },
  { key: 'dcbp', label: 'DCBP 底部反转' },
]

const kind = ref(props.kind)
const payload = ref(null)
const loading = ref(false)
const running = ref(false)
const tracked = ref(new Set())
const adding = ref('')
const schedule = ref(null)

const pad2 = (value) => String(value ?? 0).padStart(2, '0')

const rows = computed(() => payload.value?.results || [])
const runInfo = computed(() => payload.value?.run || null)
const summary = computed(() => runInfo.value?.summary || {})

const ruleText = computed(() => {
  const current = payload.value?.kind
  if (current === 'right-side') return '短期趋势已上穿长期趋势，或差距 ≤ 1%（即将上穿）'
  if (current === 'roi') return 'ROE ≥ 10%、ROIC > 0、经营现金流连续 3 个报告期为正'
  if (current === 'deep-buy') return '长期趋势仍在短期趋势之上，且近期出现买点信号'
  if (current === 'dcbp') return '中证500 + 中证1000 成分股中，今日收盘出现 DCBP 底部反转（动量 0 轴下方拐头 + 底背离）'
  return ''
})

const runMeta = computed(() => {
  const info = summary.value
  const parts = []
  if (runInfo.value?.as_of) parts.push({ label: '数据日期', value: runInfo.value.as_of })
  if (info.marketReturnPct != null) {
    parts.push({ label: '市场涨跌', value: fmtSigned(info.marketReturnPct, 2, '%') })
  }
  if (info.candidates != null) parts.push({ label: '候选池', value: info.candidates + ' 只' })
  if (info.hits != null) parts.push({ label: '命中', value: info.hits + ' 只' })
  if (runInfo.value?.created_at) {
    parts.push({ label: '运行时间', value: runInfo.value.created_at.replace('T', ' ').slice(0, 16) })
  }
  return parts
})

function metricsOf(row) {
  if (payload.value?.kind === 'roi') {
    return [
      { label: 'ROE', value: row.roe == null ? '—' : row.roe.toFixed(1) + '%' },
      { label: 'ROIC', value: row.roic == null ? '—' : row.roic.toFixed(1) + '%' },
      { label: '现金流', value: (row.cashflow_periods ?? 0) + ' 期为正' },
    ]
  }
  if (payload.value?.kind === 'deep-buy' || payload.value?.kind === 'dcbp') {
    return [
      { label: '短期趋势', value: fmtNumber(row.base, 2) },
      { label: '长期趋势', value: fmtNumber(row.trend, 2) },
      { label: 'J 值', value: fmtNumber(row.j, 2) },
    ]
  }
  return [
    { label: '短期趋势', value: fmtNumber(row.base, 2) },
    { label: '长期趋势', value: fmtNumber(row.trend, 2) },
    { label: '距长期趋势', value: row.distance_pct == null ? '—' : fmtSigned(row.distance_pct, 2, '%') },
  ]
}

function metricText(row) {
  return metricsOf(row)
    .map((item) => item.label + ' ' + item.value)
    .join(' · ')
}

function chipClass(tag) {
  if (tag.includes('底部反转') || tag.includes('底背离')) return 'chip green'
  if (tag.includes('未要求背离')) return 'chip amber'
  if (tag.includes('金叉') || tag.includes('市场向上')) return 'chip green'
  if (tag.includes('临界') || tag.includes('买点') || tag.includes('加仓')) return 'chip amber'
  if (tag.includes('未走强') || tag.includes('跌破')) return 'chip red'
  if (tag.includes('ROE') || tag.includes('ROIC')) return 'chip teal'
  return 'chip blue'
}

async function load(target = kind.value) {
  loading.value = true
  try {
    payload.value = await api.get('/api/screener/results', { kind: target, limit: 60 })
  } catch (error) {
    push(error.message, 'error')
    payload.value = null
  } finally {
    loading.value = false
  }
}

async function loadTracked() {
  try {
    const result = await api.get('/api/track/list')
    tracked.value = new Set((result.items || []).map((item) => item.code))
  } catch {
    tracked.value = new Set()
  }
}

async function run() {
  running.value = true
  try {
    // DCBP 要跑 1500 只成分股，首次要抓全量日线，给足时间
    const timeout = kind.value === 'dcbp' ? 900000 : 240000
    const result = await api.post('/api/screener/run', { kind: kind.value }, null, timeout)
    const hits = Object.values(result.results || {}).reduce((sum, list) => sum + list.length, 0)
    push('选股完成：候选 ' + result.candidates + ' 只，命中 ' + hits + ' 只', 'success')
    await load()
  } catch (error) {
    push(error.message, 'error')
  } finally {
    running.value = false
  }
}

async function addToTrack(row) {
  if (adding.value) return
  adding.value = row.code
  try {
    await api.post('/api/track/add', { code: row.code }, null, 120000)
    push((row.name || row.code) + ' 已加入长期跟踪', 'success')
    await loadTracked()
  } catch (error) {
    push(error.message, 'error')
  } finally {
    adding.value = ''
  }
}

function switchKind(next) {
  if (next === kind.value) return
  kind.value = next
  load()
}

watch(
  () => props.kind,
  (value) => {
    if (value && value !== kind.value) {
      kind.value = value
      load()
    }
  },
)

async function loadSchedule() {
  try {
    const result = await api.get('/api/screener/status')
    schedule.value = result.dcbpSchedule || null
  } catch {
    schedule.value = null
  }
}

onMounted(async () => {
  await load()
  await loadTracked()
  await loadSchedule()
})
</script>

<template>
  <div class="stack-sm">
    <div class="tk-groups">
      <template v-if="tabs">
        <button
          v-for="item in KINDS"
          :key="item.key"
          class="tk-group-chip"
          :class="{ active: kind === item.key }"
          @click="switchKind(item.key)"
        >
          {{ item.label }}
        </button>
      </template>
      <span class="tk-search-hint">{{ ruleText }}</span>
      <button class="btn btn-sm" :disabled="running" @click="run">
        <span v-if="running" class="btn-spin"></span>{{ running ? '选股中…' : '立即重跑' }}
      </button>
      <a class="btn btn-ghost btn-sm" :href="'/api/screener/export.csv?kind=' + kind">导出 CSV</a>
    </div>

    <div v-if="kind === 'dcbp' && schedule?.enabled" class="api-meta">
      <span>自动选股</span><b>工作日 {{ pad2(schedule.hour) }}:{{ pad2(schedule.minute) }}</b>
      <span>下次执行</span><b>{{ String(schedule.nextRunAt || '').replace('T', ' ') }}</b>
      <template v-if="schedule.lastRunDate">
        <span>上次自动</span><b>{{ schedule.lastRunDate }}</b>
      </template>
    </div>

    <div v-if="runMeta.length" class="api-meta">
      <template v-for="item in runMeta" :key="item.label">
        <span>{{ item.label }}</span><b>{{ item.value }}</b>
      </template>
    </div>

    <div v-if="loading && !rows.length" class="skeleton skeleton-block" style="height: 18rem"></div>

    <div v-else-if="!rows.length" class="empty">
      <p>
        {{ runInfo?.message || '还没有选股结果，点击「立即重跑」按固定规则筛一遍全市场。' }}
      </p>
    </div>

    <div v-else class="table-wrap">
      <table class="data-table tk-screener-table">
        <thead>
          <tr>
            <th>标的</th>
            <th class="num">收盘</th>
            <th class="num">涨跌幅</th>
            <th class="num">成交额</th>
            <th>关键指标</th>
            <th>信号</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.code">
            <td>
              <div class="mono">{{ row.code }}</div>
              <div class="cell-sub">{{ row.name }} · {{ row.board }}</div>
            </td>
            <td class="num">{{ fmtNumber(row.close, 2) }}</td>
            <td class="num" :class="row.change_pct >= 0 ? 'tk-up' : 'tk-down'">
              {{ fmtSigned(row.change_pct, 2, '%') }}
            </td>
            <td class="num">{{ row.amount == null ? '—' : fmtNumber(row.amount / 1e8, 1) + ' 亿' }}</td>
            <td>
              <div class="cell-sub">{{ metricText(row) }}</div>
            </td>
            <td>
              <div class="tk-group-chips">
                <span v-for="tag in row.tags || []" :key="tag" class="chip" :class="chipClass(tag)">
                  {{ tag }}
                </span>
              </div>
              <div class="cell-sub">{{ row.reason }}</div>
            </td>
            <td>
              <button
                v-if="!tracked.has(row.code)"
                class="btn btn-xs"
                :disabled="adding === row.code"
                @click="addToTrack(row)"
              >
                {{ adding === row.code ? '加入中…' : '加入跟踪' }}
              </button>
              <span v-else class="chip teal">已跟踪</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
