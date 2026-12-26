<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '../api/client'
import { useSnapshot } from '../composables/useSnapshot'
import { useToast } from '../composables/useToast'
import { useTabSlide } from '../composables/useTabSlide'
import SlideTransition from '../components/SlideTransition.vue'
import { fmtCompact, fmtNumber, fmtPct, fmtSigned } from '../utils/format'

import PanelCard from '../components/PanelCard.vue'
import CompanyValuationPanel from '../components/CompanyValuationPanel.vue'
import IntradayGamePanel from '../components/IntradayGamePanel.vue'
import BacktestPanel from '../components/BacktestPanel.vue'
import ParamField from '../components/ParamField.vue'
import MetricCard from '../components/MetricCard.vue'
import ShockLadder from '../components/ShockLadder.vue'
import DcfTable from '../components/DcfTable.vue'
import ValuationCurveChart from '../components/charts/ValuationCurveChart.vue'
import CashFlowChart from '../components/charts/CashFlowChart.vue'
import SensitivityHeatmap from '../components/charts/SensitivityHeatmap.vue'

const route = useRoute()
const router = useRouter()

// 市场快照与全局提示
const { state: snapshotState, refresh: refreshSnapshot } = useSnapshot()
const { push } = useToast()

// 观测场页签：估值实验 / 分时博弈 / 回测（支持 ?tab=intraday、?tab=backtest 直接进入）
const TAB_KEYS = ['model', 'intraday', 'backtest']
const TAB_HINTS = {
  model: '现金流折现 · 利率路径 · 敏感度实验',
  intraday: '日内分时做 T · V2.5 动态估价 · 回看与重播',
  backtest: '长期跟踪策略 · 逐根日线回测 · 收益效果',
}
const activeTab = ref(TAB_KEYS.includes(route.query.tab) ? route.query.tab : 'model')
const tabIndex = computed(() => Math.max(0, TAB_KEYS.indexOf(activeTab.value)))
const tabTransition = useTabSlide(tabIndex)
const tabHint = computed(() => TAB_HINTS[activeTab.value] || '')

function setTab(tab) {
  if (tab === activeTab.value) return
  activeTab.value = tab
  const query = { ...route.query }
  if (tab === 'model') delete query.tab
  else query.tab = tab
  router.replace({ query })
}
const activePreset = ref('')
const initializing = ref(true)

const company = ref(null)
const companyLoading = ref(false)
const companyError = ref('')
const companySuggestions = ref([])
const metricKey = ref('')

// 模型默认参数、评估结果与校验错误信息
const defaults = ref(null)
const result = ref(null)
const loading = ref(false)
const errorText = ref('')

const form = reactive({
  cashFlow: 100,
  horizon: 10,
  nearTermGrowth: 0.1,
  highGrowthYears: 5,
  terminalGrowth: 0.03,
  riskPremium: 0.035,
  baseRate: 0.0493,
  targetRate: 0.0393,
  pathShape: 'linear',
  compareTargetRate: 0.0293,
  shockBp: 25,
  cashFlowMode: 'growth',
  cashFlowText: '',
})

// 现金流构建方式切换时，参数区按选项顺序左右平移
const cashFlowIndex = computed(() => (form.cashFlowMode === 'growth' ? 0 : 1))
const cashFlowTransition = useTabSlide(cashFlowIndex)

const pathShapes = computed(
  () =>
    defaults.value?.pathShapes || [
      { id: 'linear', label: '线性路径（逐年定价）' },
      { id: 'immediate', label: '一次性重定价（首年到位）' },
      { id: 'static', label: '利率锁定（无路径变化）' },
    ],
)

const marketRate = computed(() => defaults.value?.marketRate ?? snapshotState.data?.impact?.rate ?? form.baseRate)
const summary = computed(() => result.value?.summary || null)
const assumptions = computed(() => result.value?.assumptions || null)
const comparison = computed(() => result.value?.comparison || null)
const market = computed(() => result.value?.market || null)

const flowTokens = computed(() => form.cashFlowText.split(/[\s,;，；]+/).filter(Boolean))
const parsedCashFlows = computed(() => flowTokens.value.map((token) => Number(token)))
const invalidCashFlows = computed(
  () => parsedCashFlows.value.some((value) => !Number.isFinite(value) || value <= 0) || parsedCashFlows.value.length === 0,
)

const marketCurveValue = computed(() => {
  const rate = market.value?.rate
  const points = result.value?.curve || []
  if (!Number.isFinite(rate) || !points.length) return null
  let best = null
  let bestDistance = Infinity
  for (const point of points) {
    if (!Number.isFinite(point.value)) continue
    const distance = Math.abs(point.rate - rate)
    if (distance < bestDistance) {
      bestDistance = distance
      best = point
    }
  }
  return best?.value ?? null
})

const companyImpliedRate = computed(() => {
  const cap = company.value?.marketCap
  const points = (result.value?.curve || [])
    .filter((point) => Number.isFinite(point.value) && Number.isFinite(point.rate))
    .sort((a, b) => a.rate - b.rate)
  if (!Number.isFinite(cap) || points.length < 2) return null
  for (let index = 1; index < points.length; index += 1) {
    const left = points[index - 1]
    const right = points[index]
    if ((left.value - cap) * (right.value - cap) <= 0 && left.value !== right.value) {
      const weight = (cap - left.value) / (right.value - left.value)
      return left.rate + weight * (right.rate - left.rate)
    }
  }
  return null
})

const companyMetric = computed(
  () => company.value?.metrics.find((item) => item.key === metricKey.value) || null,
)

function cloneDefaults() {
  if (!defaults.value) return
  const a = defaults.value.assumptions
  Object.assign(form, {
    cashFlow: a.cashFlow,
    horizon: a.horizon,
    nearTermGrowth: a.nearTermGrowth,
    highGrowthYears: a.highGrowthYears,
    terminalGrowth: a.terminalGrowth,
    riskPremium: a.riskPremium,
    baseRate: a.baseRate,
    targetRate: a.targetRate,
    pathShape: a.pathShape,
    cashFlowMode: 'growth',
    cashFlowText: '',
  })
  form.compareTargetRate = Number(Math.max(0.001, form.targetRate - 0.01).toFixed(4))
  form.shockBp = 25
}

function projectedCashFlows() {
  const flows = []
  let cash = form.cashFlow
  const horizon = Math.max(1, Math.min(40, Math.round(form.horizon)))
  const highYears = Math.min(horizon, Math.max(0, Math.round(form.highGrowthYears)))
  const remaining = Math.max(horizon - highYears, 1)
  for (let year = 1; year <= horizon; year += 1) {
    let growth
    if (year <= highYears) {
      growth = form.nearTermGrowth
    } else {
      const weight = Math.min(1, Math.max(0, (year - highYears) / remaining))
      growth = form.nearTermGrowth + (form.terminalGrowth - form.nearTermGrowth) * weight
    }
    cash *= 1 + growth
    flows.push(cash)
  }
  return flows
}

function fillCustomFromGrowth() {
  form.cashFlowText = projectedCashFlows()
    .map((value) => value.toFixed(1))
    .join(', ')
}

function setCashFlowMode(mode) {
  if (mode === form.cashFlowMode) return
  if (mode === 'custom' && !form.cashFlowText.trim()) {
    fillCustomFromGrowth()
  }
  form.cashFlowMode = mode
  activePreset.value = ''
}

function buildPayload() {
  const payload = {
    cashFlow: form.cashFlow,
    horizon: form.horizon,
    nearTermGrowth: form.nearTermGrowth,
    highGrowthYears: form.highGrowthYears,
    terminalGrowth: form.terminalGrowth,
    riskPremium: form.riskPremium,
    baseRate: form.baseRate,
    targetRate: form.targetRate,
    pathShape: form.pathShape,
    compareTargetRate: form.compareTargetRate,
    shockBp: form.shockBp,
  }
  if (form.cashFlowMode === 'custom') {
    payload.cashFlows = parsedCashFlows.value
    payload.horizon = parsedCashFlows.value.length
  }
  return payload
}

let debounceTimer = null
let requestSeq = 0

function scheduleRun() {
  if (initializing.value) return
  window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(run, 300)
}

async function run() {
  if (form.cashFlowMode === 'custom') {
    if (invalidCashFlows.value) {
      errorText.value = '自定义现金流需为 1~40 个正数，使用逗号、空格或分号分隔'
      return
    }
    if (parsedCashFlows.value.length > 40) {
      errorText.value = '自定义现金流最多支持 40 年'
      return
    }
  }
  const seq = ++requestSeq
  loading.value = true
  try {
    const data = await api.post('/api/valuation/evaluate', buildPayload())
    if (seq === requestSeq) {
      result.value = data
      errorText.value = ''
    }
  } catch (error) {
    if (seq === requestSeq) errorText.value = error.message
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

watch(form, scheduleRun, { deep: true })

onMounted(async () => {
  try {
    const [configData] = await Promise.all([api.get('/api/valuation/defaults'), refreshSnapshot()])
    defaults.value = configData
    cloneDefaults()
    await run()
  } catch (error) {
    errorText.value = error.message
    push(error.message, 'error')
  } finally {
    initializing.value = false
  }
  const initialCode = route.query.code
  if (initialCode) {
    loadCompany(String(initialCode))
  }
})

function clampGrowth(value) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return 0.05
  return Math.min(0.30, Math.max(-0.10, numeric))
}

function applyCompanyAssumptions(data, metric) {
  const suggested = data.suggested || {}
  Object.assign(form, {
    cashFlow: metric.value,
    horizon: suggested.horizon ?? 10,
    nearTermGrowth: suggested.nearTermGrowth ?? clampGrowth(metric.cagr),
    highGrowthYears: suggested.highGrowthYears ?? 5,
    terminalGrowth: suggested.terminalGrowth ?? 0.03,
    riskPremium: suggested.riskPremium ?? 0.035,
    baseRate: suggested.baseRate ?? form.baseRate,
    targetRate: suggested.targetRate ?? form.targetRate,
    compareTargetRate: suggested.compareTargetRate ?? form.compareTargetRate,
    pathShape: suggested.pathShape ?? 'linear',
    cashFlowMode: 'growth',
    cashFlowText: '',
  })
  activePreset.value = ''
}

async function loadCompany(code) {
  if (!code) return
  companyLoading.value = true
  companyError.value = ''
  try {
    const data = await api.get('/api/stocks/financials', { code })
    company.value = data
    const metric =
      data.metrics.find((item) => item.key === data.defaultMetric) ||
      data.metrics.find((item) => item.available)
    if (!metric) {
      companyError.value = '最新年度净利润、经营现金流与自由现金流均为负，暂无法进行 DCF 估值。'
      return
    }
    metricKey.value = metric.key
    applyCompanyAssumptions(data, metric)
    companySuggestions.value = []
  } catch (error) {
    companyError.value = error.message
    push(error.message, 'error')
  } finally {
    companyLoading.value = false
  }
}

async function searchCompanies(query) {
  if (!query) {
    companySuggestions.value = []
    return
  }
  try {
    const data = await api.get('/api/stocks/search', { q: query })
    companySuggestions.value = data.results || []
  } catch (error) {
    companySuggestions.value = []
  }
}

function selectCompanyMetric(key) {
  metricKey.value = key
  const metric = company.value?.metrics.find((item) => item.key === key)
  if (!metric?.available) return
  form.cashFlow = metric.value
  form.nearTermGrowth = clampGrowth(metric.cagr ?? 0.05)
  activePreset.value = ''
}

function clearCompany() {
  company.value = null
  metricKey.value = ''
  companyError.value = ''
  companySuggestions.value = []
}

function onCashFlowOverride(value) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) return
  form.cashFlow = numeric
  activePreset.value = ''
}

function resetCashFlowOverride() {
  if (companyMetric.value?.value != null) {
    form.cashFlow = companyMetric.value.value
    activePreset.value = ''
  }
}

function applyPreset(preset) {
  activePreset.value = preset.id
  Object.assign(form, preset.assumptions)
  form.cashFlowMode = 'growth'
  clearCompany()
}

function applyMarket() {
  const rate = Number(marketRate.value.toFixed(4))
  form.baseRate = rate
  form.targetRate = Number(Math.max(0.001, rate - 0.01).toFixed(4))
  form.compareTargetRate = Number(Math.max(0.001, rate - 0.02).toFixed(4))
  activePreset.value = ''
  push(`已采用市场 10Y 利率 ${(rate * 100).toFixed(2)}%`, 'info')
}

function resetAll() {
  cloneDefaults()
  activePreset.value = ''
  clearCompany()
  push('已重置为默认假设', 'info')
}

function setScenario(deltaBp) {
  form.targetRate = Number(Math.max(0.001, Math.min(0.15, form.baseRate + deltaBp / 10000)).toFixed(4))
  form.compareTargetRate = Number(Math.max(0.001, form.targetRate - 0.01).toFixed(4))
}

function shortShapeLabel(label) {
  return String(label).split('（')[0]
}

const scenarioLabel = computed(() => {
  if (!assumptions.value) return ''
  const change = (assumptions.value.targetRate - assumptions.value.baseRate) * 10000
  if (Math.abs(change) < 1) return '利率持平'
  return change > 0 ? `加息 ${change.toFixed(0)}bp` : `降息 ${Math.abs(change).toFixed(0)}bp`
})
</script>

<template>
  <div class="playground-page fade-in">
    <div class="pg-tabs">
      <div class="segmented">
        <button :class="{ active: activeTab === 'model' }" @click="setTab('model')">估值实验</button>
        <button :class="{ active: activeTab === 'intraday' }" @click="setTab('intraday')">分时博弈</button>
        <button :class="{ active: activeTab === 'backtest' }" @click="setTab('backtest')">回测</button>
      </div>
      <span class="tiny dim">{{ tabHint }}</span>
    </div>

    <SlideTransition :name="tabTransition" mode="out-in">
      <div v-if="activeTab === 'model'" key="model" class="playground">
        <!-- 参数面板 -->
        <aside class="panel param-panel">
          <div class="param-group">
            <div class="param-title">
              <span>公司画像</span>
              <span class="mono">Presets</span>
            </div>
            <div class="preset-grid">
              <button
                v-for="preset in defaults?.presets || []"
                :key="preset.id"
                class="preset"
                :class="{ active: activePreset === preset.id }"
                :title="preset.description"
                @click="applyPreset(preset)"
              >
                {{ preset.name }}
                <small>{{ preset.tag }}</small>
              </button>
            </div>
          </div>

          <div class="param-group">
            <div class="param-title">
              <span>现金流假设</span>
              <span class="mono">{{ form.cashFlowMode === 'custom' ? 'CUSTOM' : 'DCF' }}</span>
            </div>
            <ParamField
              v-model="form.cashFlow"
              label="当期自由现金流"
              type="number"
              :min="1"
              :max="100000"
              :step="10"
              :digits="0"
              suffix="亿"
              hint="用于估值倍数；自定义模式下同时作为 CF₀"
            />
            <div class="field">
              <div class="field-head">
                <span class="field-label">现金流构建方式</span>
                <span class="tiny dim">
                  {{ form.cashFlowMode === 'custom' ? `${parsedCashFlows.length} 年` : `${form.horizon} 年` }}
                </span>
              </div>
              <div class="segmented shape-seg">
                <button :class="{ active: form.cashFlowMode === 'growth' }" @click="setCashFlowMode('growth')">
                  增长假设
                </button>
                <button :class="{ active: form.cashFlowMode === 'custom' }" @click="setCashFlowMode('custom')">
                  自定义序列
                </button>
              </div>
            </div>
            <SlideTransition :name="cashFlowTransition" mode="out-in">
            <div v-if="form.cashFlowMode === 'growth'" key="growth" class="field-group">
              <ParamField
                v-model="form.horizon"
                label="显式预测期"
                type="integer"
                :min="1"
                :max="40"
                :step="1"
                suffix="年"
                :show-range="true"
              />
              <ParamField
                v-model="form.nearTermGrowth"
                label="近端增速 g₁"
                type="percent"
                :min="-20"
                :max="60"
                :step="0.5"
                hint="高增长阶段的现金流复合增速"
              />
              <ParamField
                v-model="form.highGrowthYears"
                label="高增长持续年数"
                type="integer"
                :min="0"
                :max="30"
                :step="1"
                suffix="年"
              />
            </div>
            <div v-else key="custom" class="field-group">
              <div class="field">
                <div class="field-head">
                  <span class="field-label">逐年自由现金流</span>
                  <button class="btn btn-sm btn-ghost" @click="fillCustomFromGrowth">按增长假设填充</button>
                </div>
                <textarea
                  v-model="form.cashFlowText"
                  class="field-textarea"
                  rows="4"
                  spellcheck="false"
                  placeholder="110, 121, 133.1, ..."
                ></textarea>
                <div class="field-meta">
                  <span>{{ parsedCashFlows.length }} 年 · CF₁ → CF{{ parsedCashFlows.length }}</span>
                  <span :class="invalidCashFlows ? 'negative' : 'positive'">
                    {{ invalidCashFlows ? '请输入正数' : '已解析' }}
                  </span>
                </div>
                <div class="field-hint">用逗号、空格或分号分隔，长度即显式预测期（最多 40 年）。</div>
              </div>
            </div>
            </SlideTransition>
            <ParamField
              v-model="form.terminalGrowth"
              label="永续增长率 g"
              type="percent"
              :min="-5"
              :max="8"
              :step="0.1"
              hint="必须低于最低贴现率，否则模型无解"
            />
            <ParamField
              v-model="form.riskPremium"
              label="风险溢价"
              type="percent"
              :min="0"
              :max="20"
              :step="0.1"
              hint="叠加在无风险利率之上的股权 / 信用溢价"
            />
          </div>

          <div class="param-group">
            <div class="param-title">
              <span>利率路径</span>
              <span class="chip teal">市场 {{ fmtPct(marketRate) }}</span>
            </div>
            <ParamField
              v-model="form.baseRate"
              label="起始无风险利率"
              type="percent"
              :min="0"
              :max="15"
              :step="0.05"
              hint="默认取当前 10Y 美债收益率"
            />
            <ParamField
              v-model="form.targetRate"
              label="期末目标利率"
              type="percent"
              :min="0"
              :max="15"
              :step="0.05"
              :hint="scenarioLabel"
            />
            <div class="field">
              <div class="field-head">
                <span class="field-label">路径形态</span>
              </div>
              <div class="segmented shape-seg">
                <button
                  v-for="shape in pathShapes"
                  :key="shape.id"
                  :class="{ active: form.pathShape === shape.id }"
                  :title="shape.label"
                  @click="form.pathShape = shape.id"
                >
                  {{ shortShapeLabel(shape.label) }}
                </button>
              </div>
            </div>
            <div class="field">
              <div class="field-head">
                <span class="field-label">快速情景</span>
              </div>
              <div class="segmented shape-seg">
                <button @click="setScenario(-100)">降息100</button>
                <button @click="setScenario(0)">持平</button>
                <button @click="setScenario(100)">加息100</button>
              </div>
            </div>
          </div>

          <div class="param-group">
            <div class="param-title">
              <span>压力测试</span>
              <span class="mono">Scenario</span>
            </div>
            <ParamField
              v-model="form.compareTargetRate"
              label="对比情景期末利率"
              type="percent"
              :min="0"
              :max="15"
              :step="0.05"
              hint="与基准路径对比的内在价值差异"
            />
            <ParamField
              v-model="form.shockBp"
              label="对称冲击幅度"
              type="integer"
              :min="5"
              :max="200"
              :step="5"
              suffix="bp"
              hint="利率上行 / 下行各冲击该幅度，用于上下行情景"
            />
            <div class="row" style="gap: 0.375rem; margin-top: 0.75rem">
              <button class="btn btn-sm" style="flex: 1" @click="applyMarket">采用市场利率</button>
              <button class="btn btn-sm" @click="resetAll">重置</button>
            </div>
          </div>
        </aside>

        <!-- 结果区 -->
        <div class="playground-main">
          <div v-if="errorText" class="error-banner">
            <strong>模型校验：</strong>{{ errorText }}
          </div>

          <div v-if="!result" class="stack">
            <div class="metric-grid">
              <div v-for="n in 5" :key="n" class="skeleton" style="height: 5.25rem"></div>
            </div>
            <div class="skeleton skeleton-block" style="height: 21.25rem"></div>
            <div class="skeleton skeleton-block"></div>
          </div>

          <template v-else>
            <CompanyValuationPanel
              :metric-key="metricKey"
              :company="company"
              :loading="companyLoading"
              :error="companyError"
              :suggestions="companySuggestions"
              :result="result"
              :market-rate="market?.rate ?? marketRate"
              :risk-premium="form.riskPremium"
              :cash-flow="form.cashFlow"
              :reported-value="companyMetric?.value ?? null"
              @load="loadCompany"
              @clear="clearCompany"
              @search="searchCompanies"
              @update:metricKey="selectCompanyMetric"
              @update:cashFlow="onCashFlowOverride"
              @resetCashFlow="resetCashFlowOverride"
            />

            <div class="metric-grid">
              <MetricCard
                label="内在价值"
                :value="fmtNumber(summary.value, 0)"
                :sub="`${assumptions.cashFlowMode === 'custom' ? '自定义' : '增长'} · ${assumptions.horizon} 年显式期`"
              />
              <MetricCard
                label="估值倍数"
                :value="`${summary.multiple.toFixed(1)}×`"
                sub="内在价值 / 当期现金流"
              />
              <MetricCard
                label="有效久期"
                :value="summary.duration.toFixed(1)"
                unit="年"
                sub="±25bp 中心差分"
              />
              <MetricCard
                label="25bp 上行冲击"
                :value="fmtSigned(summary.impact25UpPct, 2, '%')"
                tone="negative"
                sub="利率平行上行 25bp"
              />
              <MetricCard
                label="终端价值占比"
                :value="`${summary.terminalSharePct.toFixed(1)}%`"
                :sub="`终端现值 ${fmtCompact(summary.terminalPv)}`"
              />
            </div>

            <div class="grid-12">
              <div class="col-7">
                <PanelCard title="估值曲线" subtitle="内在价值随无风险利率变化 · 对数坐标">
                  <template #actions>
                    <span class="chip teal">市场 10Y {{ fmtPct(market?.rate, 2) }}</span>
                    <span v-if="loading" class="loading-inline"><span class="spinner"></span>计算中</span>
                  </template>
                  <ValuationCurveChart
                    :curve="result.curve"
                    :zones="defaults?.zones || []"
                    :market-rate="market?.rate"
                    :market-value="marketCurveValue"
                    :market-cap="company?.marketCap"
                    :implied-rate="companyImpliedRate"
                    height="20rem"
                  />
                </PanelCard>
              </div>
              <div class="col-5">
                <PanelCard title="利率冲击阶梯" subtitle="以期末目标利率为基准的平行移动">
                  <ShockLadder :ladder="result.ladder" />
                  <template #footer>
                    <span>自定义 ±{{ Math.abs(form.shockBp) }}bp：上行 {{ fmtSigned(summary.shockUpPct, 2, '%') }} / 下行 {{ fmtSigned(summary.shockDownPct, 2, '%') }}</span>
                  </template>
                </PanelCard>
              </div>
            </div>

            <div class="grid-12">
              <div class="col-7">
                <PanelCard title="现金流与现值" subtitle="显式预测期自由现金流、折现值与贴现率">
                  <CashFlowChart :timeline="result.timeline" height="17rem" />
                  <template #footer>
                    <span>贴现率 = 无风险利率路径 + {{ fmtPct(form.riskPremium) }} 风险溢价</span>
                    <span>终端增长 {{ fmtPct(form.terminalGrowth) }}</span>
                  </template>
                </PanelCard>
              </div>
              <div class="col-5">
                <PanelCard title="情景对比" subtitle="不同期末利率路径下的估值差异">
                  <div class="compare">
                    <div class="compare-block">
                      <div class="compare-head">
                        <span>基准路径</span>
                        <span class="chip">期末 {{ fmtPct(assumptions.targetRate) }}</span>
                      </div>
                      <div class="compare-value">{{ fmtNumber(summary.value, 0) }}</div>
                      <div class="compare-sub">估值倍数 {{ summary.multiple.toFixed(1) }}×</div>
                    </div>
                    <div class="compare-block">
                      <div class="compare-head">
                        <span>对比路径</span>
                        <span class="chip violet">期末 {{ fmtPct(comparison.targetRate) }}</span>
                      </div>
                      <div class="compare-value">{{ fmtNumber(comparison.value, 0) }}</div>
                      <div class="compare-sub">
                        差异
                        <span :class="comparison.deltaPct >= 0 ? 'positive' : 'negative'">
                          {{ fmtSigned(comparison.deltaPct, 2, '%') }}
                        </span>
                      </div>
                    </div>
                    <p class="compare-note">
                      利率路径变化通过分母逐期折现放大：当净贴现率（r + 溢价 − g）越低，同样的利率变动对长期现金流的现值影响越大。
                    </p>
                  </div>
                </PanelCard>
              </div>
            </div>

            <PanelCard
              title="利率 × 永续增长 敏感度热力图"
              subtitle="每个单元格为利率平行上行 25bp 时的估值变动百分比"
            >
              <template #actions>
                <span class="chip">当前 r {{ fmtPct(market?.rate, 2) }}</span>
                <span class="chip amber">压力区间</span>
              </template>
              <SensitivityHeatmap :heatmap="result.heatmap" height="20.5rem" />
            </PanelCard>

            <PanelCard title="DCF 逐年明细" subtitle="显式预测期现金流与折现过程">
              <DcfTable :timeline="result.timeline" :summary="result.summary" />
            </PanelCard>
          </template>
        </div>
      </div>
      <IntradayGamePanel v-else-if="activeTab === 'intraday'" key="intraday" />
      <BacktestPanel v-else key="backtest" />
    </SlideTransition>
  </div>
</template>