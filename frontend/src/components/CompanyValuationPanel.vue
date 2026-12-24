<script setup>
import { computed, ref, watch } from 'vue'

import PanelCard from './PanelCard.vue'
import SlideTransition from './SlideTransition.vue'
import SourceBadge from './SourceBadge.vue'
import { fmtNumber, fmtPct, fmtSigned } from '../utils/format'
import { circleReveal, revealOrigin, setRevealOrigin } from '../directives/motion'
import { useTabSlide } from '../composables/useTabSlide'

const props = defineProps({
  company: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  suggestions: { type: Array, default: () => [] },
  metricKey: { type: String, default: '' },
  result: { type: Object, default: null },
  marketRate: { type: Number, default: null },
  riskPremium: { type: Number, default: 0.035 },
  cashFlow: { type: Number, default: null },
  reportedValue: { type: Number, default: null },
})

const emit = defineEmits(['load', 'clear', 'search', 'update:metricKey', 'update:cashFlow', 'resetCashFlow'])

const query = ref('')
const showSuggestions = ref(false)
let searchTimer = null

watch(
  () => props.company,
  (value) => {
    if (value?.code) query.value = value.code
  },
  { immediate: true },
)

const selectedMetric = computed(
  () => props.company?.metrics?.find((metric) => metric.key === props.metricKey) || null,
)
const cashFlowOverridden = computed(() => {
  if (!Number.isFinite(props.cashFlow) || !Number.isFinite(props.reportedValue)) return false
  return Math.abs(props.cashFlow - props.reportedValue) > 0.005
})
const cashFlowLabel = computed(() =>
  props.metricKey === 'netProfit' ? '自定义净利润' : `自定义 ${selectedMetric.value?.label || 'CF₀'}`,
)
const marketCap = computed(() => props.company?.marketCap ?? null)
const modelValue = computed(() => props.result?.summary?.value ?? null)
const upsidePct = computed(() => {
  if (!Number.isFinite(modelValue.value) || !Number.isFinite(marketCap.value) || marketCap.value <= 0) {
    return null
  }
  return (modelValue.value / marketCap.value - 1) * 100
})
const impliedRate = computed(() => {
  const points = (props.result?.curve || [])
    .filter((point) => Number.isFinite(point.value) && Number.isFinite(point.rate))
    .sort((a, b) => a.rate - b.rate)
  const cap = marketCap.value
  if (points.length < 2 || !Number.isFinite(cap)) return null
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
const impliedSpreadBp = computed(() => {
  if (impliedRate.value == null || !Number.isFinite(props.marketRate)) return null
  return (impliedRate.value - props.marketRate) * 10000
})
const impliedNetDiscount = computed(() =>
  impliedRate.value == null ? null : impliedRate.value + props.riskPremium,
)
const marketMultiple = computed(() => {
  if (!Number.isFinite(marketCap.value) || !selectedMetric.value?.value) return null
  return marketCap.value / selectedMetric.value.value
})
const modelMultiple = computed(() => props.result?.summary?.multiple ?? null)
const multipleLabel = computed(
  () =>
    ({
      netProfit: 'PE',
      operatingCashFlow: 'P/OCF',
      freeCashFlow: 'P/FCF',
    })[props.metricKey] || '倍数',
)
const conclusion = computed(() => {
  if (upsidePct.value == null) return null
  if (upsidePct.value >= 20) return { label: '模型低估', tone: 'green' }
  if (upsidePct.value <= -20) return { label: '模型高估', tone: 'red' }
  return { label: '估值合理', tone: 'amber' }
})
const quickCodes = [
  { code: '600519', name: '贵州茅台' },
  { code: '300750', name: '宁德时代' },
  { code: '000858', name: '五粮液' },
  { code: '600036', name: '招商银行' },
]

// 指标 Tab 切换时，对照区按选项顺序左右平移
const metricIndex = computed(() => props.company?.metrics?.findIndex((item) => item.key === props.metricKey) ?? -1)
const metricTransition = useTabSlide(metricIndex)

// 记录触发位置，作为公司详情圆形揭示的原点
function rememberOrigin(event) {
  if (!event) return
  if (event.clientX || event.clientY) {
    setRevealOrigin(event.clientX, event.clientY)
    return
  }
  const rect = event.currentTarget?.getBoundingClientRect?.()
  if (rect) setRevealOrigin(rect.left + rect.width / 2, rect.top + rect.height / 2)
}

function onBodyEnter(el, done) {
  circleReveal(el, revealOrigin).then(done)
}

function onInput() {
  showSuggestions.value = true
  window.clearTimeout(searchTimer)
  const text = query.value.trim()
  if (text.length < 2) {
    emit('search', '')
    return
  }
  searchTimer = window.setTimeout(() => emit('search', text), 280)
}

function submit(event) {
  rememberOrigin(event)
  const text = query.value.trim()
  if (!text) return
  const digits = text.replace(/[^0-9]/g, '')
  showSuggestions.value = false
  if (/^\d{6}$/.test(digits)) {
    emit('search', '')
    emit('load', digits)
    return
  }
  showSuggestions.value = true
  emit('search', text)
}

function pick(item, event) {
  rememberOrigin(event)
  query.value = item.code
  showSuggestions.value = false
  emit('search', '')
  emit('load', item.code)
}

function loadQuick(code, event) {
  rememberOrigin(event)
  query.value = code
  showSuggestions.value = false
  emit('search', '')
  emit('load', code)
}

function selectMetric(metric) {
  if (!metric?.available) return
  emit('update:metricKey', metric.key)
}

function onCashFlowChange(event) {
  const value = Number(event.target.value)
  if (!Number.isFinite(value) || value <= 0) {
    event.target.value = Number.isFinite(props.cashFlow) ? props.cashFlow : ''
    return
  }
  emit('update:cashFlow', value)
}

function hideSuggestions() {
  window.setTimeout(() => {
    showSuggestions.value = false
  }, 150)
}

function changeClass(value) {
  if (!Number.isFinite(value) || value === 0) return 'muted'
  return value > 0 ? 'positive' : 'negative'
}

function fmtPrice(value) {
  return Number.isFinite(value) ? fmtNumber(value, 2) : '—'
}

function fmtMultiple(value) {
  return Number.isFinite(value) ? `${value.toFixed(1)}×` : '—'
}
</script>

<template>
  <PanelCard
    title="A股公司估值模拟"
    subtitle="输入股票代码或名称，载入最新年报财务数据，自动套入 DCF 曲线并与当前市值对照"
  >
    <template #actions>
      <span v-if="company?.source === 'demo'" class="chip amber" :title="company.warning || ''">演示数据</span>
      <SourceBadge v-if="company" :source="company.source" :label="company.sourceLabel" />
    </template>

    <div class="company-panel">
      <div class="company-search">
        <div class="search-box">
          <input
            v-model="query"
            type="text"
            placeholder="输入 A 股代码或名称，如 600519 / 贵州茅台"
            autocomplete="off"
            @input="onInput"
            @focus="showSuggestions = true"
            @blur="hideSuggestions"
            @keyup.enter="submit($event)"
          />
          <ul v-if="showSuggestions && suggestions.length" class="suggest-list">
            <li v-for="item in suggestions" :key="item.code" @mousedown.prevent="pick(item, $event)">
              <span class="code">{{ item.code }}</span>
              <span class="name">{{ item.name }}</span>
              <span class="market">{{ item.market }}</span>
            </li>
          </ul>
        </div>
        <button class="btn btn-primary" :disabled="loading" @click="submit($event)">
          <span v-if="loading" class="btn-spin"></span>
          {{ loading ? '载入中…' : '载入财务数据' }}
        </button>
        <button v-if="company" class="btn" @click="$emit('clear')">清除</button>
      </div>

      <div class="quick-codes">
        <span class="dim">示例</span>
        <button v-for="item in quickCodes" :key="item.code" @click="loadQuick(item.code, $event)">
          {{ item.name }} <span class="mono">{{ item.code }}</span>
        </button>
      </div>

      <p v-if="error" class="company-error">{{ error }}</p>

      <Transition appear :css="false" @enter="onBodyEnter">
        <div v-if="company" class="company-body">
          <div class="company-head">
            <div class="company-title">
              <span class="company-name">{{ company.name }}</span>
              <span class="company-code mono">{{ company.code }} · {{ company.market }}</span>
            </div>
            <div class="company-price">
              <span>¥{{ fmtPrice(company.price) }}</span>
              <span class="price-change" :class="changeClass(company.changePct)">
                {{ company.changePct == null ? '—' : fmtSigned(company.changePct, 2, '%') }}
              </span>
            </div>
          </div>

          <div class="company-meta">
            <span>总市值 <b>{{ fmtNumber(marketCap, 0) }}</b> 亿</span>
            <span>PE <b>{{ company.pe == null ? '—' : company.pe.toFixed(2) }}</b></span>
            <span>PB <b>{{ company.pb == null ? '—' : company.pb.toFixed(2) }}</b></span>
            <span v-if="company.latestAnnual?.revenue != null">
              营收 <b>{{ fmtNumber(company.latestAnnual.revenue, 0) }}</b> 亿
            </span>
            <span v-if="company.latestAnnual?.roe != null">
              ROE <b>{{ company.latestAnnual.roe.toFixed(2) }}%</b>
            </span>
            <span v-if="company.latestAnnual?.grossMargin != null">
              毛利率 <b>{{ company.latestAnnual.grossMargin.toFixed(2) }}%</b>
            </span>
            <span>年度数据 <b>{{ company.dataAsOf }}</b></span>
            <span v-if="company.latestReport">最新报告 <b>{{ company.latestReport }}</b></span>
            <span v-if="company.quoteTime">行情时间 <b>{{ company.quoteTime }}</b></span>
          </div>

          <p v-if="company.warning" class="company-warning">{{ company.warning }}</p>

          <div class="metric-tabs">
            <button
              v-for="metric in company.metrics"
              :key="metric.key"
              class="metric-tab"
              :class="{ active: metric.key === metricKey }"
              :disabled="!metric.available"
              :title="metric.note"
              @click="selectMetric(metric)"
            >
              <span class="m-label">{{ metric.label }}</span>
              <span class="m-value">
                {{ metric.value == null ? '—' : fmtNumber(metric.value, 1) }}<small>亿</small>
              </span>
              <span class="m-cagr">CAGR {{ metric.cagrDisplay }}</span>
            </button>
          </div>

          <div v-if="company && selectedMetric" class="cf0-editor">
            <div class="cf0-head">
              <span class="cf0-label">{{ cashFlowLabel }}</span>
              <span class="cf0-reported">年报值 {{ fmtNumber(reportedValue, 1) }} 亿</span>
            </div>
            <div class="cf0-row">
              <input
                class="field-input cf0-input"
                type="number"
                min="0.01"
                step="10"
                :value="cashFlow ?? ''"
                @change="onCashFlowChange"
              />
              <span class="field-suffix">亿元</span>
              <span v-if="cashFlowOverridden" class="chip amber">已自定义</span>
              <button v-if="cashFlowOverridden" class="btn btn-sm" @click="$emit('resetCashFlow')">
                恢复年报值
              </button>
              <span class="cf0-hint">修改后立即重算 DCF，不修改原始财务数据</span>
            </div>
          </div>

          <SlideTransition :name="metricTransition" mode="out-in">
            <div v-if="result && marketCap" :key="metricKey" class="company-compare">
              <div class="cmp">
                <span class="k">模型内在价值</span>
                <span class="v">{{ fmtNumber(modelValue, 0) }}<small>亿</small></span>
                <span class="sub">{{ selectedMetric?.label }} DCF · 含利率路径</span>
              </div>
              <div class="cmp">
                <span class="k">当前总市值</span>
                <span class="v">{{ fmtNumber(marketCap, 0) }}<small>亿</small></span>
                <span class="sub">行情总市值</span>
              </div>
              <div class="cmp">
                <span class="k">模型空间</span>
                <span class="v" :class="upsidePct >= 0 ? 'positive' : 'negative'">
                  {{ fmtSigned(upsidePct, 1, '%') }}
                </span>
                <span class="sub">相对当前市值</span>
              </div>
              <div class="cmp">
                <span class="k">市场隐含无风险利率</span>
                <span class="v">{{ impliedRate == null ? '—' : fmtPct(impliedRate, 2) }}</span>
                <span v-if="impliedRate == null" class="sub">当前市值不在曲线覆盖区间</span>
                <span v-else class="sub">
                  静态曲线交点 · 净贴现率 {{ impliedNetDiscount == null ? '—' : fmtPct(impliedNetDiscount, 2) }}
                  <template v-if="impliedSpreadBp != null">
                    （{{ fmtSigned(impliedSpreadBp, 0, 'bp') }} vs 10Y）
                  </template>
                </span>
              </div>
              <div class="cmp">
                <span class="k">{{ multipleLabel }} 实际 / 模型</span>
                <span class="v">{{ fmtMultiple(marketMultiple) }} / {{ fmtMultiple(modelMultiple) }}</span>
                <span class="sub">模型基于当前假设</span>
              </div>
              <div class="cmp">
                <span class="k">模型结论</span>
                <span v-if="conclusion" class="chip" :class="conclusion.tone">{{ conclusion.label }}</span>
                <span v-else class="v">—</span>
                <span class="sub">±20% 为合理区间</span>
              </div>
            </div>
          </SlideTransition>

          <p v-if="result && marketCap" class="company-note">
            模型价值按左侧利率路径假设估值；市场隐含利率按静态 V(r) 曲线与当前市值的交点计算，两者口径不同。
          </p>

          <p class="company-disclaimer">{{ company.disclaimer }}</p>
        </div>
      </Transition>
    </div>
  </PanelCard>
</template>
