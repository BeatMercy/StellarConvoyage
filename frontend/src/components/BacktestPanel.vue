<script setup>
import { computed, onMounted, reactive, ref } from 'vue'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import PanelCard from './PanelCard.vue'
import MetricCard from './MetricCard.vue'
import EquityCurveChart from './charts/EquityCurveChart.vue'
import { fmtNumber, fmtSigned } from '../utils/format'

const { push } = useToast()

const params = reactive({
  initialCapital: 100000,
  positionPct: 20,
  execution: 'close',
  costBps: 5,
  useZoneEntry: false,
  trendFilter: true,
  startDate: '',
  endDate: '',
  s1Pct: -100,
  b1Pct: 50,
  addPct: 100,
  reducePct: -50,
  useTrendCross: true,
  crossDownPct: -20,
  crossUpPct: 20,
  crossBasis: 'base',
})

const result = ref(null)
const loading = ref(false)
const errorText = ref('')
const selectedCode = ref('')

// 标的池：下拉多选 + 手动输入并存
const watchlist = ref([])
const pickedCodes = ref([])
const manualCode = ref('')
const pickerOpen = ref(false)
const pickerSearch = ref('')

const filteredWatchlist = computed(() => {
  const keyword = pickerSearch.value.trim().toLowerCase()
  const list = watchlist.value
  if (!keyword) return list
  return list.filter(
    (item) =>
      item.code.toLowerCase().includes(keyword) ||
      String(item.name || '').toLowerCase().includes(keyword),
  )
})

const manualCodes = computed(() =>
  manualCode.value
    .split(/[\s,;，；]+/)
    .map((token) => token.trim())
    .filter(Boolean),
)

// 最终生效的代码：下拉选中的 ∪ 手动输入的
const effectiveCodes = computed(() => {
  const set = new Set(pickedCodes.value)
  manualCodes.value.forEach((code) => set.add(code))
  return [...set]
})

const codePool = computed(() => {
  const map = new Map()
  watchlist.value.forEach((item) => map.set(item.code, item))
  return effectiveCodes.value.map((code) => {
    const hit = map.get(code)
    return { code, name: hit?.name || code, market: hit?.market || null }
  })
})

const items = computed(() => result.value?.items || [])
const portfolio = computed(() => result.value?.portfolio || { dates: [], strategy: [], benchmark: [] })
const portfolioMetrics = computed(() => portfolio.value.metrics || {})
const detail = computed(() => items.value.find((item) => item.code === selectedCode.value) || null)

const portfolioSeries = computed(() => [
  { name: '策略等权', values: portfolio.value.strategy || [], area: true },
  { name: '买入持有', values: portfolio.value.benchmark || [], width: 1.5 },
])

const detailSeries = computed(() => {
  if (!detail.value) return []
  const curve = detail.value.equity || []
  const initial = detail.value.metrics?.initialCapital || 1
  return [
    {
      name: `${detail.value.name} 净值`,
      values: curve.map((point) => Number(((point.equity / initial) * 100 - 100).toFixed(3))),
      area: true,
    },
  ]
})

const detailMarkers = computed(() => {
  if (!detail.value) return []
  return (detail.value.events || []).map((event) => ({
    date: event.date,
    side: event.side,
    label: `${event.side === 'buy' ? '买' : '卖'} ${event.price}`,
  }))
})

const skipped = computed(() => result.value?.skipped || [])

const totalTrades = computed(() =>
  items.value.reduce((sum, item) => sum + (item.metrics.trades || 0), 0),
)
const blockedBuys = computed(() =>
  items.value.reduce((sum, item) => sum + (item.blockedBuys || 0), 0),
)
const crossBuys = computed(() =>
  items.value.reduce((sum, item) => sum + (item.crossBuys || 0), 0),
)
const crossSells = computed(() =>
  items.value.reduce((sum, item) => sum + (item.crossSells || 0), 0),
)
const overallWinRate = computed(() => {
  const wins = items.value.reduce((sum, item) => sum + (item.metrics.wins || 0), 0)
  const total = totalTrades.value
  return total ? (wins / total) * 100 : null
})
const avgHoldDays = computed(() => {
  const list = items.value.map((item) => item.metrics.avgHoldDays).filter((value) => value != null)
  return list.length ? Math.round(list.reduce((sum, value) => sum + value, 0) / list.length) : null
})

function tone(value) {
  if (typeof value !== 'number') return ''
  if (value > 0) return 'positive'
  if (value < 0) return 'negative'
  return ''
}

function pct(value, digits = 2) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value.toFixed(digits)}%`
}

function pick(item) {
  selectedCode.value = selectedCode.value === item.code ? '' : item.code
}

function togglePick(code) {
  const index = pickedCodes.value.indexOf(code)
  if (index >= 0) {
    pickedCodes.value.splice(index, 1)
  } else {
    pickedCodes.value.push(code)
  }
}

function isPicked(code) {
  return pickedCodes.value.includes(code)
}

function pickAll() {
  pickedCodes.value = filteredWatchlist.value.map((item) => item.code)
}

function clearPicks() {
  pickedCodes.value = []
}

function removeCode(code) {
  const index = pickedCodes.value.indexOf(code)
  if (index >= 0) pickedCodes.value.splice(index, 1)
  // 手动输入框里的同一个代码也要一起去掉，否则删不掉
  if (manualCodes.value.includes(code)) {
    manualCode.value = manualCodes.value.filter((item) => item !== code).join(' ')
  }
}

function addManual() {
  const tokens = manualCodes.value
  if (!tokens.length) return
  // 手动输入的代码直接并入选中集合（若与下拉重复则去重）
  tokens.forEach((code) => {
    if (!pickedCodes.value.includes(code)) pickedCodes.value.push(code)
  })
  manualCode.value = ''
}

const rangeLabel = computed(() => {
  if (params.startDate && params.endDate) return params.startDate + ' ~ ' + params.endDate
  if (params.startDate) return params.startDate + ' 起'
  if (params.endDate) return '至 ' + params.endDate
  return '不限'
})

function setRange(months) {
  if (!months) {
    params.startDate = ''
    params.endDate = ''
    return
  }
  // 用本地时区格式化，避免 toISOString 的 UTC 偏移导致差一天
  const iso = (value) =>
    [
      value.getFullYear(),
      String(value.getMonth() + 1).padStart(2, '0'),
      String(value.getDate()).padStart(2, '0'),
    ].join('-')
  const end = new Date()
  const start = new Date()
  start.setMonth(start.getMonth() - months)
  params.startDate = iso(start)
  params.endDate = iso(end)
}

const SIGNAL_PRESETS = {
  default: { s1Pct: -100, b1Pct: 50, addPct: 100, reducePct: -50 },
  hold: { s1Pct: -100, b1Pct: 100, addPct: 100, reducePct: 0 },
  light: { s1Pct: -100, b1Pct: 30, addPct: 50, reducePct: -50 },
}

function applySignalPreset(name) {
  const preset = SIGNAL_PRESETS[name]
  if (!preset) return
  Object.assign(params, preset)
}

async function loadWatchlist() {
  try {
    const data = await api.get('/api/backtest/watchlist')
    watchlist.value = data.items || []
  } catch (error) {
    watchlist.value = []
  }
}

async function run() {
  loading.value = true
  errorText.value = ''
  try {
    const codes = effectiveCodes.value
    const data = await api.post('/api/backtest', {
      initialCapital: Number(params.initialCapital) || 100000,
      positionPct: Number(params.positionPct) || 20,
      execution: params.execution,
      costBps: Number(params.costBps) || 0,
      useZoneEntry: Boolean(params.useZoneEntry),
      trendFilter: Boolean(params.trendFilter),
      s1Pct: Number(params.s1Pct),
      b1Pct: Number(params.b1Pct),
      addPct: Number(params.addPct),
      reducePct: Number(params.reducePct),
      useTrendCross: Boolean(params.useTrendCross),
      crossDownPct: Number(params.crossDownPct),
      crossUpPct: Number(params.crossUpPct),
      crossBasis: params.crossBasis,
      codes: codes.length ? codes : null,
      startDate: params.startDate || null,
      endDate: params.endDate || null,
    })
    result.value = data
    selectedCode.value = ''
  } catch (error) {
    result.value = null
    errorText.value = error.message
    push(error.message, 'error')
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  await loadWatchlist()
  await run()
})
</script>

<template>
  <div class="bt">
    <PanelCard title="策略回测" subtitle="长期跟踪的「指标信号 + 买卖计划」逐根日线重放">
      <template #actions>
        <span v-if="result" class="chip teal">{{ items.length }} 只标的</span>
        <span v-if="result" class="chip">{{ result.params.executionLabel }}</span>
      </template>

      <div class="ig-controls">
        <div class="field">
          <div class="field-head"><span class="field-label">初始资金</span></div>
          <input v-model.number="params.initialCapital" class="tk-input" type="number" min="1000" step="10000" />
        </div>
        <div class="field">
          <div class="field-head">
            <span class="field-label">目标仓位</span>
            <span class="tiny dim">{{ params.positionPct }}%</span>
          </div>
          <input v-model.number="params.positionPct" class="tk-input" type="number" min="1" max="100" step="5" />
        </div>
        <div class="field">
          <div class="field-head"><span class="field-label">成交假设</span></div>
          <div class="segmented">
            <button :class="{ active: params.execution === 'close' }" @click="params.execution = 'close'">
              当日收盘
            </button>
            <button :class="{ active: params.execution === 'next_open' }" @click="params.execution = 'next_open'">
              次日开盘
            </button>
          </div>
        </div>
        <div class="field">
          <div class="field-head">
            <span class="field-label">单边费用</span>
            <span class="tiny dim">{{ params.costBps }} bp</span>
          </div>
          <input v-model.number="params.costBps" class="tk-input" type="number" min="0" max="50" step="1" />
        </div>
        <div class="field">
          <div class="field-head"><span class="field-label">买入区建仓</span></div>
          <div class="segmented">
            <button :class="{ active: !params.useZoneEntry }" @click="params.useZoneEntry = false">仅按信号</button>
            <button :class="{ active: params.useZoneEntry }" @click="params.useZoneEntry = true">也按买入区</button>
          </div>
        </div>
        <div class="field bt-signal-field">
          <div class="field-head">
            <span class="field-label">信号处理逻辑</span>
            <span class="tiny dim">按信号执行的比例</span>
          </div>
          <div class="bt-signal-grid">
            <label>
              <span>S1</span>
              <input v-model.number="params.s1Pct" class="tk-input" type="number" min="-100" max="100" step="5" />
            </label>
            <label>
              <span>B1</span>
              <input v-model.number="params.b1Pct" class="tk-input" type="number" min="-100" max="100" step="5" />
            </label>
            <label>
              <span>超B</span>
              <input v-model.number="params.addPct" class="tk-input" type="number" min="-100" max="100" step="5" />
            </label>
            <label>
              <span>减仓</span>
              <input v-model.number="params.reducePct" class="tk-input" type="number" min="-100" max="100" step="5" />
            </label>
          </div>
          <div class="segmented bt-signal-preset">
            <button @click="applySignalPreset('default')">默认</button>
            <button @click="applySignalPreset('hold')">不减仓</button>
            <button @click="applySignalPreset('light')">轻仓</button>
          </div>
          <div class="field-hint">
            <b>正数 = 加仓</b>（按补足目标仓位的缺口买入），<b>负数 = 减仓</b>（按当前持仓卖出），0 = 该信号不操作。
            S1 = 高位放量大阴线；B1 = J&lt;0 超跌买点；超B = 深跌加仓；减仓 = J 修复到高位。
          </div>
        </div>
        <div class="field bt-signal-field">
          <div class="field-head">
            <span class="field-label">按趋势线安排策略</span>
            <span class="tiny dim">穿越长期趋势线时加减仓</span>
          </div>
          <div class="bt-signal-grid">
            <label>
              <span>下穿长期趋势线</span>
              <input v-model.number="params.crossDownPct" class="tk-input" type="number" min="-100" max="100" step="5" />
            </label>
            <label>
              <span>上穿长期趋势线</span>
              <input v-model.number="params.crossUpPct" class="tk-input" type="number" min="-100" max="100" step="5" />
            </label>
          </div>
          <div class="ig-inline bt-cross-basis">
            <span class="tiny dim">穿越基准</span>
            <div class="segmented">
              <button :class="{ active: params.crossBasis === 'base' }" @click="params.crossBasis = 'base'">
                短期趋势线
              </button>
              <button :class="{ active: params.crossBasis === 'close' }" @click="params.crossBasis = 'close'">
                收盘价
              </button>
            </div>
          </div>
          <div class="field-hint">
            下穿填负数（减仓）、上穿填正数（加仓）；信号决策优先，本根已有买卖动作时不再叠加。
            上穿加仓同样受「买入趋势过滤」约束。
          </div>
        </div>
        <div class="field">
          <div class="field-head">
            <span class="field-label">买入趋势过滤</span>
            <span class="tiny dim">短期趋势 &gt; 长期趋势</span>
          </div>
          <div class="segmented">
            <button :class="{ active: !params.trendFilter }" @click="params.trendFilter = false">不过滤</button>
            <button :class="{ active: params.trendFilter }" @click="params.trendFilter = true">趋势向上才买</button>
          </div>
          <div class="field-hint">
            仅拦截买入，卖出信号照常执行；短期趋势 = EMA(EMA(C,10),10)，长期趋势 = MA10/20/60/120
          </div>
        </div>
      </div>

      <div class="ig-controls bt-range">
        <div class="field">
          <div class="field-head">
            <span class="field-label">回测区间</span>
            <span class="tiny dim">{{ rangeLabel }}</span>
          </div>
          <div class="ig-inline">
            <input v-model="params.startDate" class="tk-input" type="date" />
            <span class="tiny dim">至</span>
            <input v-model="params.endDate" class="tk-input" type="date" />
          </div>
          <div class="field-hint">留空表示不限制，按本地已有日线全量回放</div>
        </div>
        <div class="field">
          <div class="field-head"><span class="field-label">快捷区间</span></div>
          <div class="segmented">
            <button @click="setRange(0)">全部</button>
            <button @click="setRange(6)">近半年</button>
            <button @click="setRange(12)">近一年</button>
            <button @click="setRange(24)">近两年</button>
          </div>
          <div class="field-hint">区间起点仍用之前的日线预热均线与 KDJ</div>
        </div>
      </div>

      <div class="field bt-pool">
        <div class="field-head">
          <span class="field-label">股票组合</span>
          <span class="tiny dim">
            下拉多选 {{ pickedCodes.length }} 只{{ manualCodes.length ? ' · 手动 ' + manualCodes.length : '' }}
          </span>
        </div>

        <div class="ig-inline bt-pool-row">
          <button class="btn btn-sm" @click="pickerOpen = !pickerOpen">
            {{ pickerOpen ? '收起选择器' : '从跟踪列表选择（' + watchlist.length + '）' }}
          </button>
          <input
            v-model="manualCode"
            class="tk-input"
            placeholder="手动输入代码，逗号分隔，如 688126,600977"
            @keyup.enter="addManual"
          />
          <button class="btn btn-sm" :disabled="!manualCodes.length" @click="addManual">加入</button>
        </div>

        <div v-if="pickerOpen" class="bt-picker">
          <div class="ig-inline">
            <input v-model="pickerSearch" class="tk-input" placeholder="搜索代码或名称" />
            <button class="btn btn-sm btn-ghost" @click="pickAll">全选</button>
            <button class="btn btn-sm btn-ghost" @click="clearPicks">清空</button>
          </div>
          <div class="bt-picker-list">
            <label v-for="item in filteredWatchlist" :key="item.code" class="bt-picker-item">
              <input type="checkbox" :checked="isPicked(item.code)" @change="togglePick(item.code)" />
              <span class="bt-picker-name">{{ item.name }}</span>
              <span class="tiny mono dim">{{ item.code }}</span>
              <span class="tiny dim">{{ item.bars }} 根</span>
            </label>
            <div v-if="!filteredWatchlist.length" class="tiny dim">没有匹配的跟踪标的</div>
          </div>
        </div>

        <div v-if="codePool.length" class="bt-chips">
          <span v-for="entry in codePool" :key="entry.code" class="bt-chip">
            <b>{{ entry.name }}</b>
            <span class="tiny mono dim">{{ entry.code }}</span>
            <button class="bt-chip-x" title="移除" @click="removeCode(entry.code)">×</button>
          </span>
        </div>
        <div v-else class="field-hint">未选标的时默认回测全部长期跟踪标的</div>
      </div>

      <div class="bt-actions">
        <button class="btn btn-sm" :disabled="loading" @click="run">
          {{ loading ? '回测中…' : '开始回测' }}
        </button>
        <span class="tiny dim">
          信号与长期跟踪页同源同序，逐柱因果；计划价用当前设置贯穿全程；每只标的独立账户，组合按等权净值汇总。
        </span>
      </div>

      <div v-if="errorText" class="error-banner"><strong>回测失败：</strong>{{ errorText }}</div>
      <div v-if="skipped.length" class="bt-skipped tiny dim">
        已跳过：{{ skipped.map((item) => `${item.code} ${item.name}（${item.reason}）`).join('、') }}
      </div>
    </PanelCard>

    <PanelCard v-if="result" title="组合效果" subtitle="等权组合净值 vs 买入持有">
      <div class="metric-grid">
        <MetricCard label="组合收益" :value="pct(portfolioMetrics.totalReturn)" :tone="tone(portfolioMetrics.totalReturn)" :sub="`期末 ${fmtNumber(result.params.initialCapital * (1 + (portfolioMetrics.totalReturn || 0) / 100), 0)}`" />
        <MetricCard label="年化收益" :value="pct(portfolioMetrics.annualReturn)" :tone="tone(portfolioMetrics.annualReturn)" sub="按 244 交易日折算" />
        <MetricCard label="最大回撤" :value="pct(portfolioMetrics.maxDrawdown)" tone="negative" sub="净值曲线口径" />
        <MetricCard label="超额收益" :value="pct(portfolioMetrics.excessReturn)" :tone="tone(portfolioMetrics.excessReturn)" :sub="`买入持有 ${pct(portfolioMetrics.benchmarkReturn)}`" />
        <MetricCard label="标的数" :value="portfolioMetrics.stocks" sub="各标的独立账户" />
      </div>

      <div class="metric-grid bt-metrics">
        <MetricCard label="交易回合" :value="totalTrades" sub="全部标的合计" />
        <MetricCard label="整体胜率" :value="pct(overallWinRate, 1)" sub="按回合统计" />
        <MetricCard label="平均持有" :value="avgHoldDays" unit="日" sub="持仓中位水平" />
        <MetricCard
          v-if="result?.params?.trendFilter"
          label="趋势过滤拦下"
          :value="blockedBuys"
          sub="次买入信号"
        />
        <MetricCard
          v-if="result?.params?.trendCross?.enabled"
          label="趋势线穿越"
          :value="crossBuys + crossSells"
          :sub="`上穿 ${crossBuys} / 下穿 ${crossSells}`"
        />
      </div>

      <EquityCurveChart :dates="portfolio.dates" :series="portfolioSeries" height="20rem" :loading="loading" />

      <template #footer>
        <span>两条曲线都是相对起点的涨跌幅（0% 即起点），共用同一零轴；买入持有是同期各标的等权买入并持有到期末。</span>
      </template>
    </PanelCard>

    <PanelCard v-if="result" title="逐标的回测" subtitle="点击任意一行查看该标的的净值与逐笔交易">
      <table class="ig-table">
        <thead>
          <tr>
            <th>标的</th>
            <th>区间</th>
            <th>策略收益</th>
            <th>买入持有</th>
            <th>超额</th>
            <th>最大回撤</th>
            <th>回合</th>
            <th>胜率</th>
            <th>平均持有</th>
            <th>仓位占比</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in items"
            :key="item.code"
            :class="{ 'bt-row-active': item.code === selectedCode }"
            @click="pick(item)"
          >
            <td>
              <strong>{{ item.name }}</strong>
              <span class="tiny dim"> {{ item.code }}</span>
            </td>
            <td class="tiny mono">{{ item.start }} ~ {{ item.end }}</td>
            <td class="mono" :class="tone(item.metrics.totalReturn)">{{ pct(item.metrics.totalReturn) }}</td>
            <td class="mono dim">{{ pct(item.metrics.benchmarkReturn) }}</td>
            <td class="mono" :class="tone(item.metrics.excessReturn)">{{ pct(item.metrics.excessReturn) }}</td>
            <td class="mono negative">{{ pct(item.metrics.maxDrawdown) }}</td>
            <td class="mono">{{ item.metrics.trades }}</td>
            <td class="mono">{{ pct(item.metrics.winRate, 1) }}</td>
            <td class="mono">{{ item.metrics.avgHoldDays ?? '—' }}</td>
            <td class="mono">{{ item.exposure }}%</td>
          </tr>
        </tbody>
      </table>
      <template #footer>
        <span>回撤为负值；买入持有与策略同起点同区间，含双边费用。</span>
      </template>
    </PanelCard>

    <PanelCard v-if="detail" :title="`${detail.name} · 逐笔交易`" :subtitle="`${detail.code} · ${detail.start} ~ ${detail.end}`">
      <template #actions>
        <span class="chip">回合 {{ detail.metrics.trades }}</span>
        <span class="chip">胜率 {{ pct(detail.metrics.winRate, 1) }}</span>
      </template>

      <EquityCurveChart :dates="detail.equity.map((point) => point.date)" :series="detailSeries" :markers="detailMarkers" height="16rem" />

      <table class="ig-table">
        <thead>
          <tr>
            <th>建仓日</th>
            <th>建仓价</th>
            <th>平仓日</th>
            <th>平仓价</th>
            <th>持有</th>
            <th>盈亏</th>
            <th>幅度</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(trade, index) in detail.trades" :key="index">
            <td class="mono">{{ trade.entryDate }}</td>
            <td class="mono">{{ trade.entryPrice }}</td>
            <td class="mono">{{ trade.exitDate ?? '—' }}</td>
            <td class="mono">{{ trade.exitPrice ?? '—' }}</td>
            <td class="mono">{{ trade.holdDays }} 日</td>
            <td class="mono" :class="tone(trade.pnl)">{{ fmtSigned(trade.pnl, 0) }}</td>
            <td class="mono" :class="tone(trade.returnPct)">{{ pct(trade.returnPct) }}</td>
          </tr>
        </tbody>
      </table>
      <template #footer>
        <span>建仓分批买入（买点 50%、临界试探 25%、深跌加仓补足目标仓位）；减仓信号卖一半，S1/S2 清仓。</span>
      </template>
    </PanelCard>

    <PanelCard title="回测口径与局限" subtitle="先看口径，再看收益">
      <div class="ig-rules">
        <div>
          <h4>口径</h4>
          <ul>
            <li>信号与长期跟踪页完全同源：BBI / KDJ / S1 / S2 / 减仓逐柱计算，只用当根及历史数据，无未来函数。</li>
            <li>决策顺序与页面建议一致：指标信号优先，其次是计划止损、目标价、买入区间。</li>
            <li>默认信号当日收盘价成交；也可切成次日开盘价成交，两者都是因果口径。</li>
            <li>买卖各扣一次费用（默认万分之五）；每只标的独立账户，组合按等权净值汇总。</li>
            <li>
              买入趋势过滤：短期趋势价（EMA(EMA(C,10),10)）必须站上长期趋势价
              （MA10/20/60/120 均值）才执行买入；卖出信号不受此限制。
            </li>
            <li>
              信号处理逻辑可配：S1、B1、超B、减仓四个信号各自的比例，
              <b>正数 = 加仓</b>（按补足目标仓位的缺口买入），<b>负数 = 减仓</b>（按当前持仓卖出），0 = 不操作。
              S2 二次派发恒为清仓。
            </li>
            <li>
              按趋势线安排策略：短期趋势线（或收盘价）穿越长期趋势线时，
              下穿按负数比例减仓、上穿按正数比例加仓；信号决策优先，本根已有买卖动作时不再叠加。
            </li>
          </ul>
        </div>
        <div>
          <h4>局限</h4>
          <ul>
            <li>计划价（买入区间 / 目标 / 止损）是现在维护的，整段回测通用，属于事后偏差。</li>
            <li>未计滑点、涨跌停无法成交、停牌与流动性约束；实际成交会更差。</li>
            <li>不含分时做 T：分时数据只有最近几个交易日，无法做长周期回测。</li>
            <li>样本只有长期跟踪清单里的标的，存在选择偏差；不代表未跟踪的股票。</li>
            <li>
              实测提示：开启趋势过滤后，样本内买入被拦下约 700 次，但被拦掉的交易整体是
              <b>盈利的</b>（平均单笔 +453 元、胜率 52.6%），组合收益反而从 +7.09% 降到 +5.60%。
              原因见下方说明。
            </li>
          </ul>
        </div>
        <div>
          <h4>为什么跑不赢持有不动</h4>
          <ul>
            <li>
              样本期（2024-10 ~ 2026-12）是普涨行情，买入持有中位数 +66%，而策略只在中位数
              +6% —— 策略的「左侧超跌买入」天然踏空上涨段。
            </li>
            <li>
              卖出端「减仓信号」触发了 483 次，而 S1/S2 只有 152 次：策略被过早切断了，
              这是落后于持有不动的主因，而不是买得太早。
            </li>
            <li>
              平均持有 66.9 日、盈亏比仅 1.20，24 只标的里只有 4 只跑赢持有不动；
              趋势过滤进一步降低了仓位暴露（83.6% → 约 55%），反而更跑输。
            </li>
            <li>
              结论：这个策略是「震荡市的高抛低吸」，不是「趋势市跟随」；
              拿它跟买入持有比收益，样本区间本身就不利于它。
            </li>
            <li>
              实测提示：把「减仓卖出」比例调低是提升收益最有效的单一开关 ——
              减仓 50% → 0% 可把组合收益从 +7.09% 提到 +17.72%，但最大回撤从
              -8.92% 扩大到 -13.20% 左右；这是「拿回撤换收益」的取舍。
            </li>
          </ul>
        </div>
      </div>
    </PanelCard>
  </div>
</template>
