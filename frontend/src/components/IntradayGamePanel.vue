<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import PanelCard from './PanelCard.vue'
import IntradayTChart from './charts/IntradayTChart.vue'
import { computeTIndicator, DEFAULT_PARAMS, PARAM_NOTES } from '../utils/tIndicator'
import { fmtSigned } from '../utils/format'

const { push } = useToast()

const watchlist = ref([])
const localDays = ref([])
const syncing = ref(false)
const selected = ref('')
const manualCode = ref('')
const payload = ref(null)
const forecast = ref(null)
const draft = ref(null)
const adopting = ref(false)
const date = ref('')
const loading = ref(false)
const errorText = ref('')

const params = reactive({
  sigMode: DEFAULT_PARAMS.sigMode,
  qHold: DEFAULT_PARAMS.qHold,
  buyPrice: 0,
  buyTime: DEFAULT_PARAMS.buyTime,
  aggrQuantile: DEFAULT_PARAMS.aggrQuantile,
})

const cursor = ref(0)
const playing = ref(false)
const speed = ref(4)
const speeds = [1, 2, 4, 8, 16]
let timer = null

const dates = computed(() => payload.value?.dates || [])
const session = computed(
  () => (payload.value?.sessions || []).find((item) => item.date === date.value) || null,
)
const bars = computed(() => session.value?.bars || [])
const preClose = computed(() => session.value?.preClose || 0)
const maxIndex = computed(() => Math.max(0, bars.value.length - 1))

const result = computed(() =>
  computeTIndicator(bars.value, {
    sigMode: Number(params.sigMode),
    qHold: Number(params.qHold),
    buyPrice: Number(params.buyPrice) || 0,
    buyTime: Number(params.buyTime) || DEFAULT_PARAMS.buyTime,
    aggrQuantile: Number(params.aggrQuantile) || DEFAULT_PARAMS.aggrQuantile,
  }),
)
const series = computed(() => result.value.series || {})

const current = computed(() => {
  const index = Math.min(cursor.value, maxIndex.value)
  const bar = bars.value[index] || null
  if (!bar) return null
  const close = bar.close
  const change = preClose.value > 0 ? (close / preClose.value - 1) * 100 : null
  return {
    index,
    time: bar.time,
    close,
    avg: series.value.avg?.[index] ?? null,
    tx: series.value.tx?.[index] ?? null,
    change,
    sell: series.value.qhas?.[index] ? series.value.qshow?.[index] ?? null : null,
    absorb: series.value.shas?.[index] ? series.value.sshow?.[index] ?? null : null,
    sellLocked: Boolean(series.value.qdone?.[index]),
    absorbLocked: Boolean(series.value.sdone?.[index]),
    peak: series.value.qhas?.[index] ? series.value.peak?.[index] ?? null : null,
    trough: series.value.shas?.[index] ? series.value.trough?.[index] ?? null : null,
  }
})

// A 股剩余交易分钟：09:30-11:30 / 13:00-15:00 共 240 分钟
function remainingMinutes(timeText) {
  const text = String(timeText || '')
  const hour = Number(text.slice(0, 2))
  const minute = Number(text.slice(3, 5))
  if (!Number.isFinite(hour) || !Number.isFinite(minute)) return 240
  const stamp = hour * 60 + minute
  const morningOpen = 9 * 60 + 30
  const morningClose = 11 * 60 + 30
  const afternoonOpen = 13 * 60
  const afternoonClose = 15 * 60
  let elapsed
  if (stamp <= morningOpen) elapsed = 0
  else if (stamp <= morningClose) elapsed = stamp - morningOpen
  else if (stamp < afternoonOpen) elapsed = morningClose - morningOpen
  else if (stamp <= afternoonClose) elapsed = morningClose - morningOpen + (stamp - afternoonOpen)
  else elapsed = 240
  return Math.max(0, 240 - elapsed)
}

const PHASE_LABEL = {
  above: '区间上方 · 等回落',
  in: '区间内 · 买点已现',
  below: '已跌穿 · 区间失守',
  unknown: '数据不足',
}

// 买入区间锚定的做 T 预测：按重播所在分钟取当下口径
const zone = computed(() => {
  const data = forecast.value
  if (!data) return null
  const plan = data.plan || {}
  const result = data.forecast || null
  const levels = result?.levels || {}
  if (!result || result.reason) {
    return {
      reason: result?.reason || '暂无预测',
      plan,
      hasPlan: Boolean(plan.buyLow || plan.buyHigh),
    }
  }
  const index = Math.min(cursor.value, maxIndex.value)
  const s = result.series || {}
  const close = s.close?.[index] ?? null
  const reachKeys = { buyHigh: 'reachHigh', buyLow: 'reachLow', addPrice: 'reachAdd' }
  const etaKeys = { buyHigh: 'etaHigh', buyLow: 'etaLow', addPrice: 'etaAdd' }
  const rows = []
  const push = (key, label, value) => {
    if (value === null || value === undefined) return
    const touchIndex = result.firstTouch?.[key]
    const touched = touchIndex !== null && touchIndex !== undefined && touchIndex <= index
    rows.push({
      key,
      label,
      price: value,
      distPct: close ? ((value - close) / close) * 100 : null,
      reach: s[reachKeys[key]]?.[index] ?? null,
      eta: s[etaKeys[key]]?.[index] ?? null,
      touched,
      firstTouchTime: touched ? bars.value[touchIndex]?.time || null : null,
    })
  }
  push('buyHigh', '区间上沿', levels.buyHigh)
  push('buyLow', '区间下沿', levels.buyLow)
  push('addPrice', '加仓深水价', levels.addPrice)
  const phase = s.phase?.[index] ?? 'unknown'
  return {
    reason: null,
    plan,
    levels,
    phase,
    remaining: remainingMinutes(bars.value[index]?.time),
    phaseLabel: PHASE_LABEL[phase] || PHASE_LABEL.unknown,
    pull: s.pull?.[index] ?? null,
    close,
    tBuy: s.tBuy?.[index] ?? null,
    tSell: s.tSell?.[index] ?? null,
    netBp: s.netBp?.[index] ?? null,
    invalid: Boolean(s.invalid?.[index]),
    rows,
  }
})

const buyCount = computed(() => (result.value.signals || []).filter((item) => item.type === 'buy').length)
const sellCount = computed(
  () => (result.value.signals || []).filter((item) => item.type === 'sell').length,
)
const touchCount = computed(() => (result.value.touches || []).length)

const visibleSignals = computed(() =>
  (result.value.signals || [])
    .filter((item) => item.index <= cursor.value)
    .slice()
    .reverse(),
)

const latestBuyIndex = computed(() => {
  const items = (result.value.signals || []).filter(
    (item) => item.type === 'buy' && item.index <= cursor.value,
  )
  return items.length ? items[items.length - 1].index : -1
})
const latestSellIndex = computed(() => {
  const items = (result.value.signals || []).filter(
    (item) => item.type === 'sell' && item.index <= cursor.value,
  )
  return items.length ? items[items.length - 1].index : -1
})

function signalTarget(signal) {
  return signal.type === 'buy'
    ? series.value.qshow?.[signal.index] ?? null
    : series.value.sshow?.[signal.index] ?? null
}

function currentTarget(signal) {
  return signal.type === 'buy'
    ? series.value.qshow?.[cursor.value] ?? null
    : series.value.sshow?.[cursor.value] ?? null
}

function signalState(signal) {
  if (signal.type === 'buy') {
    if (signal.index !== latestBuyIndex.value) return '已被新买点取代'
    return series.value.qdone?.[cursor.value] ? '已触及 · 锁价' : '当前有效'
  }
  if (signal.index !== latestSellIndex.value) return '已被新逃点取代'
  return series.value.sdone?.[cursor.value] ? '已触及 · 锁价' : '当前有效'
}

// 买后估卖（激进极值口径）的当分钟代入
const buyMath = computed(() => {
  const s = series.value
  const index = cursor.value
  if (!s.qhas?.[index]) return null
  const entry = s.qent?.[index]
  const avg0 = s.qav0?.[index]
  const avg = s.qav?.[index]
  const gap = s.qgap?.[index]
  const rngMean = s.qrng?.[index]
  const rngP80 = s.rngP80?.[index]
  const rngMax = s.rngMax?.[index]
  const str = s.qstr?.[index]
  const base = s.qbase?.[index]
  const peak = s.peak?.[index]
  const t1 = s.qtgt1?.[index]
  const t2 = s.qtgt2?.[index]
  const t3 = s.qtgt3?.[index]
  if (
    [entry, avg0, avg, gap, rngP80, rngMax, str, base, peak].some(
      (value) => value === null || value === undefined,
    )
  ) {
    return null
  }
  return {
    entry,
    avgRef: (avg0 + avg) / 2,
    gap,
    rngMean,
    rngP80,
    rngMax,
    str,
    base,
    peak,
    t1,
    t2,
    t3,
    target: s.qshow?.[index] ?? null,
    locked: Boolean(s.qdone?.[index]),
  }
})

// 逃后估吸（激进极值口径）的当分钟代入
const sellMath = computed(() => {
  const s = series.value
  const index = cursor.value
  if (!s.shas?.[index]) return null
  const entry = s.sent?.[index]
  const avg0 = s.sav0?.[index]
  const avg = s.sav?.[index]
  const gap = s.sgap?.[index]
  const rngMean = s.srng?.[index]
  const rngP80 = s.srngP80?.[index]
  const rngMax = s.srngMax?.[index]
  const str = s.sstr?.[index]
  const base = s.sbase?.[index]
  const trough = s.trough?.[index]
  const t1 = s.stgt1?.[index]
  const t2 = s.stgt2?.[index]
  const t3 = s.stgt3?.[index]
  if (
    [entry, avg0, avg, gap, rngP80, rngMax, str, base, trough].some(
      (value) => value === null || value === undefined,
    )
  ) {
    return null
  }
  return {
    entry,
    avgRef: (avg0 + avg) / 2,
    gap,
    rngMean,
    rngP80,
    rngMax,
    str,
    base,
    trough,
    t1,
    t2,
    t3,
    target: s.sshow?.[index] ?? null,
    locked: Boolean(s.sdone?.[index]),
  }
})

function price(value, digits = 3) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function stop() {
  playing.value = false
  if (timer) {
    window.clearInterval(timer)
    timer = null
  }
}

function startTimer() {
  if (timer) window.clearInterval(timer)
  timer = window.setInterval(() => {
    if (cursor.value >= maxIndex.value) {
      stop()
      return
    }
    cursor.value += 1
  }, Math.max(30, Math.round(1000 / speed.value)))
}

function play() {
  if (!bars.value.length) return
  if (cursor.value >= maxIndex.value) cursor.value = 0
  playing.value = true
  startTimer()
}

function togglePlay() {
  if (playing.value) stop()
  else play()
}

function showWholeDay() {
  stop()
  cursor.value = maxIndex.value
}

function replayFromStart() {
  stop()
  cursor.value = 0
  play()
}

watch(speed, () => {
  if (playing.value) startTimer()
})

watch(
  [
    bars,
    () => params.sigMode,
    () => params.qHold,
    () => params.buyPrice,
    () => params.buyTime,
    () => params.aggrQuantile,
  ],
  () => {
    if (cursor.value > maxIndex.value) cursor.value = maxIndex.value
  },
)

async function loadWatchlist() {
  try {
    const data = await api.get('/api/intraday/watchlist')
    watchlist.value = data.items || []
  } catch (error) {
    watchlist.value = []
  }
}

async function loadHistory() {
  try {
    const data = await api.get('/api/intraday/history')
    localDays.value = data.dates || []
  } catch (error) {
    localDays.value = []
  }
}

async function syncHistory() {
  syncing.value = true
  try {
    const data = await api.post('/api/intraday/sync', {})
    await loadHistory()
    const okCount = (data.results || []).filter((item) => item.ok).length
    push(`已同步 ${okCount} 只标的的分时`, 'success')
    // 同步后重载当前标的，让新增的历史日期出现在下拉里
    if (selected.value) await loadSeries(selected.value)
  } catch (error) {
    push(error.message, 'error')
  } finally {
    syncing.value = false
  }
}

async function loadDraft(code) {
  const target = String(code || '').trim()
  if (!target) {
    draft.value = null
    return
  }
  try {
    draft.value = await api.get('/api/track/draft', { code: target })
  } catch (error) {
    draft.value = null
  }
}

async function loadForecast(code, day) {
  const target = String(code || '').trim()
  if (!target) {
    forecast.value = null
    return
  }
  try {
    const data = await api.get('/api/intraday/forecast', { code: target, date: day || '' })
    forecast.value = data
    // 没有买入区间时，把指标建议的区间一并取来，等用户拍板
    if (String(data.forecast?.reason || '').includes('买入区间')) {
      await loadDraft(target)
    } else {
      draft.value = null
    }
  } catch (error) {
    forecast.value = null
  }
}

// 采用指标建议的买入区间：明确写进买卖计划，之后分时预测才有锚
async function adoptDraft() {
  const plan = draft.value
  if (!plan) return
  const text = `采用指标建议的买入区间 ${plan.buyLow} ~ ${plan.buyHigh}？会写入买卖计划。`
  if (!window.confirm(text)) return
  adopting.value = true
  try {
    await api.post('/api/track/save', {
      code: plan.code,
      buy_low: plan.buyLow,
      buy_high: plan.buyHigh,
      add_price: plan.addPrice,
      target1: plan.target1,
      target2: plan.target2,
      stop_price: plan.stop,
      plan_position: plan.planPosition,
    })
    push('已写入建议买入区间', 'success')
    await loadForecast(selected.value, date.value)
  } catch (error) {
    push(error.message, 'error')
  } finally {
    adopting.value = false
  }
}

async function loadSeries(code) {
  const target = String(code || '').trim()
  if (!target) return
  stop()
  loading.value = true
  errorText.value = ''
  try {
    const data = await api.get('/api/intraday/series', { code: target, days: 5 })
    payload.value = data
    selected.value = data.code
    const list = data.dates || []
    // 日期倒序（最新在前），默认停在最新一天
    date.value = list.length ? list[0] : ''
    cursor.value = Math.max(0, (session.value?.bars?.length || 1) - 1)
    await loadForecast(data.code, date.value)
  } catch (error) {
    payload.value = null
    errorText.value = error.message
    push(error.message, 'error')
  } finally {
    loading.value = false
  }
}

function loadManual() {
  const code = manualCode.value.trim()
  if (!code) {
    errorText.value = '请输入股票代码'
    return
  }
  loadSeries(code)
}

function onDateChange() {
  stop()
  cursor.value = Math.max(0, (bars.value.length || 1) - 1)
  loadForecast(selected.value, date.value)
}

onMounted(async () => {
  await Promise.all([loadWatchlist(), loadHistory()])
  if (!watchlist.value.length) return
  // 默认先看 A 股：指标按 A 股分时（241 点、含分时均价）设计
  const preferred =
    watchlist.value.find((item) => ['SH', 'SZ', 'BJ'].includes(item.market)) || watchlist.value[0]
  await loadSeries(preferred.code)
})

onBeforeUnmount(stop)
</script>

<template>
  <div class="ig">
    <PanelCard title="分时博弈" subtitle="日内分时做 T · V2.5 动态估价 · 回看与重播">
      <template #actions>
        <span v-if="payload" class="chip teal">{{ payload.sourceLabel }}</span>
        <span v-if="payload?.board" class="chip">{{ payload.board }}</span>
        <span v-if="payload?.localDates" class="chip amber">本地 {{ payload.localDates }} 日</span>
      </template>

      <div class="ig-controls">
        <div class="field">
          <div class="field-head">
            <span class="field-label">长期跟踪标的</span>
            <span class="tiny dim">{{ watchlist.length }} 只</span>
          </div>
          <select class="tk-input" v-model="selected" @change="loadSeries(selected)">
            <option value="">选择跟踪标的…</option>
            <option v-for="item in watchlist" :key="item.code" :value="item.code">
              {{ item.name }}（{{ item.code }}）
            </option>
          </select>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">手动输入代码</span>
          </div>
          <div class="ig-inline">
            <input
              v-model="manualCode"
              class="tk-input"
              placeholder="688126 / 01164 / AAPL"
              @keyup.enter="loadManual"
            />
            <button class="btn btn-sm" @click="loadManual">加载</button>
          </div>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">交易日</span>
            <span class="tiny dim">近 {{ dates.length }} 日</span>
          </div>
          <select class="tk-input" v-model="date" @change="onDateChange">
            <option v-for="item in dates" :key="item" :value="item">{{ item }}</option>
          </select>
          <div class="field-hint">
            在线接口只保留最近 5 个交易日（东财 / 腾讯 / 新浪都一样）。点「同步历史分时」
            把每天的分时落进本地库，天数会一天天累积，之后就能回看任意往日；行情源全挂时也会自动回退到本地数据。
          </div>
        </div>
      </div>

      <div class="ig-inline ig-history-bar">
        <button class="btn btn-sm" :disabled="syncing" @click="syncHistory">
          {{ syncing ? '同步中…' : '同步历史分时' }}
        </button>
        <span class="tiny dim">
          本地已落库 {{ localDays.length }} 个交易日<template v-if="localDays.length">
            · 最近 {{ localDays[0] }}</template
          >
        </span>
      </div>

      <div class="ig-controls">
        <div class="field">
          <div class="field-head">
            <span class="field-label">信号口径 SIGMODE</span>
          </div>
          <div class="segmented">
            <button :class="{ active: params.sigMode === 0 }" @click="params.sigMode = 0">
              灰区首点
            </button>
            <button :class="{ active: params.sigMode === 1 }" @click="params.sigMode = 1">
              V2.4 确认点
            </button>
          </div>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">触及后 QHOLD</span>
          </div>
          <div class="segmented">
            <button :class="{ active: params.qHold === 1 }" @click="params.qHold = 1">
              首次触及锁价
            </button>
            <button :class="{ active: params.qHold === 0 }" @click="params.qHold = 0">
              继续动态估价
            </button>
          </div>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">手工买点（可选）</span>
          </div>
          <div class="ig-inline">
            <input
              v-model.number="params.buyPrice"
              class="tk-input tk-input-sm"
              type="number"
              min="0"
              step="0.01"
              placeholder="买价"
            />
            <input
              v-model.number="params.buyTime"
              class="tk-input tk-input-sm"
              type="number"
              step="1"
              placeholder="1005"
            />
          </div>
          <div class="field-hint">买价大于 0 时改用手工买点，时间形如 10:05 填 1005</div>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">极值分位</span>
            <span class="tiny dim">{{ Math.round(params.aggrQuantile * 100) }}%</span>
          </div>
          <input
            v-model.number="params.aggrQuantile"
            class="tk-input"
            type="number"
            min="0.5"
            max="0.99"
            step="0.05"
          />
          <div class="field-hint">上冲 / 下探距离取的高分位，越高越激进</div>
        </div>
      </div>

      <div v-if="errorText" class="error-banner">
        <strong>加载失败：</strong>{{ errorText }}
      </div>
    </PanelCard>

    <PanelCard
      title="分时图 · 重播"
      :subtitle="payload ? `${payload.name}（${payload.code}）· ${date} · 每点一分钟` : '选择标的后加载当日分时'"
    >
      <template #actions>
        <span class="chip">{{ bars.length }} 点</span>
        <span class="chip red">买 {{ buyCount }}</span>
        <span class="chip green">逃 {{ sellCount }}</span>
        <span class="chip amber">触及 {{ touchCount }}</span>
      </template>

      <div class="ig-replay">
        <button class="btn btn-sm" @click="togglePlay">
          {{ playing ? '暂停' : cursor >= maxIndex ? '从头重播' : '继续' }}
        </button>
        <button class="btn btn-sm btn-ghost" @click="replayFromStart">重播</button>
        <button class="btn btn-sm btn-ghost" @click="showWholeDay">整日</button>
        <div class="segmented ig-speed">
          <button
            v-for="item in speeds"
            :key="item"
            :class="{ active: speed === item }"
            @click="speed = item"
          >
            {{ item }}×
          </button>
        </div>
        <input
          v-model.number="cursor"
          class="ig-progress"
          type="range"
          min="0"
          :max="maxIndex"
          step="1"
        />
        <span class="mono ig-clock">{{ current?.time || '--:--' }}</span>
      </div>

      <IntradayTChart
        :bars="bars"
        :result="result"
        :forecast="forecast?.forecast || null"
        :cursor="cursor"
        :pre-close="preClose"
        height="33rem"
        :loading="loading"
      />

      <div class="ig-legend">
        <span><i class="ig-swatch" style="background: var(--md-sys-color-primary)"></i>价格</span>
        <span><i class="ig-swatch" style="background: var(--amber)"></i>分时均价</span>
        <span><i class="ig-swatch" style="background: #e03131"></i>买 / 吸</span>
        <span><i class="ig-swatch" style="background: #0b8a4b"></i>逃 / 卖</span>
        <span><i class="ig-swatch ig-dashed"></i>买基准 / 逃基准</span>
        <span><i class="ig-swatch" style="background: #ffcc66"></i>趋势线 TX</span>
        <span><i class="ig-swatch" style="background: #909090"></i>灰区观察柱</span>
        <span><i class="ig-swatch" style="background: #4040ff"></i>低位确认柱</span>
        <span><i class="ig-swatch" style="background: #66cc44"></i>高位确认柱</span>
        <span v-if="zone && !zone.reason"><i class="ig-swatch" style="background: var(--teal)"></i>买入区间</span>
        <span v-if="zone && !zone.reason"><i class="ig-swatch ig-dashed"></i>可达走廊 / 卖价锚</span>
      </div>

      <div v-if="current" class="ig-now">
        <div>
          <span>时间</span>
          <strong class="mono">{{ current.time }}</strong>
        </div>
        <div>
          <span>现价</span>
          <strong class="mono">{{ price(current.close) }}</strong>
        </div>
        <div>
          <span>均价</span>
          <strong class="mono">{{ price(current.avg) }}</strong>
        </div>
        <div>
          <span>涨跌</span>
          <strong class="mono" :class="current.change >= 0 ? 'negative' : 'positive'">
            {{ current.change === null ? '—' : fmtSigned(current.change, 2, '%') }}
          </strong>
        </div>
        <div>
          <span>趋势 TX</span>
          <strong class="mono">{{ price(current.tx, 1) }}</strong>
        </div>
        <div>
          <span>卖{{ current.sellLocked ? '（锁价）' : '' }}</span>
          <strong class="mono positive">{{ price(current.sell) }}</strong>
        </div>
        <div>
          <span>吸{{ current.absorbLocked ? '（锁价）' : '' }}</span>
          <strong class="mono negative">{{ price(current.absorb) }}</strong>
        </div>
        <div>
          <span>买后最高</span>
          <strong class="mono">{{ price(current.peak) }}</strong>
        </div>
        <div>
          <span>逃后最低</span>
          <strong class="mono">{{ price(current.trough) }}</strong>
        </div>
      </div>

      <template #footer>
        <span>重播只推进到当前分钟，信号与目标价按已出现的分钟实时给出；纵轴按整日区间固定。</span>
        <span v-if="preClose > 0" class="mono">昨收 {{ preClose.toFixed(2) }}</span>
      </template>
    </PanelCard>

    <PanelCard
      title="买入区间锚定 · 做 T 价格预测"
      subtitle="以买卖计划里的下一次买入区间为价格锚：触发档位、今日可达概率与扣费后净空间"
    >
      <template #actions>
        <span v-if="zone && !zone.reason" class="chip teal">{{ zone.phaseLabel }}</span>
        <span v-if="zone?.invalid" class="chip red">区间失守</span>
      </template>

      <p v-if="!zone" class="dim">加载预测…</p>

      <div v-else-if="zone.reason" class="ig-zone-empty">
        <p>{{ zone.reason }}</p>
        <p class="dim">
          在「长期跟踪」里给这只标的设定买入区间（买入上沿 / 买入下沿 / 加仓价），
          分时做 T 的价格预测才有锚。
        </p>
        <div v-if="draft" class="ig-zone-suggest">
          <div class="ig-zone-head">
            <span>指标建议区间</span>
            <strong class="mono">{{ price(draft.buyLow) }} ~ {{ price(draft.buyHigh) }}</strong>
          </div>
          <div class="ig-zone-meta">
            <span>加仓深水价</span>
            <b class="mono">{{ price(draft.addPrice) }}</b>
          </div>
          <div class="ig-zone-meta">
            <span>目标一 / 目标二</span>
            <b class="mono">{{ price(draft.target1) }} / {{ price(draft.target2) }}</b>
          </div>
          <div class="ig-zone-meta">
            <span>止损</span>
            <b class="mono">{{ price(draft.stop) }}</b>
          </div>
          <button class="btn btn-sm btn-primary" :disabled="adopting" @click="adoptDraft">
            {{ adopting ? '写入中…' : '采用建议区间并保存' }}
          </button>
        </div>
      </div>

      <template v-else>
        <div class="ig-zone-grid">
          <div v-for="row in zone.rows" :key="row.key" class="ig-zone-card" :class="{ hit: row.touched }">
            <div class="ig-zone-head">
              <span>{{ row.label }}</span>
              <strong class="mono">{{ price(row.price) }}</strong>
            </div>
            <div class="ig-zone-meta">
              <span>距现价</span>
              <b class="mono">{{ fmtSigned(row.distPct, 2, '%') }}</b>
            </div>
            <div class="ig-zone-meta">
              <span>今日可达</span>
              <b class="mono">{{ row.reach === null ? '—' : (row.reach * 100).toFixed(0) + '%' }}</b>
            </div>
            <div class="ig-zone-meta">
              <span v-if="row.touched" class="ig-zone-hit">已触及 {{ row.firstTouchTime || '—' }}</span>
              <span v-else class="dim">
                {{
                  row.eta === null
                    ? '—'
                    : row.eta > zone.remaining
                      ? '今日难达'
                      : '预计 ' + Math.round(row.eta) + ' 分钟'
                }}
              </span>
            </div>
          </div>
        </div>

        <div class="ig-zone-decision">
          <div>
            <span>做 T 买价锚</span>
            <strong class="mono">{{ price(zone.tBuy) }}</strong>
          </div>
          <div>
            <span>做 T 卖价锚</span>
            <strong class="mono">{{ price(zone.tSell) }}</strong>
          </div>
          <div>
            <span>扣费后净空间</span>
            <strong class="mono" :class="zone.netBp > 0 ? 'positive' : 'negative'">
              {{ zone.netBp === null ? '—' : zone.netBp.toFixed(0) + ' bp' }}
            </strong>
          </div>
          <div>
            <span>回归压力</span>
            <strong class="mono">
              {{ zone.pull === null ? '—' : (zone.pull * 100).toFixed(0) + '%' }}
            </strong>
          </div>
        </div>

        <p class="ig-zone-note">
          买价锚取自买入区间：区间上方等回落接上沿，区间内就现价接，跌穿后只在加仓深水价接。
          卖价锚 = 区间上沿 + 区间宽度 × (0.5 + 0.5 × 回归压力)，再受目标一与当日可达走廊约束。
          触及概率用布朗桥近似，剩余时间按 A 股 240 分钟交易时钟折算；净空间已扣双边费用与滑点 20bp。
        </p>
      </template>
    </PanelCard>

    <PanelCard title="当前估价代入" subtitle="用重播所在分钟的数据代入激进极值公式">
      <div class="ig-math-grid">
        <div class="ig-math">
          <h3>买后估卖</h3>
          <template v-if="buyMath">
            <div class="ig-math-row">
              <span>买基准 QENT</span>
              <strong class="mono">{{ price(buyMath.entry) }}</strong>
            </div>
            <div class="ig-math-row">
              <span>均价参考（信号时与当前均价的平均）</span>
              <strong class="mono">{{ price(buyMath.avgRef) }}</strong>
            </div>
            <div class="ig-math-row">
              <span>回归空间（均价参考 − 买基准）</span>
              <strong class="mono">{{ price(buyMath.gap) }}</strong>
            </div>
            <div class="ig-math-row">
              <span>上冲幅度 均值 / {{ Math.round(params.aggrQuantile * 100) }}% 分位 / 最大</span>
              <strong class="mono">
                {{ price(buyMath.rngMean, 4) }} / {{ price(buyMath.rngP80, 4) }} /
                {{ price(buyMath.rngMax, 4) }}
              </strong>
            </div>
            <div class="ig-math-row">
              <span>反弹强度 QSTR</span>
              <strong class="mono">{{ (buyMath.str * 100).toFixed(0) }}%</strong>
            </div>
            <div class="ig-math-row">
              <span>买后已实现最高</span>
              <strong class="mono">{{ price(buyMath.peak) }}</strong>
            </div>
            <div class="ig-math-formula">
              T1 理论极值 = {{ price(buyMath.entry) }} + {{ price(buyMath.gap) }} × (1.00 + 0.50 ×
              {{ buyMath.str.toFixed(2) }}) + {{ price(buyMath.rngP80, 4) }} × (0.45 + 0.35 ×
              {{ buyMath.str.toFixed(2) }}) = <strong>{{ price(buyMath.t1, 4) }}</strong>
            </div>
            <div class="ig-math-formula">
              T2 极值上沿 = {{ price(buyMath.base) }} + {{ price(buyMath.rngMax, 4) }} × (0.85 + 0.45 ×
              {{ buyMath.str.toFixed(2) }}) = <strong>{{ price(buyMath.t2, 4) }}</strong>
            </div>
            <div class="ig-math-formula">
              T3 已实现极值外推 = {{ price(buyMath.peak) }} + {{ price(buyMath.rngMax, 4) }} × (0.30 + 0.30
              × {{ buyMath.str.toFixed(2) }}) = <strong>{{ price(buyMath.t3, 4) }}</strong>
            </div>
            <div class="ig-math-result">
              <span>卖 = max(T1, T2, T3)，按 QSTEP 取整</span>
              <strong class="mono">{{ price(buyMath.target) }}</strong>
              <small v-if="buyMath.locked" class="chip amber">已触及 · 锁价</small>
            </div>
          </template>
          <p v-else class="dim">当前分钟还没有出现买信号。</p>
        </div>

        <div class="ig-math">
          <h3>逃后估吸</h3>
          <template v-if="sellMath">
            <div class="ig-math-row">
              <span>逃基准 SENT</span>
              <strong class="mono">{{ price(sellMath.entry) }}</strong>
            </div>
            <div class="ig-math-row">
              <span>均价参考（信号时与当前均价的平均）</span>
              <strong class="mono">{{ price(sellMath.avgRef) }}</strong>
            </div>
            <div class="ig-math-row">
              <span>回落空间（逃基准 − 均价参考）</span>
              <strong class="mono">{{ price(sellMath.gap) }}</strong>
            </div>
            <div class="ig-math-row">
              <span>下探幅度 均值 / {{ Math.round(params.aggrQuantile * 100) }}% 分位 / 最大</span>
              <strong class="mono">
                {{ price(sellMath.rngMean, 4) }} / {{ price(sellMath.rngP80, 4) }} /
                {{ price(sellMath.rngMax, 4) }}
              </strong>
            </div>
            <div class="ig-math-row">
              <span>回落强度 SSTR</span>
              <strong class="mono">{{ (sellMath.str * 100).toFixed(0) }}%</strong>
            </div>
            <div class="ig-math-row">
              <span>逃后已实现最低</span>
              <strong class="mono">{{ price(sellMath.trough) }}</strong>
            </div>
            <div class="ig-math-formula">
              T1′ 理论极值 = {{ price(sellMath.entry) }} − {{ price(sellMath.gap) }} × (1.00 + 0.50 ×
              {{ sellMath.str.toFixed(2) }}) − {{ price(sellMath.rngP80, 4) }} × (0.45 + 0.35 ×
              {{ sellMath.str.toFixed(2) }}) = <strong>{{ price(sellMath.t1, 4) }}</strong>
            </div>
            <div class="ig-math-formula">
              T2′ 极值下沿 = {{ price(sellMath.base) }} − {{ price(sellMath.rngMax, 4) }} × (0.85 + 0.45 ×
              {{ sellMath.str.toFixed(2) }}) = <strong>{{ price(sellMath.t2, 4) }}</strong>
            </div>
            <div class="ig-math-formula">
              T3′ 已实现极值外推 = {{ price(sellMath.trough) }} − {{ price(sellMath.rngMax, 4) }} × (0.30 +
              0.30 × {{ sellMath.str.toFixed(2) }}) = <strong>{{ price(sellMath.t3, 4) }}</strong>
            </div>
            <div class="ig-math-result">
              <span>吸 = min(T1′, T2′, T3′)，按 QSTEP 取整</span>
              <strong class="mono">{{ price(sellMath.target) }}</strong>
              <small v-if="sellMath.locked" class="chip amber">已触及 · 锁价</small>
            </div>
          </template>
          <p v-else class="dim">当前分钟还没有出现逃信号。</p>
        </div>
      </div>
      <template #footer>
        <span>分位与最大值取自最近最多 30 个 15 分钟窗口的上冲 / 下探距离；样本不足时退回平均绝对变化的三倍近似。</span>
      </template>
    </PanelCard>

    <PanelCard title="信号与目标" subtitle="只列到重播所在分钟为止已出现的信号">
      <div v-if="!visibleSignals.length" class="dim">当前进度内还没有信号。</div>
      <table v-else class="ig-table">
        <thead>
          <tr>
            <th>时间</th>
            <th>信号</th>
            <th>信号价</th>
            <th>信号时目标</th>
            <th>当前目标</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="signal in visibleSignals" :key="signal.type + signal.index">
            <td class="mono">{{ signal.time }}</td>
            <td>
              <span class="chip" :class="signal.type === 'buy' ? 'red' : 'green'">
                {{ signal.type === 'buy' ? '买' : '逃' }}
              </span>
            </td>
            <td class="mono">{{ price(signal.price) }}</td>
            <td class="mono">{{ price(signalTarget(signal)) }}</td>
            <td class="mono">{{ price(currentTarget(signal)) }}</td>
            <td class="tiny">{{ signalState(signal) }}</td>
          </tr>
        </tbody>
      </table>
      <template #footer>
        <span>历史信号旁的目标价是「现在」的预测值，不是当时已知的预测结果；触及与成交是两件事。</span>
      </template>
    </PanelCard>

    <PanelCard title="技术原理" subtitle="日内分时做 T：低吸后估反弹高抛价，逃顶后估回落低吸价 · 激进极值口径">
      <p class="ig-lead">
        指标通过均值回归、历史波动和当前动能，逐步推算参考价格：出现买信号后给出一个「卖」价，出现逃信号后给出一个「吸」价，
        两套目标各自独立更新。目标价采用<b>激进极值口径</b>——估计价格下一次可能摸到的极值位置，而不是最保险的保守价。
      </p>

      <div class="ig-steps">
        <article class="ig-step">
          <svg viewBox="0 0 116 90" role="img" aria-label="价格向均价回归">
            <path d="M5 25 L111 25" stroke="#d99b48" stroke-width="2" stroke-dasharray="4 3" />
            <path
              d="M5 27 L16 39 L29 35 L42 67 L53 79 L65 62 L74 49 L84 51 L96 30 L111 27"
              stroke="#6294c5"
              stroke-width="2.3"
              fill="none"
            />
            <circle cx="53" cy="79" r="4" fill="#fa747c" />
            <path d="M58 68 L96 30" stroke="#55d499" stroke-width="1.5" stroke-dasharray="3 3" />
            <text x="8" y="18" font-size="11" fill="#d99b48">均价线</text>
          </svg>
          <div>
            <h3>① 均值回归</h3>
            <p>价格远离分时均价时，反弹或回落可能向均价附近靠拢。均价与买逃基准的差值决定基本回归空间。</p>
          </div>
        </article>

        <article class="ig-step">
          <svg viewBox="0 0 116 90" role="img" aria-label="多个历史窗口的上冲距离">
            <path
              d="M4 65 L16 26 L26 47 L40 69 L52 34 L64 48 L74 73 L87 24 L100 48 L112 37"
              stroke="#6294c5"
              stroke-width="2"
              fill="none"
            />
            <path
              d="M4 65 L16 26 M40 69 L52 34 M74 73 L87 24"
              stroke="#55d499"
              stroke-width="1.4"
              stroke-dasharray="3 2"
            />
            <g fill="#55d499">
              <circle cx="16" cy="26" r="3" />
              <circle cx="52" cy="34" r="3" />
              <circle cx="87" cy="24" r="3" />
            </g>
          </svg>
          <div>
            <h3>② 历史波动</h3>
            <p>
              最近最多 30 个已结束的 15 分钟窗口，分别统计上冲与下探距离。激进口径不再取均值，而是取高分位与最大值，
              直接把「能冲多远」估到极值位置。
            </p>
          </div>
        </article>

        <article class="ig-step">
          <svg viewBox="0 0 116 90" role="img" aria-label="较强和较弱的上涨动能">
            <path
              d="M8 78 Q30 73 47 63 T105 51"
              stroke="#9299a5"
              stroke-width="2"
              fill="none"
              stroke-dasharray="4 3"
            />
            <path d="M8 78 Q37 71 57 45 T105 15" stroke="#55d499" stroke-width="2.5" fill="none" />
            <text x="79" y="11" font-size="11" fill="#55d499">强</text>
            <text x="92" y="65" font-size="11" fill="#a1afbf">弱</text>
          </svg>
          <div>
            <h3>③ 动能修正</h3>
            <p>趋势线位置与斜率共同形成 0~1 的反弹强度，回落强度为 1 减去反弹强度。动能增强时允许更大的预测距离。</p>
          </div>
        </article>
      </div>

      <div class="ig-formula">
        <div>
          <h4>买后估卖（激进极值）</h4>
          <p class="mono">
            回归空间 = 均价参考 − 买基准<br />
            T1 理论极值 = 买基准 + 回归空间 × (1.00 + 0.50 × 动能) + 分位波幅 × (0.45 + 0.35 × 动能)<br />
            T2 极值上沿 = 信号价 + 最大波幅 × (0.85 + 0.45 × 动能)<br />
            T3 已实现极值外推 = 买后最高 + 最大波幅 × (0.30 + 0.30 × 动能)<br />
            卖 = 取整(max(T1, T2, T3), QSTEP)
          </p>
        </div>
        <div>
          <h4>逃后估吸（激进极值）</h4>
          <p class="mono">
            回落空间 = 逃基准 − 均价参考<br />
            T1′ 理论极值 = 逃基准 − 回落空间 × (1.00 + 0.50 × 动能) − 分位波幅 × (0.45 + 0.35 × 动能)<br />
            T2′ 极值下沿 = 信号价 − 最大波幅 × (0.85 + 0.45 × 动能)<br />
            T3′ 已实现极值外推 = 逃后最低 − 最大波幅 × (0.30 + 0.30 × 动能)<br />
            吸 = 取整(min(T1′, T2′, T3′), QSTEP)
          </p>
        </div>
      </div>

      <div class="ig-rules">
        <div>
          <h4>什么时候出信号</h4>
          <ul>
            <li>先出现灰区观察柱：趋势线进入低位（≤13）或高位（≥90），且价格偏离分时均价的幅度不小于波动带。</li>
            <li>默认（SIGMODE=0）在每段灰区的首点标买 / 逃；SIGMODE=1 改用 V2.4 的反转确认点。</li>
            <li>单边过滤：近 30 点有九成落在均价同侧时不做逆势提示，急跌急涨与缓慢漂移都算。</li>
            <li>同向确认后屏蔽 10 点，避免一段行情里连续重复提示。</li>
          </ul>
        </div>
        <div>
          <h4>怎么读图上的卖与吸</h4>
          <ul>
            <li>
              目标是极值估计：买后从回归空间、高分位波幅、已实现高点三个来源里取更激进的一个（更高），逃后取更低的一个。
            </li>
            <li>激进目标比保守价更远，「首次触及」自然更难发生；未触及不代表判断错误，锁价后目标不再上移。</li>
            <li>QHOLD=1 时首次触及锁价，下一次同方向信号重新计算；设为 0 时继续动态估价。</li>
            <li>标注在历史买逃点旁的数字是「现在」的预测价，不能当成当时已经知道的预测结果。</li>
            <li>触及与实际成交是不同的事件。</li>
          </ul>
        </div>
      </div>

      <p class="ig-note">
        <strong>模型局限</strong> · 权重为经验参数，尚未通过真实行情校准。均价可能不回归，脉冲高低点未必触及委托价，
        估价也不代表成交概率或保证收益。本页仅用于复盘与原理演示，不构成投资建议。
      </p>

      <template #footer>
        <span class="tiny dim">
          参数：{{ PARAM_NOTES.map((item) => item.label).join(' / ') }}；默认
          {{ DEFAULT_PARAMS.fbp }} / {{ DEFAULT_PARAMS.gbp }} / {{ DEFAULT_PARAMS.vmul }} /
          {{ DEFAULT_PARAMS.elim }} / {{ DEFAULT_PARAMS.sidek }} / {{ DEFAULT_PARAMS.stepx }} /
          {{ DEFAULT_PARAMS.wb }}
        </span>
      </template>
    </PanelCard>
  </div>
</template>
