<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import { useLessonsTips } from '../composables/useLessonsTips'
import { fmtNumber, fmtSigned } from '../utils/format'
import { circleReveal, revealOrigin, setRevealOrigin } from '../directives/motion'

import KpiCard from '../components/KpiCard.vue'
import LessonsTipsCarousel from '../components/LessonsTipsCarousel.vue'
import PanelCard from '../components/PanelCard.vue'
import ScreenerPanel from '../components/ScreenerPanel.vue'
import TrackDarkpoolChart from '../components/charts/TrackDarkpoolChart.vue'
import TrackKlineChart from '../components/charts/TrackKlineChart.vue'
import TrackPerpChart from '../components/charts/TrackPerpChart.vue'

const { tips, ensureTips } = useLessonsTips()

const { push } = useToast()
const route = useRoute()
const router = useRouter()

const items = ref([])
const groups = ref([])
// 动态分组：名单来自最近一次选股结果（任务管理里跑出来的池子）
const dynamicGroups = ref([])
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
// 页面页签：跟踪清单 / 全市场选股（选股独立成页签，不再把页面撑长）
const viewTab = ref('track')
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
const symbols = { CNY: '¥', HKD: 'HK$', USD: '$' }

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

const detailRef = ref(null)
const detailSeries = ref('stock')
// K 线副图：默认 DCBP 动量，可切回原 KDJ 的 J 线
const subChart = ref('dcbp')
// DCBP 选项：红柱是否要求底背离（对应通达信公式参数 DIV：1 要求 / 0 不要求）
const requireDiv = ref(true)
const darkpool = ref(null)
const darkpoolLoading = ref(false)
const darkpoolError = ref('')
const perp = ref(null)
const perpLoading = ref(false)
const perpError = ref('')
let darkpoolRequest = 0
let perpRequest = 0

const latest = computed(() => detail.value?.latest || null)
const advice = computed(() => detail.value?.advice || null)
const darkpoolSummary = computed(() => darkpool.value?.summary || {})
const darkpoolRecent = computed(() => (darkpool.value?.rows || []).slice(-12).reverse())
const perpSummary = computed(() => perp.value?.summary || {})
const perpRows = computed(() => (perp.value?.rows || []).slice().reverse())
const perpRecent = computed(() => (showAllPerp.value ? perpRows.value : perpRows.value.slice(0, 12)))
const showAllPerp = ref(false)
const showAllDarkpool = ref(false)
const isPerpSeries = computed(() => detailSeries.value === 'perp')
const seriesLabel = computed(() => (isPerpSeries.value ? '暗盘 24/7 日K' : '美股现货日K'))
const seriesAvailable = computed(() => !!perp.value?.rows?.length)
const perpWeekendBars = computed(
  () => (perp.value?.rows || []).filter((row) => row.weekend).length,
)
const darkpoolRows = computed(() => (darkpool.value?.rows || []).slice().reverse())
const darkpoolVisible = computed(() =>
  showAllDarkpool.value ? darkpoolRows.value : darkpoolRows.value.slice(0, 12),
)
const currency = computed(() => symbols[detail.value?.item?.currency || 'CNY'] || '')
const sourceLabel = computed(() => {
  if (isPerpSeries.value) return '暗盘 24/7 日K'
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
  const dynamic = dynamicGroups.value.find((group) => group.key === activeGroup.value)
  if (dynamic) return dynamic.items
  return items.value.filter((item) => item.group && item.group.id === activeGroup.value)
})

/* ============================================================
   清单过滤 / 分页 / 联网搜索
   过滤在本地即时生效；本地没命中时再去联网搜索，搜到的可直接加入跟踪
   ============================================================ */
const searchText = ref('')
const searchResults = ref([])
const searching = ref(false)
const page = ref(1)
const pageSize = ref(6)
let searchTimer = 0
let searchSeq = 0

// 代码 / 名称 / 跟踪逻辑 / 分组 / 板块，任一命中即算匹配
const searchedItems = computed(() => {
  const query = searchText.value.trim().toLowerCase()
  if (!query) return filteredItems.value
  return filteredItems.value.filter((item) => {
    const haystack = [item.code, item.name, item.thesis, item.board, item.market, item.group?.name]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
    return haystack.includes(query)
  })
})

const totalPages = computed(() => Math.max(1, Math.ceil(searchedItems.value.length / pageSize.value)))

const pagedItems = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return searchedItems.value.slice(start, start + pageSize.value)
})

const pageNumbers = computed(() => {
  const total = totalPages.value
  if (total <= 7) return Array.from({ length: total }, (_, index) => index + 1)
  const wanted = new Set([1, total, page.value - 1, page.value, page.value + 1])
  return [...wanted].filter((value) => value >= 1 && value <= total).sort((a, b) => a - b)
})

const rangeLabel = computed(() => {
  const total = searchedItems.value.length
  if (!total) return '0 条'
  const start = (page.value - 1) * pageSize.value + 1
  const end = Math.min(page.value * pageSize.value, total)
  return start + '-' + end + ' / ' + total + ' 条'
})

const trackedCodes = computed(() => new Set(items.value.map((item) => item.code)))
// 联网搜到的、还没在跟踪清单里的标的
const externalResults = computed(() => searchResults.value.filter((row) => !trackedCodes.value.has(row.code)))

watch(searchText, () => {
  page.value = 1
  scheduleSearch()
})
watch(activeGroup, () => {
  page.value = 1
})
watch(pageSize, () => {
  page.value = 1
})
watch(searchedItems, () => {
  if (page.value > totalPages.value) page.value = totalPages.value
})

function scheduleSearch() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = 0
  const query = searchText.value.trim()
  if (query.length < 2) {
    searchResults.value = []
    searching.value = false
    return
  }
  searchTimer = setTimeout(runSearch, 380)
}

async function runSearch() {
  const query = searchText.value.trim()
  if (query.length < 2) return
  const seq = ++searchSeq
  searching.value = true
  try {
    const data = await api.get('/api/stocks/search', { q: query })
    if (seq !== searchSeq) return
    searchResults.value = data.results || []
  } catch (error) {
    if (seq !== searchSeq) return
    searchResults.value = []
  } finally {
    if (seq === searchSeq) searching.value = false
  }
}

/* ============================================================
   清单折叠：开关放在面板底部，像 expansion panel 一样收起/展开
   默认展开；用户手动收起后记住选择
   ============================================================ */
const LIST_COLLAPSED_KEY = 'xrt-track-list-collapsed'

function readListExpanded() {
  try {
    return localStorage.getItem(LIST_COLLAPSED_KEY) !== '1'
  } catch (error) {
    return true
  }
}

// 默认展开；用户手动收起后记住选择
const listExpanded = ref(readListExpanded())

function setListExpanded(next) {
  listExpanded.value = next
  try {
    localStorage.setItem(LIST_COLLAPSED_KEY, next ? '0' : '1')
  } catch (error) {
    // 隐私模式等场景写入失败可忽略
  }
}

function toggleList() {
  setListExpanded(!listExpanded.value)
}

// 联网搜到的标的：点一下直接进跟踪清单
async function addExternal(row) {
  adding.value = true
  try {
    const body = { code: row.code, name: row.name }
    if (typeof activeGroup.value === 'number') body.groupId = activeGroup.value
    const result = await api.post('/api/track/add', body, null, 120000)
    applyList(result.list)
    searchResults.value = searchResults.value.filter((item) => item.code !== row.code)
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
const jLabel = computed(() => {
  const j = latest.value?.j
  if (j === null || j === undefined) return '—'
  if (j < 0) return '超跌'
  if (j < 20) return '偏低'
  if (j < 80) return '中性'
  if (j < 100) return '偏高'
  return '超买'
})
const dcLabel = computed(() => {
  const bar = latest.value
  if (!bar || bar.dc === null || bar.dc === undefined) return '—'
  const hit = requireDiv.value ? (bar.dcbpDiv ?? bar.dcbp) : (bar.dcbpAll ?? bar.dcbp)
  if (hit) return '底部反转红柱'
  return Number(bar.dc) < 0 ? '0 轴下方 · 空头区' : '0 轴上方 · 多头区'
})

function money(value) {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  return Number.isFinite(numeric) ? fmtNumber(numeric, 2) : '—'
}

function shares(value) {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '—'
  if (Math.abs(numeric) >= 1e8) return `${(numeric / 1e8).toFixed(2)} 亿股`
  if (Math.abs(numeric) >= 1e4) return `${(numeric / 1e4).toFixed(0)} 万股`
  return `${Math.round(numeric).toLocaleString('en-US')} 股`
}

function pctText(value) {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  return Number.isFinite(numeric) ? `${numeric.toFixed(2)}%` : '—'
}

function usdCompact(value) {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '—'
  if (Math.abs(numeric) >= 1e9) return `$${(numeric / 1e9).toFixed(2)}B`
  if (Math.abs(numeric) >= 1e6) return `$${(numeric / 1e6).toFixed(1)}M`
  if (Math.abs(numeric) >= 1e3) return `$${(numeric / 1e3).toFixed(0)}K`
  return `$${numeric.toFixed(0)}`
}

function fmtFunding(value) {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '—'
  return `${(numeric * 100).toFixed(4)}%`
}

function diffPp(current, average) {
  if (current === null || current === undefined || average === null || average === undefined) return '—'
  return fmtSigned(Number(current) - Number(average), 1, 'pp')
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
  dynamicGroups.value = payload.dynamicGroups || []
  ungrouped.value = payload.ungrouped || 0
  summary.value = payload.summary || {}
  if (
    activeGroup.value !== 'all' &&
    activeGroup.value !== 'none' &&
    !groups.value.some((group) => group.id === activeGroup.value) &&
    !dynamicGroups.value.some((group) => group.key === activeGroup.value)
  ) {
    activeGroup.value = 'all'
  }
  // 从任务管理跳过来时带上 ?group=screener:dcbp，直接定位到对应的选股池
  const wantedGroup = String(route.query.group || '')
  if (wantedGroup && dynamicGroups.value.some((group) => group.key === wantedGroup)) {
    activeGroup.value = wantedGroup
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

function resetDarkpool() {
  darkpoolRequest += 1
  darkpool.value = null
  darkpoolError.value = ''
  darkpoolLoading.value = false
}

function resetPerp() {
  perpRequest += 1
  perp.value = null
  perpError.value = ''
  perpLoading.value = false
}

async function loadDarkpool(code, force = false) {
  const requestId = ++darkpoolRequest
  if (!code) {
    darkpool.value = null
    darkpoolError.value = ''
    darkpoolLoading.value = false
    return
  }
  darkpoolLoading.value = true
  darkpoolError.value = ''
  try {
    const payload = force
      ? await api.post('/api/track/darkpool/refresh', { code }, null, 120000)
      : await api.get('/api/track/darkpool', { code }, 120000)
    if (requestId !== darkpoolRequest) return
    darkpool.value = payload
  } catch (error) {
    if (requestId !== darkpoolRequest) return
    darkpool.value = null
    darkpoolError.value = error.message
  } finally {
    if (requestId === darkpoolRequest) darkpoolLoading.value = false
  }
}

async function refreshDarkpool() {
  if (!selected.value) return
  await loadDarkpool(selected.value, true)
  if (darkpoolError.value) push(darkpoolError.value, 'error')
  else push('暗盘数据已刷新', 'success')
}

async function loadPerp(code, force = false) {
  const requestId = ++perpRequest
  if (!code) {
    resetPerp()
    return
  }
  perpLoading.value = true
  perpError.value = ''
  try {
    const payload = force
      ? await api.post('/api/track/perp/refresh', { code }, null, 120000)
      : await api.get('/api/track/perp', { code }, 120000)
    if (requestId !== perpRequest) return
    perp.value = payload
  } catch (error) {
    if (requestId !== perpRequest) return
    perp.value = null
    perpError.value = error.message
  } finally {
    if (requestId === perpRequest) perpLoading.value = false
  }
}

async function refreshPerp() {
  if (!selected.value) return
  await loadPerp(selected.value, true)
  if (perpError.value) push(perpError.value, 'error')
  else push('暗盘（24/7 永续）已刷新', 'success')
}

async function loadDetail(code) {
  if (!code) {
    detail.value = null
    resetDarkpool()
    resetPerp()
    return
  }
  if (detail.value?.item?.code && detail.value.item.code !== code) {
    resetDarkpool()
    resetPerp()
  }
  detailLoading.value = true
  try {
    detail.value = await api.get('/api/track/detail', {
      code,
      limit: 280,
      source: detailSeries.value,
    })
    syncForm()
    if (detail.value?.item?.market === 'US' && !detail.value.pending) {
      loadDarkpool(code)
      loadPerp(code)
    } else {
      resetDarkpool()
      resetPerp()
    }
  } catch (error) {
    push(error.message, 'error')
  } finally {
    detailLoading.value = false
  }
}

async function switchSeries(series) {
  if (detailSeries.value === series) return
  const previous = detailSeries.value
  detailSeries.value = series
  const code = selected.value
  if (!code) return
  detailLoading.value = true
  try {
    detail.value = await api.get('/api/track/detail', { code, limit: 280, source: series })
    syncForm()
  } catch (error) {
    push(error.message, 'error')
    detailSeries.value = previous
  } finally {
    detailLoading.value = false
  }
}

// 选股池里的候选：还没进跟踪清单，先加进来再看详情
function findDynamic(code) {
  for (const group of dynamicGroups.value) {
    const hit = group.items.find((item) => item.code === code)
    if (hit) return hit
  }
  return null
}

async function addFromPool(item) {
  adding.value = true
  try {
    const result = await api.post('/api/track/add', { code: item.code, name: item.name }, null, 120000)
    applyList(result.list)
    selected.value = result.item.code
    router.replace({ query: { ...route.query, code: result.item.code } })
    await loadDetail(result.item.code)
    push(`已加入 ${result.item.name}`, 'success')
  } catch (error) {
    push(error.message, 'error')
  } finally {
    adding.value = false
  }
}

// 下钻：点击行后，个股详情从点击位置以圆形揭示
async function selectItem(code, event) {
  if (!code || code === selected.value) return
  if (findDynamic(code)) {
    push('这是选股池候选，先「加入跟踪」再看详情', 'info')
    return
  }
  if (event?.clientX != null) setRevealOrigin(event.clientX, event.clientY)
  selected.value = code
  router.replace({ query: { ...route.query, code } })
  await loadDetail(code)
  await nextTick()
  const panel = detailRef.value?.$el?.querySelector?.('.panel')
  if (!panel) return
  panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  circleReveal(panel, revealOrigin)
}

async function syncPrices(silent = false) {
  if (refreshing.value) return
  refreshing.value = true
  try {
    const result = await api.post('/api/track/refresh', {}, null, 60000)
    if (result.list) applyList(result.list)
    if (result.busy) {
      if (!silent) push(result.message || '已有刷新任务在执行，请稍候', 'info')
      return
    }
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
    push('请输入股票代码，例如 688126 / 01164 / ANT', 'error')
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

// 自动同步冷却：10 分钟内不重复触发全量刷新，避免每次打开页面都打一轮
const AUTO_SYNC_COOLDOWN = 10 * 60 * 1000

function shouldAutoSync() {
  const state = summary.value || {}
  if (!state.pending && !state.stale) return false
  const at = state.lastRefreshAt ? Date.parse(state.lastRefreshAt) : NaN
  if (!Number.isNaN(at) && Date.now() - at < AUTO_SYNC_COOLDOWN) return false
  return true
}

onMounted(async () => {
  ensureTips()
  try {
    await loadList()
    const codeFromQuery = String(route.query.code || '')
    if (codeFromQuery && items.value.some((item) => item.code === codeFromQuery)) {
      selected.value = codeFromQuery
    }
    if (selected.value && !detail.value) {
      await loadDetail(selected.value)
    }
  } catch (error) {
    push(error.message, 'error')
  } finally {
    loading.value = false
  }
  // 自动同步放到首屏之后后台跑：不再阻塞首屏渲染，也不阻塞明细加载
  if (!autoRefreshed && shouldAutoSync()) {
    autoRefreshed = true
    void syncPrices(true)
  }
})
</script>

<template>
  <div v-if="loading" class="stack">
    <div class="kpi-grid stagger-mask">
      <div v-for="n in 5" :key="n" class="skeleton skeleton-kpi"></div>
    </div>
    <div class="skeleton skeleton-block" style="height: 26rem"></div>
  </div>

  <div v-else class="stack fade-in">
    <div class="tk-groups tk-view-tabs">
      <button
        class="tk-group-chip"
        :class="{ active: viewTab === 'track' }"
        @click="viewTab = 'track'"
      >
        跟踪清单
      </button>
      <button
        class="tk-group-chip"
        :class="{ active: viewTab === 'screener' }"
        @click="viewTab = 'screener'"
      >
        全市场选股
      </button>
    </div>

    <div v-if="viewTab === 'track'" class="kpi-grid">
      <KpiCard
        label="跟踪标的"
        :value="summary.total || 0"
        unit="只"
        :delta-text="`持仓 ${summary.holding || 0} 只 · 分组 ${groups.length} 个`"
        hint="长期跟踪清单"
        accent="series-2"
      />
      <KpiCard
        label="今日信号"
        :value="summary.signalCount || 0"
        unit="个"
        :delta-text="summary.asOf ? `行情 ${summary.asOf}` : '待同步'"
        :delta-value="summary.signalCount ? 1 : 0"
        hint="S1 / S2 / 减仓 / 买点"
        accent="series-6"
      />
      <KpiCard
        label="距买入区最近"
        :value="summary.nearest ? `${summary.nearest.distance.toFixed(1)}%` : '—'"
        :delta-text="summary.nearest ? summary.nearest.name : '暂无计划'"
        hint="高于买入区上沿"
        accent="series-4"
      />
      <KpiCard
        label="平均仓位"
        :value="avgPosition === null ? '—' : `${avgPosition.toFixed(0)}%`"
        :delta-text="`${summary.holding || 0} 只在持仓`"
        hint="按已建仓标的平均"
        accent="series-5"
      />
      <KpiCard
        label="行情日期"
        :value="summary.asOf || '—'"
        :delta-text="summary.stale ? '待同步' : '最新'"
        :delta-value="summary.stale ? -1 : 1"
        hint="东方财富前复权日线"
        accent="series-8"
      />
    </div>

    <PanelCard
      v-if="viewTab === 'track'"
      title="跟踪清单"
      subtitle="点击行查看 K 线与买卖计划；分组由你自己定义"
    >
      <template #actions>
        <input
          v-model="addCode"
          class="tk-input tk-input-sm"
          placeholder="添加代码，如 688126 / 01164 / ANT"
          @keyup.enter="addStock"
        />
        <button class="btn btn-primary btn-sm" :disabled="adding" @click="addStock">
          <span v-if="adding" class="btn-spin"></span>{{ adding ? '加入中…' : '加入跟踪' }}
        </button>
        <button class="btn btn-sm" :disabled="refreshing" @click="syncPrices(false)">
          <span v-if="refreshing" class="btn-spin"></span>{{ refreshing ? '同步中…' : '同步行情' }}
        </button>
      </template>

      <div v-if="listExpanded" class="tk-groups">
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
          v-for="group in dynamicGroups"
          :key="group.key"
          class="tk-group-chip"
          :class="{ active: activeGroup === group.key }"
          :title="`选股结果动态分组 · 数据日期 ${group.asOf || '—'}`"
          @click="activeGroup = group.key"
        >
          {{ group.name }} <b>{{ group.count }}</b>
        </button>
        <button
          v-if="ungrouped > 0"
          class="tk-group-chip"
          :class="{ active: activeGroup === 'none' }"
          @click="activeGroup = 'none'"
        >
          未分组 <b>{{ ungrouped }}</b>
        </button>
        <button v-if="!groups.length" class="tk-group-chip" @click="toggleGroups">
          ＋ 新建分组
        </button>
        <button class="btn btn-ghost btn-xs" @click="toggleGroups">
          {{ showGroupManager ? '收起管理' : '管理分组' }}
        </button>
      </div>

      <div v-if="listExpanded" class="tk-search">
        <svg
          width="15"
          height="15"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          aria-hidden="true"
        >
          <circle cx="11" cy="11" r="7" />
          <path d="m20 20-3.7-3.7" />
        </svg>
        <input
          v-model="searchText"
          class="tk-input"
          type="search"
          placeholder="过滤标的：代码 / 名称 / 跟踪逻辑（如 688126、茅台、半导体）"
        />
        <span v-if="searching" class="tk-search-hint">联网搜索中…</span>
        <button v-else-if="searchText" class="btn btn-ghost btn-xs" @click="searchText = ''">清除</button>
      </div>

      <div v-if="listExpanded && showGroupManager" class="tk-group-manager">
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

      <div v-if="listExpanded" class="table-wrap">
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
            <tr v-if="!pagedItems.length">
              <td colspan="8" class="empty">
                {{
                  searchText.trim()
                    ? '跟踪清单里没有匹配「' + searchText.trim() + '」的标的'
                    : '暂无标的'
                }}
              </td>
            </tr>
            <tr
              v-for="item in pagedItems"
              :key="item.code"
              :class="{ highlight: item.code === selected }"
              @click="selectItem(item.code, $event)"
            >
              <td>
                <span class="cell-main">{{ item.name }}</span>
                <span v-if="item.source === 'demo'" class="tk-demo-tag">演示</span>
                <span v-if="item.group" class="tk-group-tag">{{ item.group.name }}</span>
                <span
                  v-if="item.perp"
                  class="tk-perp-tag"
                  :title="`暗盘 24/7（${item.perp.date}）收盘 ${item.perp.close}，偏离美股 ${item.perp.premium ?? '—'}%`"
                >
                  暗盘 {{ fmtSigned(item.perp.premium, 2, '%') }}
                </span>
                <span
                  v-for="signal in item.perp?.signals || []"
                  :key="'perp-' + signal.date + signal.kind"
                  class="tk-sig tk-perp-sig"
                  :class="['sig-' + signal.kind, { fresh: signal.date === item.perp?.latest?.date }]"
                  :title="`暗盘信号 ${signal.date} · ${signal.label} · ${signal.action}`"
                >
                  {{ signal.short }}
                </span>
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
                <button
                  v-if="item.dynamic"
                  class="btn btn-xs"
                  :disabled="adding"
                  @click.stop="addFromPool(item)"
                >
                  加入跟踪
                </button>
                <button v-else class="btn btn-ghost btn-xs" @click.stop="removeStock(item)">移除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="listExpanded && searchedItems.length" class="tk-pager">
        <button
          class="btn btn-ghost btn-xs"
          :disabled="page <= 1"
          @click="page = Math.max(1, page - 1)"
        >
          上一页
        </button>
        <span class="mono dim">{{ rangeLabel }}</span>
        <button
          class="btn btn-ghost btn-xs"
          :disabled="page >= totalPages"
          @click="page = Math.min(totalPages, page + 1)"
        >
          下一页
        </button>
        <span class="tk-pager-pages">
          <button
            v-for="number in pageNumbers"
            :key="number"
            class="btn btn-xs"
            :class="{ 'btn-primary': number === page }"
            @click="page = number"
          >
            {{ number }}
          </button>
        </span>
        <label class="tk-pager-size">
          每页
          <select v-model.number="pageSize" class="tk-input tk-input-sm">
            <option :value="6">6</option>
            <option :value="12">12</option>
            <option :value="24">24</option>
          </select>
          条
        </label>
      </div>

      <div v-if="listExpanded && searchText.trim().length >= 2" class="tk-external">
        <p class="tk-external-title">
          联网搜索结果
          <span v-if="searching" class="dim">（搜索中…）</span>
          <span class="dim">清单里没有的标的，点「加入跟踪」直接追加</span>
        </p>
        <div v-for="row in externalResults" :key="row.code" class="tk-external-row">
          <span class="cell-main">{{ row.name }}</span>
          <span class="mono dim">{{ row.code }} · {{ row.market }}</span>
          <button class="btn btn-primary btn-xs" :disabled="adding" @click="addExternal(row)">
            加入跟踪
          </button>
        </div>
        <p v-if="!searching && !externalResults.length" class="tk-external-empty">
          没搜到可追加的标的（联网搜索只覆盖 A 股；也可以在上方输入代码直接加入）
        </p>
      </div>

      <template #footer>
        <span>{{ searchedItems.length }} / {{ summary.total }} 只标的 · 行情 {{ summary.asOf || '—' }}</span>
        <button
          class="tk-list-expand"
          type="button"
          :aria-expanded="listExpanded"
          :title="listExpanded ? '收起跟踪清单，把空间让给 K 线图' : '展开跟踪清单'"
          @click="toggleList"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m6 9 6 6 6-6" />
          </svg>
          <span>{{ listExpanded ? '收起清单' : '展开清单' }}</span>
          <b>{{ summary.total || 0 }}</b>
        </button>
        <span>计划与信号来自通达信主图指标 V2 的复刻计算</span>
      </template>
    </PanelCard>

    <PanelCard
      v-if="viewTab === 'track' && ((detail && !detail.pending) || detailLoading)"
      ref="detailRef"
      title="个股与信号"
    >
      <template #titleExtra>
        <template v-if="detail">
          <span class="badge teal">{{ detail.item.board || detail.item.market }}</span>
          <span v-if="isPerpSeries" class="badge violet">暗盘 24/7</span>
        </template>
      </template>
      <template #actions>
        <div
          v-if="detail && !detail.pending"
          class="tk-series-switch"
          role="group"
          aria-label="K 线副图指标"
        >
          <button
            class="tk-series-btn"
            :class="{ active: subChart === 'dcbp' }"
            type="button"
            title="副图：DCBP 动量曲线，0 轴下方拐头且底背离时画红柱"
            @click="subChart = 'dcbp'"
          >
            DCBP 动量
          </button>
          <button
            class="tk-series-btn"
            :class="{ active: subChart === 'kdj' }"
            type="button"
            title="副图：KDJ 的 J 线（0 / 90 参考线）"
            @click="subChart = 'kdj'"
          >
            KDJ
          </button>
        </div>
        <label
          v-if="subChart === 'dcbp'"
          class="tk-div-toggle"
          title="DCBP 红柱是否要求底背离：关闭后只保留「0 轴下方拐头」"
        >
          <input v-model="requireDiv" type="checkbox" />
          <span>要求底背离</span>
        </label>
        <div v-if="detail && detail.item.market === 'US'" class="tk-series-switch">
          <button
            class="tk-series-btn"
            :class="{ active: !isPerpSeries }"
            :disabled="detailLoading"
            @click="switchSeries('stock')"
          >
            美股现货
          </button>
          <button
            class="tk-series-btn"
            :class="{ active: isPerpSeries }"
            :disabled="detailLoading || !seriesAvailable"
            :title="seriesAvailable ? '用 24 小时永续暗盘日K 跑同一套指标' : '暂无暗盘日K'"
            @click="switchSeries('perp')"
          >
            暗盘 24/7
          </button>
        </div>
        <span v-if="detail" class="chip" :class="detail.meta.source === 'demo' ? 'amber' : 'green'">
          {{ sourceLabel }}
        </span>
        <span v-if="detail" class="chip">{{ detail.meta.first }} ~ {{ detail.meta.last }}</span>
      </template>

      <div v-if="detail" class="tk-hero">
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
        :bars="detail?.bars || []"
        :signals="detail?.signals || []"
        :loading="detailLoading"
        :sub-chart="subChart"
        :require-div="requireDiv"
        height="29.5rem"
      />

      <div v-if="detail" class="tk-metrics">
        <div class="tk-metric">
          <span>J（KDJ）</span>
          <b>{{ latest?.j ?? '—' }}</b>
          <small>{{ jLabel }}</small>
        </div>
        <div class="tk-metric">
          <span>DC（DCBP 动量）</span>
          <b :class="(latest?.dc ?? 0) >= 0 ? 'tk-up' : 'tk-down'">{{ latest?.dc ?? '—' }}</b>
          <small>{{ dcLabel }}</small>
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

      <p v-if="detail && isPerpSeries" class="tk-series-note">
        当前指标基于<strong>暗盘 24/7 日K</strong>（{{ detail.meta.count }} 根 UTC 自然日，含
        {{ perpWeekendBars }} 根周末盘）计算，与「美股现货」用的是同一套通达信主图指标 V2。
        暗盘样本更长，BBI 与 S1/S2 打分在现货序列样本不足时无法计算，现在可以正常给出信号。
      </p>
    </PanelCard>

    <div v-else-if="viewTab === 'track' && detail && detail.pending" class="panel">
      <div class="empty">
        <p>该标的还没有日线数据。</p>
        <button class="btn btn-primary btn-sm" :disabled="refreshing" @click="syncPrices(false)">同步行情</button>
      </div>
    </div>

    <PanelCard
      v-if="viewTab === 'track' && detail && !detail.pending && detail.item.market === 'US'"
      title="暗盘 · 24 小时永续"
      subtitle="Hyperliquid HIP-3 自建合约市场（xyz:ANT），UTC 自然日连续交易，周末不休市"
    >
      <template #titleExtra>
        <span class="chip violet">{{ perp.coin || 'Hyperliquid' }}</span>
      </template>
      <template #actions>
        <span v-if="perpSummary.date" class="chip">日K截至 {{ perpSummary.date }}</span>
        <a class="btn btn-ghost btn-xs" :href="`/api/track/perp/export.csv?code=${detail.item.code}`">
          导出 CSV
        </a>
        <button class="btn btn-ghost btn-xs" :disabled="perpLoading" @click="refreshPerp">
          <span v-if="perpLoading" class="btn-spin"></span>
          {{ perpLoading ? '刷新中…' : '刷新暗盘' }}
        </button>
      </template>

      <div v-if="perpLoading && !perp" class="empty">正在读取 24/7 暗盘行情…</div>
      <div v-else-if="perpError" class="empty">{{ perpError }}</div>
      <template v-else-if="perp && perp.rows.length">
        <div class="tk-metrics tk-dp-metrics">
          <div class="tk-metric">
            <span>暗盘最新价（24/7）</span>
            <b>{{ money(perpSummary.close) }}</b>
            <small>美股收盘 {{ money(perpSummary.stockClose) }} · 偏离 {{ fmtSigned(perpSummary.premium, 2, '%') }}</small>
          </div>
          <div class="tk-metric">
            <span>24h 成交额</span>
            <b>{{ usdCompact(perpSummary.dayNtlVlm) }}</b>
            <small>标记价 {{ money(perpSummary.markPx) }} · 预言机 {{ money(perpSummary.oraclePx) }}</small>
          </div>
          <div class="tk-metric">
            <span>未平仓量</span>
            <b>{{ shares(perpSummary.openInterest) }}</b>
            <small>约 {{ usdCompact(perpSummary.openInterestNotional) }} 名义</small>
          </div>
          <div class="tk-metric">
            <span>24/7 覆盖</span>
            <b>{{ perpSummary.count || 0 }} 根日K</b>
            <small>其中周末 {{ perpSummary.weekendBars || 0 }} 根 · 资金费率 {{ fmtFunding(perpSummary.funding) }}</small>
          </div>
        </div>

        <TrackPerpChart class="tk-dp-chart" :rows="perp.rows" :loading="perpLoading" height="20rem" />

        <div class="table-wrap tk-dp-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>日期</th>
                <th class="num">暗盘收盘</th>
                <th class="num">成交量</th>
                <th class="num">成交额</th>
                <th class="num">美股收盘</th>
                <th class="num">偏离</th>
                <th>盘</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in perpRecent" :key="row.date">
                <td class="mono">{{ row.date }}</td>
                <td class="num">{{ money(row.close) }}</td>
                <td class="num">{{ shares(row.volume) }}</td>
                <td class="num">{{ usdCompact(row.notional) }}</td>
                <td class="num">{{ row.stockClose != null ? money(row.stockClose) : '—' }}</td>
                <td class="num" :class="row.premium >= 0 ? 'tk-up' : 'tk-down'">
                  {{ row.premium != null ? fmtSigned(row.premium, 2, '%') : '—' }}
                </td>
                <td>
                  <span v-if="row.weekend" class="tk-perp-weekend">周末</span>
                  <span v-else class="dim">常规</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="perp.rows.length > 12" class="tk-dp-toggle">
          <button class="btn btn-ghost btn-xs" @click="showAllPerp = !showAllPerp">
            {{ showAllPerp ? '只看最近 12 天' : `展开全部 ${perp.rows.length} 天历史日K` }}
          </button>
        </div>

        <p v-if="perp.warning" class="tk-dp-warning">{{ perp.warning }}</p>
        <p class="tk-dp-note">{{ perp.note }}</p>
      </template>
      <div v-else class="empty">
        <p>暂无 24 小时永续合约数据。</p>
        <p v-if="perp?.warning" class="tk-dp-warning">{{ perp.warning }}</p>
      </div>

      <template #footer>
        <span v-if="perp && perp.rows.length">
          {{ perpSummary.first }} ~ {{ perpSummary.last }} · 共 {{ perpSummary.count || 0 }} 个 UTC 自然日（已全部同步）
        </span>
        <span v-else>数据来源：Hyperliquid Info API（HIP-3）</span>
        <span>暗盘按 UTC 自然日连续交易，与美股自然日不对齐</span>
      </template>
    </PanelCard>

    <PanelCard
      v-if="viewTab === 'track' && detail && !detail.pending && detail.item.market === 'US'"
      title="场外成交占比（FINRA Reg SHO）"
      subtitle="FINRA Reg SHO 日频场外(TRF/ADF)成交；含 ATS 暗池与批发商/其他场外成交，不等同于单一暗池"
    >
      <template #titleExtra>
        <span class="chip blue">FINRA</span>
      </template>
      <template #actions>
        <span v-if="darkpoolSummary.date" class="chip">数据截至 {{ darkpoolSummary.date }}</span>
        <a class="btn btn-ghost btn-xs" :href="`/api/track/darkpool/export.csv?code=${detail.item.code}`">
          导出 CSV
        </a>
        <button class="btn btn-ghost btn-xs" :disabled="darkpoolLoading" @click="refreshDarkpool">
          <span v-if="darkpoolLoading" class="btn-spin"></span>
          {{ darkpoolLoading ? '刷新中…' : '刷新暗盘' }}
        </button>
      </template>

      <div v-if="darkpoolLoading && !darkpool" class="empty">正在读取 FINRA 场外数据…</div>
      <div v-else-if="darkpoolError" class="empty">{{ darkpoolError }}</div>
      <template v-else-if="darkpool && darkpool.rows.length">
        <div class="tk-metrics tk-dp-metrics">
          <div class="tk-metric">
            <span>最新场外成交量</span>
            <b>{{ shares(darkpoolSummary.offVolume) }}</b>
            <small>占当日成交量 {{ pctText(darkpoolSummary.offShare) }}</small>
          </div>
          <div class="tk-metric">
            <span>场外短售占比</span>
            <b>{{ pctText(darkpoolSummary.shortRatio) }}</b>
            <small>场外短售量 {{ shares(darkpoolSummary.shortVolume) }}</small>
          </div>
          <div class="tk-metric">
            <span>5 日均场外占比</span>
            <b>{{ pctText(darkpoolSummary.avgOffShare5) }}</b>
            <small>最新较均值 {{ diffPp(darkpoolSummary.offShare, darkpoolSummary.avgOffShare5) }}</small>
          </div>
          <div class="tk-metric">
            <span>5 日均场外短售占比</span>
            <b>{{ pctText(darkpoolSummary.avgShortRatio5) }}</b>
            <small>最新较均值 {{ diffPp(darkpoolSummary.shortRatio, darkpoolSummary.avgShortRatio5) }}</small>
          </div>
        </div>

        <TrackDarkpoolChart
          class="tk-dp-chart"
          :rows="darkpool.rows"
          :loading="darkpoolLoading"
          height="17rem"
        />

        <div class="table-wrap tk-dp-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>日期</th>
                <th class="num">场外成交量</th>
                <th class="num">场外占比</th>
                <th class="num">场外短售量</th>
                <th class="num">短售占比</th>
                <th class="num">当日总成交量</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in darkpoolVisible" :key="row.date">
                <td class="mono">{{ row.date }}</td>
                <td class="num">{{ shares(row.totalVolume) }}</td>
                <td class="num">{{ pctText(row.offShare) }}</td>
                <td class="num">{{ shares(row.shortVolume) }}</td>
                <td class="num">{{ pctText(row.shortRatio) }}</td>
                <td class="num">{{ shares(row.dailyVolume) }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="darkpoolRows.length > 12" class="tk-dp-toggle">
          <button class="btn btn-ghost btn-xs" @click="showAllDarkpool = !showAllDarkpool">
            {{ showAllDarkpool ? '只看最近 12 天' : `展开全部 ${darkpoolRows.length} 天` }}
          </button>
        </div>

        <p v-if="darkpool.warning" class="tk-dp-warning">{{ darkpool.warning }}</p>
        <p class="tk-dp-note">{{ darkpool.note }}</p>
      </template>
      <div v-else class="empty">
        <p>暂无场外（暗盘）数据。</p>
        <p v-if="darkpool?.warning" class="tk-dp-warning">{{ darkpool.warning }}</p>
      </div>

      <template #footer>
        <span v-if="darkpool && darkpool.rows.length">
          {{ darkpoolVisible.length }} / {{ darkpoolSummary.count || 0 }} 个交易日明细
        </span>
        <span v-else>数据来源：FINRA Reg SHO Daily</span>
        <span>FINRA 通常于美东 18:00 后发布当日数据</span>
      </template>
    </PanelCard>

    <PanelCard
      v-if="viewTab === 'screener'"
      title="全市场选股"
      subtitle="按固定规则从沪深主板 + 双创的候选池里筛出可纳入跟踪的标的"
    >
      <ScreenerPanel kind="roi" :tabs="true" />
    </PanelCard>

    <div v-if="viewTab === 'track' && detail" class="grid-12">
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
