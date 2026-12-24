<script setup>
import { computed, onMounted, ref } from 'vue'

import { api } from '../api/client'
import { useSnapshot } from '../composables/useSnapshot'
import PanelCard from '../components/PanelCard.vue'
import RegimeMatrix from '../components/RegimeMatrix.vue'
import { fmtPct, fmtSigned } from '../utils/format'

const { state: snapshotState, refresh: refreshSnapshot } = useSnapshot()
const theory = ref(null)
const errorText = ref('')

onMounted(async () => {
  try {
    const [theoryData] = await Promise.all([api.get('/api/theory'), refreshSnapshot()])
    theory.value = theoryData
  } catch (error) {
    errorText.value = error.message
  }
})

const levels = computed(() => theory.value?.waterLevels || [])
const formulas = computed(() => theory.value?.formulas || [])
const regime = computed(() => snapshotState.data?.regime || regimeExample)

const regimeExample = {
  columns: [
    { direction: -1, label: '盈利下修' },
    { direction: 0, label: '盈利持平' },
    { direction: 1, label: '盈利上修' },
  ],
  matrix: [
    {
      rateDirection: 1,
      rateLabel: '上行',
      cells: [
        { rateDirection: 1, earningsDirection: -1, label: '戴维斯双杀', severity: 4, tone: 'danger', active: false },
        { rateDirection: 1, earningsDirection: 0, label: '纯杀估值', severity: 3, tone: 'warning', active: false },
        { rateDirection: 1, earningsDirection: 1, label: '纯杀估值', severity: 3, tone: 'warning', active: true },
      ],
    },
    {
      rateDirection: 0,
      rateLabel: '持平',
      cells: [
        { rateDirection: 0, earningsDirection: -1, label: '盈利承压', severity: 2, tone: 'warning', active: false },
        { rateDirection: 0, earningsDirection: 0, label: '中性观望', severity: 1, tone: 'neutral', active: false },
        { rateDirection: 0, earningsDirection: 1, label: '盈利驱动', severity: 1, tone: 'opportunity', active: false },
      ],
    },
    {
      rateDirection: -1,
      rateLabel: '下行',
      cells: [
        { rateDirection: -1, earningsDirection: -1, label: '衰退式宽松', severity: 3, tone: 'warning', active: false },
        { rateDirection: -1, earningsDirection: 0, label: '估值修复', severity: 1, tone: 'opportunity', active: false },
        { rateDirection: -1, earningsDirection: 1, label: '戴维斯双杀', severity: 1, tone: 'opportunity', active: false },
      ],
    },
  ],
  severity: 3,
  tone: 'warning',
  label: '纯杀估值',
  headline: '利率上行 + 盈利上修：估值承压，但分子提供缓冲。',
  rateChangeBp: 0,
  earningsChange: 0,
}
</script>

<template>
  <div v-if="errorText && !theory" class="panel">
    <div class="empty">{{ errorText }}</div>
  </div>

  <div v-else-if="theory" class="stack fade-in">
    <div class="panel">
      <div class="formula-hero">
        <div>
          <div class="formula-big">V = CF / r</div>
          <p class="formula-note">
            利率是估值的重力。把现金流（分子）与无风险利率、风险溢价（分母）的非线性耦合显式化，
            就能把「利率预期变化」翻译成可观测、可交易的估值水位。
          </p>
          <div class="row" style="margin-top: 16px">
            <span class="chip teal">四大水位象限</span>
            <span class="chip">25bp 边际敏感度</span>
            <span class="chip">MWI 综合水位</span>
            <span class="chip">戴维斯双击 / 双杀</span>
          </div>
        </div>
        <div class="hero-metrics">
          <div class="hero-metric">
            <span class="label">当前 10Y 水位</span>
            <span class="value">{{ fmtPct(theory.currentRate, 2) }}</span>
            <span class="hint">{{ theory.currentZone?.name || '—' }}</span>
          </div>
          <div class="hero-metric">
            <span class="label">25bp 解析冲击</span>
            <span class="value negative">{{ fmtSigned(theory.currentImpactPct, 2, '%') }}</span>
            <span class="hint">ΔV/V ≈ −Δr / r</span>
          </div>
          <div class="hero-metric">
            <span class="label">参考 DCF 冲击</span>
            <span class="value negative">{{ fmtSigned(theory.currentDcfImpactPct, 2, '%') }}</span>
            <span class="hint">含增长与久期效应</span>
          </div>
        </div>
      </div>
    </div>

    <PanelCard title="市场水位分级" subtitle="以无风险利率绝对水平为锚的四大象限">
      <div class="zone-grid">
        <div
          v-for="zone in levels"
          :key="zone.id"
          class="zone-card"
          :class="{ current: zone.current }"
          :style="{ '--zone-color': zone.color, '--zone-tint': `${zone.color}12`, '--zone-border': `${zone.color}66` }"
        >
          <div class="top">
            <span>{{ zone.shortName }}</span>
            <span class="mono">{{ zone.rangeLabel }}</span>
          </div>
          <div class="name">{{ zone.name }}</div>
          <div class="range">25bp 冲击 {{ zone.bandLabel }}</div>
          <p class="desc">{{ zone.description }}</p>
          <p class="strategy"><span class="dim">策略 · </span>{{ zone.strategy }}</p>
        </div>
      </div>
    </PanelCard>

    <div class="grid-12">
      <div class="col-7">
        <PanelCard title="核心公式" subtitle="从永续年金到非线性敏感度">
          <div class="formula-grid">
            <div v-for="formula in formulas" :key="formula.id" class="formula-card">
              <div class="title">
                <span>{{ formula.title }}</span>
                <span class="mono">{{ formula.id }}</span>
              </div>
              <div class="expr">{{ formula.expression }}</div>
              <p class="note">{{ formula.note }}</p>
            </div>
          </div>
        </PanelCard>
      </div>
      <div class="col-5">
        <PanelCard title="MWI 权重与刻度" subtitle="0 = 低压宽松 · 100 = 高压紧缩">
          <div class="mwi-config">
            <div class="mwi-formula mono">MWI = ω₁·(r/r_max) − ω₂·(g/g_max) + ω₃·(rp/rp_max)</div>
            <div class="weight-list">
              <div v-for="(value, key) in theory.mwi.weights" :key="key" class="weight-row">
                <span>{{ key === 'rate' ? '利率压力 ω₁' : key === 'growth' ? '盈利支撑 ω₂' : '风险溢价 ω₃' }}</span>
                <span class="mono">{{ value.toFixed(2) }}</span>
              </div>
            </div>
            <div class="weight-list">
              <div v-for="(value, key) in theory.mwi.normalizers" :key="key" class="weight-row">
                <span>{{ key === 'rate_max' ? 'r_max' : key === 'growth_max' ? 'g_max' : 'rp_max' }}</span>
                <span class="mono">{{ fmtPct(value) }}</span>
              </div>
            </div>
            <div class="level-bands">
              <span v-for="item in theory.mwi.levels" :key="item.upper" class="chip">{{ item.label }}</span>
            </div>
          </div>
        </PanelCard>
      </div>
    </div>

    <div class="grid-12">
      <div class="col-6">
        <PanelCard title="宏观联动矩阵" subtitle="九宫格状态机：利率方向 × 盈利修正方向">
          <RegimeMatrix :regime="regime" />
          <template #footer>
            <span>S1 机会 · S2 观察 · S3 警示 · S4 防御</span>
          </template>
        </PanelCard>
      </div>
      <div class="col-6">
        <PanelCard title="25bp 敏感度对照" subtitle="解析式与参考 DCF 的对照">
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>水位</th>
                  <th class="num">代表利率</th>
                  <th class="num">解析冲击</th>
                  <th class="num">DCF 冲击</th>
                  <th class="num">参考倍数</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="zone in levels" :key="zone.id" :class="{ highlight: zone.current }">
                  <td>{{ zone.shortName }}</td>
                  <td class="num">{{ fmtPct(zone.probeRate, 2) }}</td>
                  <td class="num negative">{{ fmtSigned(zone.impactPct, 2, '%') }}</td>
                  <td class="num negative">{{ fmtSigned(zone.dcfImpactPct, 2, '%') }}</td>
                  <td class="num">{{ zone.multiple.toFixed(1) }}×</td>
                </tr>
              </tbody>
            </table>
          </div>
          <template #footer>
            <span>解析式：ΔV/V ≈ −0.25 / r；DCF 含增长路径与终端价值。</span>
          </template>
        </PanelCard>
      </div>
    </div>

    <div class="disclaimer">
      <strong>方法论边界</strong>
      <p>
        本系统以永续年金 / 戈登增长为理论骨架，DCF 结果对永续增长率与风险溢价高度敏感；
        MWI 权重与水位阈值是可调参数，并非市场共识。所有输出仅用于研究与教学，不构成任何投资建议。
      </p>
    </div>
  </div>
</template>

<style scoped>
.hero-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.hero-metric {
  padding: 14px;
  border: 1px solid rgba(186, 148, 148, 0.21);
  border-radius: 10px;
  background: linear-gradient(180deg, rgba(36, 36, 45, 0.72), rgba(30, 30, 37, 0.82));
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hero-metric .label {
  font-size: 10px;
  color: var(--muted);
}
.hero-metric .value {
  font-family: var(--mono);
  font-size: 21px;
  font-weight: 600;
}
.hero-metric .hint {
  font-size: 9px;
  color: var(--dim);
}
.zone-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}
.mwi-config {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.mwi-formula {
  font-size: 12px;
  color: var(--teal);
  line-height: 1.6;
  word-break: break-word;
}
.weight-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.weight-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 11px;
  color: var(--muted);
  padding-bottom: 5px;
  border-bottom: 1px dashed rgba(186, 148, 148, 0.14);
}
.level-bands {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.disclaimer {
  padding: 18px 20px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius);
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.75;
}
.disclaimer strong {
  color: var(--text-2);
  display: block;
  margin-bottom: 4px;
  font-size: 12px;
}
@media (max-width: 1240px) {
  .zone-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .zone-grid,
  .hero-metrics {
    grid-template-columns: 1fr;
  }
}
</style>
