<script setup>
import { computed, onMounted, ref, watch } from 'vue'

import { api } from '../api/client'
import { useSync } from '../composables/useSync'
import { useToast } from '../composables/useToast'
import { fmtDate, fmtDateTime, fmtNumber, timeAgo } from '../utils/format'

import PanelCard from '../components/PanelCard.vue'
import SourceBadge from '../components/SourceBadge.vue'

const { push } = useToast()
const { state: syncState, trigger, refreshStatus } = useSync()

const info = ref(null)
const loading = ref(true)
const errorText = ref('')

async function load() {
  loading.value = true
  try {
    info.value = await api.get('/api/system/info')
    errorText.value = ''
  } catch (error) {
    errorText.value = error.message
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  await load()
  refreshStatus()
})

watch(
  () => syncState.running,
  (running, previous) => {
    if (previous && !running) load()
  },
)

const data = computed(() => info.value?.data || null)
const mode = computed(() => data.value?.mode || 'demo')
const stats = computed(() => {
  if (!data.value) return []
  return [
    {
      label: '数据模式',
      value: data.value.modeLabel,
      sub: data.value.autoSync ? '自动同步已开启' : '自动同步已关闭',
    },
    {
      label: '观测总数',
      value: fmtNumber(data.value.coverage.totalObservations, 0),
      sub: `${data.value.coverage.seriesCount} 条序列`,
    },
    {
      label: '覆盖区间',
      value: `${fmtDate(data.value.coverage.firstDate, true)} 起`,
      sub: `最新 ${fmtDate(data.value.coverage.lastDate, true)}`,
    },
    {
      label: '最近同步',
      value: timeAgo(data.value.lastSyncAt),
      sub: data.value.lastSyncAt ? fmtDateTime(data.value.lastSyncAt) : '尚未执行',
    },
  ]
})

const runs = computed(() => info.value?.syncRuns || [])
const series = computed(() => data.value?.series || [])

const exportLinks = [
  { label: '导出 1Y', days: 365 },
  { label: '导出 5Y', days: 1825 },
  { label: '导出 MAX', days: 3650 },
]

function statusClass(status) {
  if (status === 'success') return 'green'
  if (status === 'partial') return 'amber'
  if (status === 'failed') return 'red'
  return 'teal'
}

function statusLabel(status) {
  return { success: '成功', partial: '部分成功', failed: '失败', running: '运行中' }[status] || status
}

async function onSync() {
  await trigger()
}
</script>

<template>
  <div class="stack fade-in">
    <div v-if="errorText && !info" class="panel">
      <div class="empty">
        <p>{{ errorText }}</p>
        <button class="btn btn-primary" style="margin-top: 12px" @click="load">重试</button>
      </div>
    </div>

    <template v-else>
      <div class="stat-strip">
        <div v-for="item in stats" :key="item.label" class="stat">
          <div class="label">{{ item.label }}</div>
          <div class="value">{{ item.value }}</div>
          <div class="sub">{{ item.sub }}</div>
        </div>
      </div>

      <PanelCard
        title="数据源与同步"
        subtitle="按优先级自动降级：FRED → 美国财政部 → 纽约联储"
      >
        <template #actions>
          <span class="badge" :class="mode">
            <i class="badge-dot"></i>
            {{ data?.modeLabel }}
          </span>
          <button class="btn btn-sm" :disabled="syncState.running" @click="onSync">
            <span v-if="syncState.running" class="btn-spin"></span>
            {{ syncState.running ? '同步中…' : '立即同步' }}
          </button>
          <a
            v-for="link in exportLinks"
            :key="link.days"
            class="btn btn-sm"
            :href="`/api/rates/export?series=DGS10,DGS30,DGS2,EFFR,HYOAS&days=${link.days}`"
          >
            {{ link.label }}
          </a>
        </template>

        <div class="sync-flow">
          <div class="flow-node">
            <div class="name">FRED · 圣路易斯联储</div>
            <div class="desc">DGS2 / DGS10 / DGS30 / DFF / HY OAS，主数据源</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="name">美国财政部</div>
            <div class="desc">每日国债收益率曲线，FRED 不可达时接管 2Y/10Y/30Y</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="name">纽约联储</div>
            <div class="desc">EFFR 有效联邦基金利率，作为隔夜利率降级源</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="name">本地派生</div>
            <div class="desc">10Y − 2Y 期限利差、MWI、25bp 敏感度</div>
          </div>
        </div>
        <div v-if="syncState.running" class="sync-progress">
          <span class="spinner"></span>
          <span>{{ syncState.message }}</span>
          <span class="mono">{{ syncState.progress }}%</span>
        </div>
      </PanelCard>

      <PanelCard title="序列覆盖度" subtitle="真实数据落库后会自动覆盖同序列的离线演示数据">
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>序列</th>
                <th class="num">最新值</th>
                <th>最新日期</th>
                <th>来源</th>
                <th>覆盖区间</th>
                <th class="num">观测数</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in series" :key="item.id">
                <td>
                  <span class="cell-main strong">{{ item.shortName }}</span>
                  <span class="cell-sub">{{ item.name }}</span>
                </td>
                <td class="num">
                  {{ item.value == null ? '—' : item.value.toFixed(2) }}{{ item.unit === '%' ? '%' : item.unit === '点' ? ' 点' : '' }}
                </td>
                <td class="mono">{{ item.date || '—' }}</td>
                <td><SourceBadge :source="item.source" :label="item.sourceLabel" /></td>
                <td class="mono tiny">
                  {{ item.first || '—' }} ~ {{ item.last || '—' }}
                </td>
                <td class="num">{{ fmtNumber(item.count, 0) }}</td>
                <td class="tiny dim" style="max-width: 260px; white-space: normal">{{ item.description }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </PanelCard>

      <PanelCard title="同步历史" subtitle="最近 8 次同步任务">
        <div v-if="!runs.length" class="empty">尚未执行过真实数据同步</div>
        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>时间</th>
                <th>触发</th>
                <th>状态</th>
                <th class="num">点位</th>
                <th>结果</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in runs" :key="run.id">
                <td class="mono">{{ fmtDateTime(run.finished_at || run.started_at) }}</td>
                <td>{{ run.trigger === 'auto' ? '自动' : '手动' }}</td>
                <td>
                  <span class="chip" :class="statusClass(run.status)">{{ statusLabel(run.status) }}</span>
                </td>
                <td class="num">{{ fmtNumber(run.points, 0) }}</td>
                <td class="tiny" style="white-space: normal; max-width: 520px">{{ run.message || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <template #footer>
          <span>同步采用「先写真实数据、后清除演示数据」的顺序，失败时不会破坏已有数据。</span>
        </template>
      </PanelCard>

      <PanelCard title="数据说明" subtitle="透明度与使用边界">
        <div class="notes-grid">
          <div>
            <h3>真实数据</h3>
            <p>10Y / 30Y / 2Y 美债与 EFFR 优先取 FRED；不可达时自动降级至美国财政部与纽约联储，来源在序列中逐条标记。</p>
          </div>
          <div>
            <h3>离线演示</h3>
            <p>首次启动数据库为空时，会生成 2018 年至今的演示序列，保证断网环境可完整体验；同步成功后自动替换为真实数据。</p>
          </div>
          <div>
            <h3>盈利修正动量</h3>
            <p>EPS 修正广度没有公开的免费日频接口，当前使用演示代理序列驱动联动矩阵，仅用于展示方法论。</p>
          </div>
          <div>
            <h3>风险溢价</h3>
            <p>HY OAS 通过 FRED 获取；若不可达，MWI 使用 4.0% 的假设风险溢价，并在接口中标记为假设值。</p>
          </div>
          <div>
            <h3>0AMV 活跃市值</h3>
            <p>
              来自指南针日 K 截图数字化，并由东财/腾讯全 A 每日同步追加；截至 2026-11-18 共 213 个交易日。
              历史 211 日为截图反推，新增日来源 eastmoney_sync 或 tencent_sync；2026-11-17 已用指南针实际快照校正。
              每日 16:00 后自动同步，也可手动触发。不是指南针官方接口，仅供研究参考。
            </p>
          </div>
          <div>
            <h3>0AMV 全 A 重建</h3>
            <p>
              用东财全 A 股日线与历史股本按活跃筹码池公式生成，覆盖 2010-01-04 ~ 2026-11-16；
              与截图 211 日对比中位比值 1.0086、缩放后 MAE 约 1%。因子拟合训练 R² 0.981 / 样本外 0.953，
              系数为重新拟合，不是图中原始系数。2010–2023 存在幸存者偏差。
            </p>
          </div>
        </div>
      </PanelCard>
    </template>
  </div>
</template>

<style scoped>
.sync-progress {
  margin-top: 12px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
  padding: 9px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: rgba(176, 226, 212, 0.04);
}
.sync-progress .mono {
  margin-left: auto;
  color: var(--teal);
}
.notes-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 26px;
}
.notes-grid h3 {
  font-size: 12px;
  color: var(--text);
  margin-bottom: 5px;
  font-weight: 600;
}
.notes-grid p {
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.7;
}
@media (max-width: 900px) {
  .notes-grid {
    grid-template-columns: 1fr;
  }
}
</style>
