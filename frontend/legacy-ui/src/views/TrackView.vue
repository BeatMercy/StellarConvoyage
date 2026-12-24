<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import { useLessonsTips } from '../composables/useLessonsTips'
import { fmtNumber, fmtSigned } from '../utils/format'

import KpiCard from '../components/KpiCard.vue'
import LessonsTipsCarousel from '../components/LessonsTipsCarousel.vue'
import PanelCard from '../components/PanelCard.vue'
import TrackKlineChart from '../components/charts/TrackKlineChart.vue'

const { tips, ensureTips } = useLessonsTips()

const { push } = useToast()
const route = useRoute()
const router = useRouter()

const items = ref([])
const groups = ref([])
const ungrouped = ref(0)
const summary = ref({})
const selected = ref('')
const detail = ref(null)
const loading = ref(true)
const detailLoading = ref(false)
const refreshing = ref(false)
const saving = ref(false)
const adding = ref(false)
const drafting = ref(false)
const addCode = ref('')
const activeGroup = ref('all')
const showGroupManager = ref(false)
const groupDrafts = ref([])
const newGroupName = ref('')

const todayText = new Date().toLocaleDateString('sv-SE')
const statusOptions = [
  { value: 'watch', label: '观察中' },
  { value: 'hold', label: '持有中' },
  { value: 'closed', label: '已了结' },
]
const actionOptions = ['买入', '加仓', '减仓', '清仓', '观察', '备注']
const actionClass = {
  买入: 'buy',
  加仓: 'add',
  减仓: 'reduce',
  清仓: 'exit',
  观察: 'watch',
  备注: 'note',
}
const symbols = { CNY: '¥', HKD: 'HK$' }

const planForm = reactive({
  buy_low: '',
  buy_high: '',
  add_price: '',
  target1: '',
  target2: '',
  stop_price: '',
  plan_position: '',
  position_pct: '',
  cost: '',
  status: 'watch',
  group_id: '',
  thesis: '',
})

const eventForm = reactive({
  date: todayText,
  action: '观察',
  price: '',
  shares: '',
  note: '',
})

const latest = computed(() => detail.value?.latest || null)
const advice = computed(() => detail.value?.advice || null)
const currency = computed(() => symbols[detail.value?.item?.currency || 'CNY'])
const sourceLabel = computed(() => {
  const source = detail.value?.meta?.source
  return { eastmoney: '东财日线', tencent: '腾讯日线', demo: '演示日线' }[source] || '日线'
})
const avgPosition = computed(() => {
  const held = items.value.filter((item) => (item.plan?.positionPct || 0) > 0)
  if (!held.length) return null
  return held.reduce((sum, item) => sum + (item.plan.positionPct || 0), 0) / held.length
})
const filteredItems = computed(() => {
  if (activeGroup.value === 'all') return items.value
  if (activeGroup.value === 'none') return items.value.filter((item) => !item.group)
  return items.value.filter((item) => item.group && item.group.id === activeGroup.value)
})
const jLabel = computed(() => {
  const j = latest.value?.j
  if (j === null || j === undefined) return '—'
  if (j < 0) return '超跌'
  if (j < 20) return '偏低'
  if (j < 80) return '中性'
  if (j < 100) return '偏高'
  return '超买'
})

function money(value) {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  return Number.isFinite(numeric) ? fmtNumber(numeric, 2) : '—'
}

function planRange(item) {
  const plan = item.plan || {}
  if (!plan.buyLow && !plan.buyHigh) return '未设置'
  return `${money(plan.buyLow)} ~ ${money(plan.buyHigh)}`
}

function distanceText(item) {
  const plan = item.plan || {}
  const price = item.latest?.close
  if (!plan.buyHigh || !price) return '—'
  if (plan.buyLow && price < plan.buyLow) return '低于区'
  if (price <= plan.buyHigh) return '区内'
  return `+${(((price - plan.buyHigh) / plan.buyHigh) * 100).toFixed(1)}%`
}

function distanceClass(item) {
  const text = distanceText(item)
  if (text === '区内') return 'positive'
  if (text === '低于区') return 'negative'
  return 'muted'
}

function statusLabel(value) {
  const option = statusOptions.find((item) => item.value === value)
  return option ? option.label : value
}

function applyList(payload) {
  items.value = payload.items || []
  groups.value = payload.groups || []
  ungrouped.value = payload.ungrouped || 0
  summary.value = payload.summary || {}
  if (
    activeGroup.value !== 'all' &&
    activeGroup.value !== 'none' &&
    !groups.value.some((group) => group.id === activeGroup.value)
  ) {
    activeGroup.value = 'all'
  }
  if (!items.value.some((item) => item.code === selected.value)) {
    selected.value = items.value[0]?.code || ''
  }
}

function syncDrafts(list) {
  groupDrafts.value = (list || groups.value).map((group) => ({
    id: group.id,
    name: group.name,
    original: group.name,
  }))
}

function toggleGroups() {
  showGroupManager.value = !showGroupManager.value
  if (showGroupManager.value) syncDrafts()
}

async function createGroup() {
  const name = newGroupName.value.trim()
  if (!name) return
  try {
    const result = await api.post('/api/track/group/save', { name })
    applyList(result.list)
    syncDrafts(result.list.groups)
    newGroupName.value = ''
    push('分组已创建', 'success')
  } catch (error) {
    push(error.message, 'error')
  }
}

async function renameGroup(draft) {
  const name = draft.name.trim()
  if (!name || name === draft.original) return
  try {
    const result = await api.post('/api/track/group/save', { id: draft.id, name })
    applyList(result.list)
    syncDrafts(result.list.groups)
    push('分组已重命名', 'success')
  } catch (error) {
    draft.name = draft.original
    push(error.message, 'error')
  }
}

async function deleteGroup(group) {
  if (!window.confirm(`删除分组「${group.name}」？组内标的会移到「未分组」。`)) return
  try {
    const result = await api.post('/api/track/group/remove', { id: group.id })
    applyList(result.list)
    syncDrafts(result.list.groups)
    if (activeGroup.value === group.id) activeGroup.value = 'all'
    push('分组已删除', 'success')
  } catch (error) {
    push(error.message, 'error')
  }
}

function syncForm() {
  const item = detail.value?.item
  if (!item) return
  Object.assign(planForm, {
    buy_low: item.buy_low ?? '',
    buy_high: item.buy_high ?? '',
    add_price: item.add_price ?? '',
    target1: item.target1 ?? '',
    target2: item.target2 ?? '',
    stop_price: item.stop_price ?? '',
    plan_position: item.plan_position ?? '',
    position_pct: item.position_pct ?? '',
    cost: item.cost ?? '',
    status: item.status || 'watch',
    group_id: item.group_id ? String(item.group_id) : '',
    thesis: item.thesis || '',
  })
}

async function loadList() {
  const payload = await api.get('/api/track/list')
  applyList(payload)
}

async function loadDetail(code) {
  if (!code) {
    detail.value = null
    return
  }
  detailLoading.value = true
  try {
    detail.value = await api.get('/api/track/detail', { code, limit: 280 })
    syncForm()
  } catch (error) {
    push(error.message, 'error')
  } finally {
    detailLoading.value = false
  }
}

function selectItem(code) {
  if (!code || code === selected.value) return
  selected.value = code
  router.replace({ query: { ...route.query, code } })
  loadDetail(code)
}

async function syncPrices(silent = false) {
  if (refreshing.value) return
  refreshing.value = true
  try {
    const result = await api.post('/api/track/refresh', {}, null, 120000)
    applyList(result.list)
    const failed = (result.results || []).filter((entry) => !entry.ok)
    if (!silent) {
      if (failed.length) push(`${failed.length} 只标的同步失败，已保留原数据`, 'error')
      else push('行情已同步', 'success')
    }
    await loadDetail(selected.value)
  } catch (error) {
    if (!silent) push(error.message, 'error')
  } finally {
    refreshing.value = false
  }
}

async function addStock() {
  const code = addCode.value.trim()
  if (!code) {
    push('请输入股票代码，例如 688126 / 01164', 'error')
    return
  }
  adding.value = true
  try {
    const body = { code }
    if (typeof activeGroup.value === 'number') body.groupId = activeGroup.value
    const result = await api.post('/api/track/add', body, null, 120000)
    applyList(result.list)
    addCode.value = ''
    selected.value = result.item.code
    router.replace({ query: { code: result.item.code } })
    await loadDetail(result.item.code)
    push(`已加入 ${result.item.name}`, 'success')
  } catch (error) {
    push(error.message, 'error')
  } finally {
    adding.value = false
  }
}

async function removeStock(item) {
  if (!window.confirm(`确认移除 ${item.name}（${item.code}）？执行记录会一并删除。`)) return
  try {
    const result = await api.post('/api/track/remove', { code: item.code })
    applyList(result.list)
    if (selected.value === item.code) {
      selected.value = items.value[0]?.code || ''
      if (selected.value) await loadDetail(selected.value)
      else detail.value = null
    }
    push('已移除', 'success')
  } catch (error) {
    push(error.message, 'error')
  }
}

async function savePlan() {
  if (!selected.value) return
  saving.value = true
  try {
    const result = await api.post('/api/track/save', {
      code: selected.value,
      ...planForm,
      group_id: planForm.group_id ? Number(planForm.group_id) : null,
    })
    applyList(result.list)
    await loadDetail(selected.value)
    push('买卖计划已保存', 'success')
  } catch (error) {
    push(error.message, 'error')
  } finally {
    saving.value = false
  }
}

async function applyDraft() {
  if (!selected.value) return
  drafting.value = true
  try {
    const draft = await api.get('/api/track/draft', { code: selected.value })
    Object.assign(planForm, {
      buy_low: draft.buyLow,
      buy_high: draft.buyHigh,
      add_price: draft.addPrice,
      target1: draft.target1,
      target2: draft.target2,
      stop_price: draft.stop,
      plan_position: draft.planPosition,
    })
    push('已按指标位置生成草案，确认后保存', 'success')
  } catch (error) {
    push(error.message, 'error')
  } finally {
    drafting.value = false
  }
}

async function addEvent() {
  if (!selected.value) return
  try {
    const result = await api.post('/api/track/event', {
      code: selected.value,
      date: eventForm.date,
      action: eventForm.action,
      price: eventForm.price,
      shares: eventForm.shares,
      note: eventForm.note,
    })
    if (detail.value) detail.value.events = result.events || []
    Object.assign(eventForm, { price: '', shares: '', note: '' })
    push('执行记录已添加', 'success')
  } catch (error) {
    push(error.message, 'error')
  }
}

async function removeEvent(id) {
  try {
    await api.post('/api/track/event/remove', { id })
    if (detail.value) detail.value.events = (detail.value.events || []).filter((item) => item.id !== id)
  } catch (error) {
    push(error.message, 'error')
  }
}

let autoRefreshed = false

onMounted(async () => {
  ensureTips()
  try {
    await loadList()
    const codeFromQuery = String(route.query.code || '')
    if (codeFromQuery && items.value.some((item) => item.code === codeFromQuery)) {
      selected.value = codeFromQuery
    }
    if (!autoRefreshed && (summary.value.pending > 0 || summary.value.stale)) {
      autoRefreshed = true
      await syncPrices(true)
    }
    if (selected.value && !detail.value) {
      await loadDetail(selected.value)
    }
  } catch (error) {
    push(error.message, 'error')
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div v-if="loading" class="stack">
    <div class="kpi-grid stagger-mask">
      <div v-for="n in 5" :key="n" class="skeleton skeleton-kpi"></div>
    </div>
    <div class="skeleton skeleton-block" style="height: 420px"></div>
  </div>

  <div v-else class="stack fade-in">
    <div class="kpi-grid">
      <KpiCard
        label="跟踪标的"
        :value="summary.total || 0"
        unit="只"
        :delta-text="`持仓 ${summary.holding || 0} 只 · 分组 ${groups.length} 个`"
        hint="长期跟踪清单"
        accent="#b0e2d4"
      />
      <KpiCard
        label="今日信号"
        :value="summary.signalCount || 0"
        unit="个"
        :delta-text="summary.asOf ? `行情 ${summary.asOf}` : '待同步'"
        :delta-value="summary.signalCount ? 1 : 0"
        hint="S1 / S2 / 减仓 / 买点"
        accent="#eed49e"
      />
      <KpiCard
        label="距买入区最近"
        :value="summary.nearest ? `${summary.nearest.distance.toFixed(1)}%` : '—'"
        :delta-text="summary.nearest ? summary.nearest.name : '暂无计划'"
        hint="高于买入区上沿"
        accent="#bcd9ec"
      />
      <KpiCard
        label="平均仓位"
        :value="avgPosition === null ? '—' : `${avgPosition.toFixed(0)}%`"
        :delta-text="`${summary.holding || 0} 只在持仓`"
        hint="按已建仓标的平均"
        accent="#d5c9e3"
      />
      <KpiCard
        label="行情日期"
        :value="summary.asOf || '—'"
        :delta-text="summary.stale ? '待同步' : '最新'"
        :delta-value="summary.stale ? -1 : 1"
        hint="东方财富前复权日线"
        accent="#c8e3be"
      />
    </div>

    <PanelCard title="跟踪清单" subtitle="点击行查看 K 线与买卖计划；分组由你自己定义">
      <template #actions>
        <input
          v-model="addCode"
          class="tk-input tk-input-sm"
          placeholder="添加代码，如 688126 / 01164"
          @keyup.enter="addStock"
        />
        <button class="btn btn-primary btn-sm" :disabled="adding" @click="addStock">
          <span v-if="adding" class="btn-spin"></span>{{ adding ? '加入中…' : '加入跟踪' }}
        </button>
        <button class="btn btn-sm" :disabled="refreshing" @click="syncPrices(false)">
          <span v-if="refreshing" class="btn-spin"></span>{{ refreshing ? '同步中…' : '同步行情' }}
        </button>
      </template>

      <div class="tk-groups">
        <button class="tk-group-chip" :class="{ active: activeGroup === 'all' }" @click="activeGroup = 'all'">
          全部 <b>{{ summary.total || 0 }}</b>
        </button>
        <button
          v-for="group in groups"
          :key="group.id"
          class="tk-group-chip"
          :class="{ active: activeGroup === group.id }"
          @click="activeGroup = group.id"
        >
          {{ group.name }} <b>{{ group.count }}</b>
        </button>
        <button
          v-if="ungrouped > 0"
          class="tk-group-chip"
          :class="{ active: activeGroup === 'none' }"
          @click="activeGroup = 'none'"
        >
          未分组<<b>{{ ungrouped }}</b>
        </button>
        <button v-if="!groups.length" class="tk-group-chip" @click="toggleGroups">
          ＋ 新建分组
        </button>
        <button class="btn btn-ghost btn-xs" @click="toggleGroups">
          {{ showGroupManager ? '收起管理' : '管理分组' }}
        </button>
      </div>

      <div v-if="showGroupManager" class="tk-group-manager">
        <p class="tk-group-hint">
          分组完全自定义（例如：核心持仓 / 观察池 / 待买 / 长线底仓）。新建后，在下方「买卖计划 → 分组」里给标的选组。
        </p>
        <div v-for="draft in groupDrafts" :key="draft.id" class="tk-group-row">
          <input v-model="draft.name" class="tk-input" maxlength="20" @keyup.enter="renameGroup(draft)" />
          <button class="btn btn-xs" :disabled="draft.name.trim() === draft.original" @click="renameGroup(draft)">
            保存
          </button>
          <button class="btn btn-ghost btn-xs" @click="deleteGroup({ id: draft.id, name: draft.original })">
            删除
          </button>
        </div>
        <div class="tk-group-row">
          <input
            v-model="newGroupName"
            class="tk-input"
            maxlength="20"
            placeholder="新分组名称，如 核心持仓"
            @keyup.enter="createGroup"
          />
          <button class="btn btn-primary btn-xs" @click="createGroup">新建</button>
          <span></span>
        </div>
      </div>

      <div class="table-wrap">
        <table class="data-table tk-table">
          <thead>
            <tr>
              <th>标的</th>
              <th class="num">现价 / 涨跌</th>
              <th>信号</th>
              <th>计划买入区</th>
              <th class="num">距买区</th>
              <th>建议</th>
              <th class="num">仓位</th>
              <th class="num"></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in filteredItems"
              :key="item.code"
              :class="{ highlight: item.code === selected }"
              @click="selectItem(item.code)"
            >
              <td>
                <span class="cell-main">{{ item.name }}</span>
                <span v-if="item.source === 'demo'" class="tk-demo-tag">演示</span>
                <span v-if="item.group" class="tk-group-tag">{{ item.group.name }}</span>
                <span class="cell-sub mono">{{ item.code }} · {{ item.board || item.market }}</span>
              </td>
              <td class="num">
                <template v-if="item.latest">
                  <span class="cell-main">{{ money(item.latest.close) }}</span>
                  <span class="cell-sub" :class="item.latest.changePct >= 0 ? 'tk-up' : 'tk-down'">
                    {{ fmtSigned(item.latest.changePct, 2, '%') }}
                  </span>
                </template>
                <span v-else class="dim">待同步</span>
              </td>
              <td>
                <span
                  v-for="signal in item.signals.slice(-2)"
                  :key="signal.date + signal.kind"
                  class="tk-sig"
                  :class="['sig-' + signal.kind, { fresh: signal.date === item.last }]"
                  :title="`${signal.date} · ${signal.label}`"
                >
                  {{ signal.short }}
                </span>
                <span v-if="!item.signals.length" class="dim">—</span>
              </td>
              <td class="mono">{{ planRange(item) }}</td>
              <td class="num" :class="distanceClass(item)">{{ distanceText(item) }}</td>
              <td>
                <span class="tk-advice" :class="'tone-' + (item.advice?.tone || 'neutral')">
                  {{ item.advice?.action || '—' }}
                </span>
              </td>
              <td class="num">{{ item.plan?.positionPct || 0 }}%</td>
              <td class="num">
                <button class="btn btn-ghost btn-xs" @click.stop="removeStock(item)">移除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <template #footer>
        <span>{{ filteredItems.length }} / {{ summary.total }} 只标的 · 行情 {{ summary.asOf || '—' }}</span>
        <span>计划与信号来自通达信主图指标 V2 的复刻计算</span>
      </template>
    </PanelCard>

    <PanelCard v-if="detail && !detail.pending" title="个股与信号">
      <template #titleExtra>
        <span class="badge teal">{{ detail.item.board || detail.item.market }}</span>
      </template>
      <template #actions>
        <span class="chip" :class="detail.meta.source === 'demo' ? 'amber' : 'green'">
          {{ sourceLabel }}
        </span>
        <span class="chip">{{ detail.meta.first }} ~ {{ detail.meta.last }}</span>
      </template>

      <div class="tk-hero">
        <div class="tk-hero-left">
          <div class="tk-hero-name">
            {{ detail.item.name }}
            <span class="mono dim">{{ detail.item.code }}</span>
            <span v-if="detail.group" class="tk-group-tag">{{ detail.group.name }}</span>
          </div>
          <div class="tk-hero-price">
            {{ currency }}{{ money(latest?.close) }}
            <span :class="(latest?.changePct || 0) >= 0 ? 'tk-up' : 'tk-down'">
              {{ fmtSigned(latest?.changePct, 2, '%') }}
            </span>
          </div>
          <div class="tk-hero-sub">{{ detail.item.thesis || '未填写跟踪逻辑' }}</div>
          <LessonsTipsCarousel :tips="tips" placement="right" label="盘前经验" hint="点击进入案例详情">
            <RouterLink to="/lessons" class="tk-lessons-link">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 3.2 4.6 6v5.4c0 4.3 3 8.1 7.4 9.4 4.4-1.3 7.4-5.1 7.4-9.4V6L12 3.2Z" />
                <path d="M9 12.2l2.1 2.1L15.2 10" />
              </svg>
              交易前必看 · 经验总结
            </RouterLink>
          </LessonsTipsCarousel>
        </div>
        <div class="tk-hero-advice" :class="'tone-' + (advice?.tone || 'neutral')">
          <span class="tk-advice-label">当前建议</span>
          <b>{{ advice?.title }}</b>
          <p>{{ advice?.text }}</p>
        </div>
      </div>

      <TrackKlineChart
        :bars="detail.bars"
        :signals="detail.signals"
        :loading="detailLoading"
        height="470px"
      />

      <div class="tk-metrics">
        <div class="tk-metric">
          <span>J（KDJ）</span>
          <b>{{ latest?.j ?? '—' }}</b>
          <small>{{ jLabel }}</small>
        </div>
        <div class="tk-metric">
          <span>BBI</span>
          <b>{{ money(latest?.bbi) }}</b>
          <small>现价 {{ latest?.bbi ? (((latest.close - latest.bbi) / latest.bbi) * 100).toFixed(1) + '%' : '—' }}</small>
        </div>
        <div class="tk-metric">
          <span>短期底部</span>
          <b>{{ money(latest?.base) }}</b>
          <small>EMA(EMA(C,10),10)</small>
        </div>
        <div class="tk-metric">
          <span>长期趋势</span>
          <b>{{ money(latest?.trend) }}</b>
          <small>MA10/20/60/120 均线</small>
        </div>
        <div class="tk-metric">
          <span>S1 评分</span>
          <b>{{ latest?.scores?.total ?? '—' }}</b>
          <small>
            位置{{ latest?.scores?.position ?? 0 }} / 放量{{ latest?.scores?.volume ?? 0 }} /
            阴幅{{ latest?.scores?.body ?? 0 }} / 收盘{{ latest?.scores?.close ?? 0 }}
          </small>
        </div>
      </div>
    </PanelCard>

    <div v-else-if="detail && detail.pending" class="panel">
      <div class="empty">
        <p>该标的还没有日线数据。</p>
        <button class="btn btn-primary btn-sm" :disabled="refreshing" @click="syncPrices(false)">同步行情</button>
      </div>
    </div>

    <div v-if="detail" class="grid-12">
      <div class="col-5">
        <PanelCard title="买卖计划" subtitle="按指标位置生成草案，再按自己的节奏微调">
          <div class="plan-grid">
            <label class="tk-field">
              <span>买入区下沿</span>
              <input v-model="planForm.buy_low" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>买入区上沿</span>
              <input v-model="planForm.buy_high" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>加仓价</span>
              <input v-model="planForm.add_price" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>目标一</span>
              <input v-model="planForm.target1" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>目标一</span>
              <input v-model="planForm.target2" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>止损价</span>
              <input v-model="planForm.stop_price" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>计划仓位 %</span>
              <input v-model="planForm.plan_position" class="tk-input" inputmode="decimal" placeholder="20" />
            </label>
            <label class="tk-field">
              <span>当前仓位 %</span>
              <input v-model="planForm.position_pct" class="tk-input" inputmode="decimal" placeholder="0" />
            </label>
            <label class="tk-field">
              <span>持仓成本</span>
              <input v-model="planForm.cost" class="tk-input" inputmode="decimal" placeholder="—" />
            </label>
            <label class="tk-field">
              <span>状态</span>
              <select v-model="planForm.status" class="tk-input">
                <option v-for="option in statusOptions" :key="option.value" :value="option.value">
                  {{ option.label }}
                </option>
              </select>
            </label>
            <label class="tk-field">
              <span>分组</span>
              <select v-model="planForm.group_id" class="tk-input">
                <option value="">未分组</option>
                <option v-for="group in groups" :key="group.id" :value="String(group.id)">
                  {{ group.name }}
                </option>
              </select>
            </label>
          </div>

          <label class="tk-field tk-field-block">
            <span>跟踪逻辑</span>
            <textarea
              v-model="planForm.thesis"
              class="tk-textarea"
              rows="3"
              placeholder="这只票为什么值得长期跟踪？什么情况下买、什么情况下卖？"
            ></textarea>
          </label>

          <div class="row">
            <button class="btn btn-sm" :disabled="drafting" @click="applyDraft">
              <span v-if="drafting" class="btn-spin"></span>{{ drafting ? '生成中…' : '按指标生成草案' }}
            </button>
            <button class="btn btn-primary btn-sm" :disabled="saving" @click="savePlan">
              <span v-if="saving" class="btn-spin"></span>{{ saving ? '保存中…' : '保存计划' }}
            </button>
          </div>
        </PanelCard>
      </div>

      <div class="col-7">
        <PanelCard title="执行记录" subtitle="把每一笔买卖记下来，计划和实际才对得上">
          <div class="event-list">
            <div v-for="event in detail.events" :key="event.id" class="event-item">
              <span class="event-date mono">{{ event.event_date }}</span>
              <span class="event-action" :class="'act-' + (actionClass[event.action] || 'note')">
                {{ event.action }}
              </span>
              <span class="event-price mono">{{ event.price ? money(event.price) : '—' }}</span>
              <span class="event-shares mono">{{ event.shares ? `${fmtNumber(event.shares, 0)} 股` : '' }}</span>
              <span class="event-note">{{ event.note || '—' }}</span>
              <button class="btn btn-ghost btn-xs" @click="removeEvent(event.id)">删除</button>
            </div>
            <div v-if="!detail.events.length" class="empty">还没有执行记录</div>
          </div>

          <div class="event-form">
            <input v-model="eventForm.date" type="date" class="tk-input" />
            <select v-model="eventForm.action" class="tk-input">
              <option v-for="action in actionOptions" :key="action" :value="action">{{ action }}</option>
            </select>
            <input v-model="eventForm.price" class="tk-input" inputmode="decimal" placeholder="成交价" />
            <input v-model="eventForm.shares" class="tk-input" inputmode="numeric" placeholder="数量" />
            <input v-model="eventForm.note" class="tk-input" placeholder="备注" />
            <button class="btn btn-sm" @click="addEvent">添加记录</button>
          </div>

          <template #footer>
            <span>记录会写入本地 SQLite，随服务重启保留</span>
            <span>状态：{{ statusLabel(detail.item.status) }}</span>
          </template>
        </PanelCard>
      </div>
    </div>
  </div>
</template>
