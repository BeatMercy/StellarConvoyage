<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { api } from '../api/client'
import { useSnapshot } from '../composables/useSnapshot'
import { useToast } from '../composables/useToast'
import { fmtBp, fmtDate, fmtNumber, fmtPoints, fmtSigned, timeAgo, zoneBorder, zoneTint, zoneVar } from '../utils/format'
import { useTabSlide } from '../composables/useTabSlide'
import SlideTransition from '../components/SlideTransition.vue'

import KpiCard from '../components/KpiCard.vue'
import PanelCard from '../components/PanelCard.vue'
import SourceBadge from '../components/SourceBadge.vue'
import WaterLevelBand from '../components/WaterLevelBand.vue'
import ShockLadder from '../components/ShockLadder.vue'
import RegimeMatrix from '../components/RegimeMatrix.vue'
import AdvisoryCard from '../components/AdvisoryCard.vue'
import TermStructure from '../components/TermStructure.vue'
import MwiPanel from '../components/MwiPanel.vue'
import RateHistoryChart from '../components/charts/RateHistoryChart.vue'
import ValuationCurveChart from '../components/charts/ValuationCurveChart.vue'
import AmvChart from '../components/charts/AmvChart.vue'

const { state, refresh } = useSnapshot()
const { push } = useToast()

const snapshot = computed(() => state.data)
const loading = computed(() => state.loading && !state.data)

const ranges = [
  { label: '1Y', days: 365 },
  { label: '3Y', days: 1095 },
  { label: '5Y', days: 1825 },
  { label: 'MAX', days: 3650 },
]
const rangeDays = ref(1095)
// 区间 Tab 切换时，利率走势图按选项顺序左右平移
const rangeIndex = computed(() => ranges.findIndex((item) => item.days === rangeDays.value))
const rangeTransition = useTabSlide(rangeIndex)
const history = ref(null)
const historyLoading = ref(false)
const amvHistory = ref(null)
const amvLoading = ref(false)
const amvModelHistory = ref(null)
const amvModelLoading = ref(false)

async function loadHistory() {
  historyLoading.value = true
  try {
    history.value = await api.get('/api/rates/history', {
      series: 'DGS10,DGS30,DGS2,EFFR',
      days: rangeDays.value,
    })
  } catch (error) {
    push(error.message, 'error')
  } finally {
    historyLoading.value = false
  }
}

async function loadAmvHistory() {
  amvLoading.value = true
  try {
    amvHistory.value = await api.get('/api/rates/history', {
      series: 'AMV',
      days: 365,
    })
  } catch (error) {
    push(error.message, 'error')
  } finally {
    amvLoading.value = false
  }
}

async function loadAmvModelHistory() {
  amvModelLoading.value = true
  try {
    amvModelHistory.value = await api.get('/api/rates/history', {
      series: 'AMV_MODEL',
      days: 7000,
    })
  } catch (error) {
    push(error.message, 'error')
  } finally {
    amvModelLoading.value = false
  }
}

onMounted(async () => {
  await refresh()
  loadHistory()
  loadAmvHistory()
  loadAmvModelHistory()
})

watch(rangeDays, loadHistory)
watch(
  () => state.data?.sync?.lastRun?.id,
  (value, previous) => {
    if (value && value !== previous) {
      loadHistory()
      loadAmvHistory()
      loadAmvModelHistory()
    }
  },
)

const kpis = computed(() => {
  const data = snapshot.value
  if (!data) return []
  const rates = data.rates
  return [
    {
      key: 'DGS10',
      label: '10Y 美债收益率',
      value: Number(rates.DGS10.value).toFixed(2),
      unit: '%',
      badge: 'DGS10',
      deltaText: `20日 ${fmtBp(rates.DGS10.change20dBp)}`,
      deltaValue: rates.DGS10.change20d,
      deltaInvert: true,
      hint: '全球资产定价锚',
      accent: 'series-1',
      spark: rates.DGS10.spark,
    },
    {
      key: 'DGS30',
      label: '30Y 美债收益率',
      value: Number(rates.DGS30.value).toFixed(2),
      unit: '%',
      badge: 'DGS30',
      deltaText: `20日 ${fmtBp((rates.DGS30.change20d ?? 0) * 100)}`,
      deltaValue: rates.DGS30.change20d,
      deltaInvert: true,
      hint: '长期通胀与期限溢价',
      accent: 'series-5',
      spark: rates.DGS30.spark,
    },
    {
      key: 'EFFR',
      label: '联邦基金有效利率',
      value: Number(rates.EFFR.value).toFixed(2),
      unit: '%',
      badge: 'EFFR',
      deltaText: `20日 ${fmtBp((rates.EFFR.change20d ?? 0) * 100)}`,
      deltaValue: rates.EFFR.change20d,
      deltaInvert: true,
      hint: '隔夜政策利率',
      accent: 'series-2',
      spark: rates.EFFR.spark,
    },
    {
      key: 'T10Y2Y',
      label: '期限利差 10Y − 2Y',
      value: `${data.termSpread.value >= 0 ? '+' : ''}${Number(data.termSpread.value).toFixed(2)}`,
      unit: '%',
      badge: data.termSpread.inverted ? '倒挂' : '正常',
      deltaText: data.termSpread.inverted ? '曲线倒挂 · 紧缩信号' : '曲线正常陡峭',
      deltaValue: null,
      hint: '衰退与紧缩压力',
      accent: 'series-4',
      spark: rates.T10Y2Y.spark,
    },
    {
      key: 'IMPACT',
      label: '25bp 估值冲击',
      value: Number(data.impact.per25bpPct).toFixed(2),
      unit: '%',
      badge: '25BP',
      deltaText: `参考久期 ${Number(data.impact.duration).toFixed(1)} 年`,
      deltaValue: null,
      hint: '永续模型解析弹性',
      accent: 'series-3',
      spark: [],
    },
  ]
})

const referenceLabel = computed(() => {
  const model = snapshot.value?.referenceModel
  if (!model) return ''
  return `CF ${model.cashFlow} · g ${(model.terminalGrowth * 100).toFixed(0)}% · 溢价 ${(
    model.riskPremium * 100
  ).toFixed(1)}%`
})

const sourceSeries = computed(() => {
  const status = snapshot.value?.dataStatus?.series || []
  const ids = ['DGS10', 'DGS30', 'DGS2', 'EFFR', 'HYOAS']
  return status.filter((item) => ids.includes(item.id))
})

function signalClass(tone) {
  return { opportunity: 'green', warning: 'amber', neutral: 'teal' }[tone] || 'teal'
}

const modelCoefficientRows = computed(() => {
  const coefficients = snapshot.value?.amvModel?.coefficients
  if (!coefficients) return []
  const labels = {
    intercept: '常数项',
    mem250: '250日成交记忆',
    mem120: '120日成交记忆',
    mem90: '90日成交记忆',
    float_mv: '流通市值',
    free_mv: '自由流通市值',
    amount: '当日成交',
  }
  return Object.entries(coefficients).map(([key, value]) => ({
    key: labels[key] || key,
    value: Number(value).toFixed(4),
  }))
})
</script>

<template>
  <div v-if="loading" class="stack">
    <div class="kpi-grid stagger-mask">
      <div v-for="n in 5" :key="n" class="skeleton skeleton-kpi"></div>
    </div>
    <div class="skeleton skeleton-block" style="height: 9.5rem"></div>
    <div class="grid-12">
      <div class="col-8"><div class="skeleton skeleton-block"></div></div>
      <div class="col-4"><div class="skeleton skeleton-block"></div></div>
    </div>
  </div>

  <div v-else-if="!snapshot" class="panel">
    <div class="empty">
      <p>{{ state.error || '暂无可用的市场数据' }}</p>
      <button class="btn btn-primary" style="margin-top: 0.75rem" @click="refresh(true)">重试</button>
    </div>
  </div>

  <div v-else class="stack fade-in">
    <!-- KPI -->
    <div class="kpi-grid">
      <KpiCard
        v-for="item in kpis"
        :key="item.key"
        :label="item.label"
        :value="item.value"
        :unit="item.unit"
        :badge="item.badge"
        :delta-text="item.deltaText"
        :delta-value="item.deltaValue"
        :delta-invert="item.deltaInvert"
        :hint="item.hint"
        :accent="item.accent"
        :spark="item.spark"
      />
    </div>

    <!-- 水位 -->
    <PanelCard
      title="市场水位"
      subtitle="以 10Y 无风险利率为锚，25bp 边际冲击对应估值变动"
    >
      <template #actions>
        <span
          class="chip"
          :style="{
            color: zoneVar(snapshot.zone.level),
            background: zoneTint(snapshot.zone.level),
            borderColor: zoneBorder(snapshot.zone.level),
          }"
        >
          {{ snapshot.zone.shortName }} · {{ snapshot.zone.name }}
        </span>
        <span class="chip red">25bp 估值 {{ fmtSigned(snapshot.impact.per25bpPct, 2, '%') }}</span>
      </template>
      <WaterLevelBand :zones="snapshot.zones" :zone="snapshot.zone" :rate="snapshot.impact.rate" />
    </PanelCard>

    <!-- 0AMV 活跃市值 -->
    <PanelCard
      v-if="snapshot.amv"
      title="0AMV 活跃市值"
      subtitle="指南针活跃市值指数（活筹指数）· 日线 · 截图 + 每日同步"
    >
      <template #actions>
        <span class="chip" :class="signalClass(snapshot.amv.signal.tone)">
          {{ snapshot.amv.signal.label }}
        </span>
        <SourceBadge :source="snapshot.amv.source" :label="snapshot.amv.sourceLabel" />
      </template>
      <div class="grid-12">
        <div class="col-8">
          <AmvChart :data="amvHistory" :loading="amvLoading" height="16rem" />
        </div>
        <div class="col-4">
          <div class="amv-stats">
            <div class="amv-stat">
              <span class="k">最新 0AMV</span>
              <span class="v">{{ fmtNumber(snapshot.amv.value, 0) }}</span>
              <span class="sub">{{ fmtDate(snapshot.amv.date, true) }}</span>
            </div>
            <div class="amv-stat">
              <span class="k">20 日变化</span>
              <span class="v" :class="snapshot.amv.change20d >= 0 ? 'tk-up' : 'tk-down'">
                {{ fmtSigned(snapshot.amv.change20d, 0) }}
              </span>
              <span class="sub">{{ fmtSigned(snapshot.amv.change20dPct, 2, '%') }}</span>
            </div>
            <div class="amv-stat">
              <span class="k">5 日均线</span>
              <span class="v">{{ fmtNumber(snapshot.amv.ma5, 0) }}</span>
              <span class="sub">
                {{ snapshot.amv.value >= snapshot.amv.ma5 ? '指数在均线上方' : '指数在均线下方' }}
              </span>
            </div>
            <div class="amv-stat">
              <span class="k">20 日均线</span>
              <span class="v">{{ fmtNumber(snapshot.amv.ma20, 0) }}</span>
              <span class="sub">60 日位置 {{ snapshot.amv.positionPct == null ? '—' : snapshot.amv.positionPct.toFixed(0) }}%</span>
            </div>
          </div>
          <div class="amv-signal">
            <div class="amv-signal-head">
              <span class="chip" :class="signalClass(snapshot.amv.signal.tone)">{{ snapshot.amv.signal.label }}</span>
              <span class="tiny dim">0AMV vs MA5</span>
            </div>
            <p>{{ snapshot.amv.signal.description }}</p>
            <div class="amv-range">
              <span class="mono">{{ fmtNumber(snapshot.amv.low60, 0) }}</span>
              <div class="amv-track">
                <i :style="{ width: `${snapshot.amv.positionPct ?? 0}%` }"></i>
              </div>
              <span class="mono">{{ fmtNumber(snapshot.amv.high60, 0) }}</span>
            </div>
            <span class="tiny dim">60 日区间位置</span>
          </div>
        </div>
      </div>
      <template #footer>
        <span>
          来源：{{ snapshot.amv.sourceLabel }} · {{ snapshot.amv.first }} ~ {{ snapshot.amv.last }} ·
          {{ snapshot.amv.count }} 个交易日
        </span>
        <span>截图 + 东财/腾讯全A每日同步，日期按 A 股交易日历对齐，非官方实时接口</span>
      </template>
    </PanelCard>

    <!-- 0AMV 全 A 重建 -->
    <PanelCard
      v-if="snapshot.amvModel"
      title="0AMV 全 A 重建"
      subtitle="全 A 股活跃筹码池 · 东财公开日线与历史股本 · 2010–2026"
    >
      <template #actions>
        <span class="chip teal">训练 R² {{ snapshot.amvModel.train.r2.toFixed(3) }}</span>
        <SourceBadge :source="snapshot.amvModel.source" :label="snapshot.amvModel.sourceLabel" />
      </template>
      <div class="grid-12">
        <div class="col-8">
          <AmvChart
            :data="amvModelHistory"
            :loading="amvModelLoading"
            series-name="全A重建"
            color="series-2"
            height="16rem"
          />
        </div>
        <div class="col-4">
          <div class="amv-stats">
            <div class="amv-stat">
              <span class="k">最新重建 0AMV</span>
              <span class="v">{{ fmtNumber(snapshot.amvModel.value, 0) }}</span>
              <span class="sub">{{ snapshot.amvModel.date }}</span>
            </div>
            <div class="amv-stat">
              <span class="k">与截图差异</span>
              <span class="v" :class="snapshot.amvModel.screenshot.diffPct >= 0 ? 'positive' : 'negative'">
                {{ fmtSigned(snapshot.amvModel.screenshot.diffPct, 2, '%') }}
              </span>
              <span class="sub">截图 {{ fmtNumber(snapshot.amvModel.screenshot.value, 0) }}</span>
            </div>
            <div class="amv-stat">
              <span class="k">20 日变化</span>
              <span class="v" :class="snapshot.amvModel.change20d >= 0 ? 'tk-up' : 'tk-down'">
                {{ fmtSigned(snapshot.amvModel.change20d, 0) }}
              </span>
              <span class="sub">{{ fmtSigned(snapshot.amvModel.change20dPct, 2, '%') }}</span>
            </div>
            <div class="amv-stat">
              <span class="k">60 日位置</span>
              <span class="v">{{ snapshot.amvModel.positionPct == null ? '—' : snapshot.amvModel.positionPct.toFixed(0) }}%</span>
              <span class="sub">{{ fmtNumber(snapshot.amvModel.low60, 0) }} ~ {{ fmtNumber(snapshot.amvModel.high60, 0) }}</span>
            </div>
          </div>
          <div class="amv-signal model-signal">
            <div class="amv-signal-head">
              <span class="chip teal">因子拟合</span>
              <span class="tiny dim">{{ snapshot.amvModel.first }} ~ {{ snapshot.amvModel.last }}</span>
            </div>
            <div class="model-grid">
              <div>
                <span class="k">训练 R² / MAE</span>
                <b>{{ snapshot.amvModel.train.r2.toFixed(3) }} / {{ snapshot.amvModel.train.maePct.toFixed(1) }}%</b>
              </div>
              <div>
                <span class="k">样本外 R² / MAE</span>
                <b>{{ snapshot.amvModel.test.r2.toFixed(3) }} / {{ snapshot.amvModel.test.maePct.toFixed(1) }}%</b>
              </div>
              <div>
                <span class="k">截图校验 MAE</span>
                <b>{{ snapshot.amvModel.validation.scaledMaePct?.toFixed(2) }}%</b>
              </div>
              <div>
                <span class="k">中位比值</span>
                <b>{{ snapshot.amvModel.validation.medianRatio?.toFixed(4) }}</b>
              </div>
            </div>
            <p>与截图 211 个交易日对比，中位比值接近 1；因子系数为重新拟合，与图中原始系数不同。</p>
          </div>
          <details class="model-coeffs">
            <summary>因子系数（重新拟合）</summary>
            <div class="coef-grid">
              <span v-for="row in modelCoefficientRows" :key="row.key">
                <i>{{ row.key }}</i><b>{{ row.value }}</b>
              </span>
            </div>
          </details>
        </div>
      </div>
      <template #footer>
        <span>全 A 共 {{ snapshot.amvModel.count }} 个交易日 · 换手率为成交量/流通股本 · λ=0.9235</span>
        <span>重建序列用于研究，不是指南针官方数据；2010–2023 存在幸存者偏。</span>
      </template>
    </PanelCard>

    <!-- 利率走势 + MWI -->
    <div class="grid-12">
      <div class="col-8">
        <PanelCard title="利率走势" subtitle="10Y / 30Y / 2Y 美债与联邦基金有效利率" tight>
          <template #actions>
            <div class="segmented">
              <button
                v-for="item in ranges"
                :key="item.days"
                :class="{ active: rangeDays === item.days }"
                @click="rangeDays = item.days"
              >
                {{ item.label }}
              </button>
            </div>
          </template>
          <SlideTransition :name="rangeTransition" mode="out-in">
            <RateHistoryChart :key="rangeDays" :data="history" :loading="historyLoading" height="19rem" />
          </SlideTransition>
        </PanelCard>
      </div>
      <div class="col-4">
        <PanelCard title="综合宏观水位 MWI" subtitle="利率压力 − 盈利支撑 + 风险溢价">
          <template #actions>
            <span class="chip" :class="snapshot.mwi.value >= 60 ? 'amber' : 'teal'">
              {{ snapshot.mwi.level }}
            </span>
          </template>
          <MwiPanel :mwi="snapshot.mwi" />
        </PanelCard>
      </div>
    </div>

    <!-- 估值曲线 + 冲击阶梯 -->
    <div class="grid-12">
      <div class="col-7">
        <PanelCard title="估值水位曲线" subtitle="参考模型内在价值随无风险利率的非线性变化">
          <template #actions>
            <span class="chip">{{ referenceLabel }}</span>
          </template>
          <ValuationCurveChart
            :curve="snapshot.curve"
            :zones="snapshot.zones"
            :market-rate="snapshot.impact.rate"
            :market-value="snapshot.reference.value"
            height="20.5rem"
          />
          <template #footer>
            <span>当前 10Y {{ fmtPoints(snapshot.impact.rate * 100, 2) }}% ，参考模型估值倍数 {{ snapshot.reference.multiple.toFixed(1) }}×</span>
            <span>对数坐标 · 低利率区间斜率显著陡峭</span>
          </template>
        </PanelCard>
      </div>
      <div class="col-5">
        <PanelCard title="25bp 冲击阶梯" subtitle="对整条利率曲线做平行移动">
          <ShockLadder :ladder="snapshot.ladder" />
          <template #footer>
            <span>0bp 为当前 10Y 水平</span>
            <span class="mono">凸性使上行与下行冲击不对称</span>
          </template>
        </PanelCard>
      </div>
    </div>

    <!-- 联动矩阵 + 姿态 + 期限结构 -->
    <div class="grid-12">
      <div class="col-5">
        <PanelCard title="宏观联动矩阵" subtitle="利率方向 × 盈利修正方向（20 个交易日）">
          <template #actions>
            <span class="chip" :class="snapshot.rates.EPS_REVISION.source === 'seed' ? 'amber' : 'green'">
              盈利动量：{{ snapshot.rates.EPS_REVISION.source === 'seed' ? '演示代理' : snapshot.rates.EPS_REVISION.sourceLabel }}
            </span>
          </template>
          <RegimeMatrix :regime="snapshot.regime" />
        </PanelCard>
      </div>
      <div class="col-4">
        <PanelCard title="宏观姿态与行动" subtitle="由水位、MWI 与联动状态合成">
          <AdvisoryCard :advisory="snapshot.advisory" />
        </PanelCard>
      </div>
      <div class="col-3">
        <PanelCard title="期限结构" subtitle="当前收益率曲线形态">
          <TermStructure :items="snapshot.termStructure" :spread="snapshot.termSpread" />
          <template #footer>
            <span>10Y − 2Y 为曲线陡峭度</span>
          </template>
        </PanelCard>
      </div>
    </div>

    <!-- 数据源 -->
    <PanelCard title="数据源状态" subtitle="真实数据同步后自动覆盖离线演示数据">
      <template #actions>
        <span class="chip" :class="snapshot.dataMode === 'live' ? 'green' : 'amber'">
          {{ snapshot.dataModeLabel }}
        </span>
        <RouterLink to="/data" class="btn btn-sm">数据中心 →</RouterLink>
      </template>
      <div class="source-grid">
        <div v-for="item in sourceSeries" :key="item.id" class="source-item">
          <div style="min-width: 0">
            <div class="strong" style="font-size: 0.8125rem">{{ item.shortName }}</div>
            <div class="ellipsis tiny dim">{{ item.name }}</div>
          </div>
          <div style="text-align: right">
            <div class="mono" style="font-size: 0.875rem">{{ item.value?.toFixed(2) }}%</div>
            <SourceBadge :source="item.source" :label="item.sourceLabel" />
          </div>
        </div>
      </div>
      <template #footer>
        <span>
          共 {{ snapshot.dataStatus.coverage.totalObservations }} 个观测 · {{ snapshot.dataStatus.coverage.firstDate }} ~
          {{ snapshot.dataStatus.coverage.lastDate }}
        </span>
        <span>最近同步：{{ timeAgo(snapshot.sync.lastSyncAt) }} · 更新于 {{ fmtDate(snapshot.asOf, true) }}</span>
      </template>
    </PanelCard>
  </div>
</template>
