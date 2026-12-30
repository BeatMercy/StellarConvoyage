<script setup>
import { computed, onMounted, ref } from 'vue'

import { api } from '../api/client'
import { useToast } from '../composables/useToast'
import { fmtNumber, fmtSigned } from '../utils/format'

import KpiCard from '../components/KpiCard.vue'
import PanelCard from '../components/PanelCard.vue'

const { push } = useToast()

const status = ref(null)
const series = ref([])
const selected = ref('')
const stats = ref(null)
const bars = ref([])
const loading = ref(true)
const detailLoading = ref(false)
const keyword = ref('')

const filtered = computed(() => {
  const text = keyword.value.trim().toUpperCase()
  if (!text) return series.value
  return series.value.filter(
    (item) => item.seriesId.toUpperCase().includes(text) || item.code.toUpperCase().includes(text),
  )
})

const overall = computed(() => stats.value?.overall || null)

function megabytes(bytes) {
  if (!bytes) return '—'
  return (bytes / 1024 / 1024).toFixed(2) + ' MB'
}

function kindLabel(kind) {
  return { stock: '个股', series: '序列', perp: '永续', index: '指数' }[kind] || kind
}

async function load() {
  loading.value = true
  try {
    const [statusResult, seriesResult] = await Promise.all([
      api.get('/api/archive/status'),
      api.get('/api/archive/series'),
    ])
    status.value = statusResult
    series.value = seriesResult.series || []
    if (!selected.value && series.value.length) {
      await select(series.value[0].seriesId)
    }
  } catch (error) {
    push(error.message, 'error')
  } finally {
    loading.value = false
  }
}

async function select(seriesId) {
  selected.value = seriesId
  detailLoading.value = true
  try {
    const [statsResult, barsResult] = await Promise.all([
      api.get('/api/archive/stats', { series: seriesId }),
      api.get('/api/archive/bars', { series: seriesId, limit: 30 }),
    ])
    stats.value = statsResult
    bars.value = (barsResult.rows || []).slice().reverse()
  } catch (error) {
    push(error.message, 'error')
    stats.value = null
    bars.value = []
  } finally {
    detailLoading.value = false
  }
}

async function backfill() {
  try {
    const result = await api.post('/api/archive/backfill', {}, null, 120000)
    push('已补齐归档：' + result.series + ' 个序列 / ' + result.rows + ' 根', 'success')
    await load()
  } catch (error) {
    push(error.message, 'error')
  }
}

onMounted(load)
</script>

<template>
  <div v-if="loading && !series.length" class="stack">
    <div class="kpi-grid stagger-mask">
      <div v-for="n in 4" :key="n" class="skeleton skeleton-kpi"></div>
    </div>
    <div class="skeleton skeleton-block" style="height: 26rem"></div>
  </div>

  <div v-else class="stack fade-in">
    <div class="kpi-grid">
      <KpiCard
        label="归档序列"
        :value="fmtNumber(status?.seriesCount || 0, 0)"
        unit="条"
        :delta-text="(status?.fileCount || 0) + ' 个年份文件'"
        hint="按标的 + 年份落盘"
        accent="series-2"
      />
      <KpiCard
        label="归档 K 线"
        :value="fmtNumber(status?.rows || 0, 0)"
        unit="根"
        :delta-text="status?.root || ''"
        hint="只追加，不截断"
        accent="series-4"
      />
      <KpiCard
        label="覆盖区间"
        :value="status?.firstDate || '—'"
        :delta-text="status?.lastDate ? '至 ' + status.lastDate : ''"
        hint="最早 / 最新交易日"
        accent="series-6"
      />
      <KpiCard
        label="占用空间"
        :value="megabytes(status?.bytes)"
        :delta-text="'改写窗口 ' + (status?.revisionWindow ?? 0) + ' 根'"
        hint="CSV 纯文本"
        accent="series-5"
      />
    </div>

    <PanelCard title="归档序列" subtitle="SQLite 之外独立管理的 K 线档案，按年份分文件">
      <template #actions>
        <input
          v-model="keyword"
          class="tk-input tk-input-sm"
          type="search"
          placeholder="过滤：600519 / STK / AMV"
        />
        <button class="btn btn-sm" @click="backfill">从库中补齐</button>
      </template>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>序列</th>
              <th>类型</th>
              <th>覆盖区间</th>
              <th class="num">根数</th>
              <th class="num">年份</th>
              <th class="num">体积</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in filtered"
              :key="item.seriesId"
              :class="{ 'is-active': selected === item.seriesId }"
              @click="select(item.seriesId)"
            >
              <td>
                <div class="mono">{{ item.seriesId }}</div>
                <div class="cell-sub">{{ item.code }}</div>
              </td>
              <td>{{ kindLabel(item.kind) }}</td>
              <td class="mono">{{ item.firstDate }} ~ {{ item.lastDate }}</td>
              <td class="num">{{ fmtNumber(item.rows, 0) }}</td>
              <td class="num">{{ item.yearCount }}</td>
              <td class="num">{{ (item.bytes / 1024).toFixed(1) }} KB</td>
              <td>
                <button class="btn btn-xs" @click.stop="select(item.seriesId)">查看统计</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <template #footer>
        <span>{{ filtered.length }} / {{ series.length }} 个序列</span>
        <span>目录：{{ status?.directory || status?.root || '—' }}</span>
      </template>
    </PanelCard>

    <div class="grid-12">
      <div class="col-7">
        <PanelCard
          :title="selected ? selected + ' · 年度统计' : '年度统计'"
          subtitle="区间涨跌 / 上涨占比 / 平均振幅 / 最大回撤 / 年化波动"
        >
          <template #actions>
            <a
              v-if="selected"
              class="btn btn-ghost btn-sm"
              :href="'/api/archive/export.csv?series=' + selected"
            >导出 CSV</a>
          </template>

          <div v-if="detailLoading" class="skeleton skeleton-block" style="height: 16rem"></div>

          <template v-else-if="overall">
            <div class="api-meta">
              <span>交易日</span><b>{{ overall.rows }}</b>
              <span>区间涨跌</span><b>{{ fmtSigned(overall.changePct, 2, '%') }}</b>
              <span>上涨占比</span><b>{{ overall.upRatio == null ? '—' : overall.upRatio + '%' }}</b>
              <span>平均振幅</span><b>{{ overall.avgAmplitudePct == null ? '—' : overall.avgAmplitudePct + '%' }}</b>
              <span>最大回撤</span><b>{{ fmtSigned(overall.maxDrawdownPct, 2, '%') }}</b>
              <span>年化波动</span><b>{{ overall.annualVolatilityPct == null ? '—' : overall.annualVolatilityPct + '%' }}</b>
            </div>
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>年度</th>
                    <th class="num">交易日</th>
                    <th class="num">区间</th>
                    <th class="num">涨跌</th>
                    <th class="num">上涨占比</th>
                    <th class="num">平均振幅</th>
                    <th class="num">最大回撤</th>
                    <th class="num">年化波动</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in stats.years" :key="row.year">
                    <td class="mono">{{ row.year }}</td>
                    <td class="num">{{ row.rows }}</td>
                    <td class="mono">{{ row.firstDate }} ~ {{ row.lastDate }}</td>
                    <td class="num" :class="row.changePct >= 0 ? 'tk-up' : 'tk-down'">
                      {{ fmtSigned(row.changePct, 2, '%') }}
                    </td>
                    <td class="num">{{ row.upRatio == null ? '—' : row.upRatio + '%' }}</td>
                    <td class="num">{{ row.avgAmplitudePct == null ? '—' : row.avgAmplitudePct + '%' }}</td>
                    <td class="num tk-down">{{ fmtSigned(row.maxDrawdownPct, 2, '%') }}</td>
                    <td class="num">{{ row.annualVolatilityPct == null ? '—' : row.annualVolatilityPct + '%' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>

          <div v-else class="empty">
            <p>选择左侧任意序列查看年度统计。</p>
          </div>
        </PanelCard>
      </div>

      <div class="col-5">
        <PanelCard title="最近 30 根归档 K 线" subtitle="与 SQLite 热数据同源，归档为长期版本">
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>日期</th>
                  <th class="num">收盘</th>
                  <th class="num">最高</th>
                  <th class="num">最低</th>
                  <th class="num">成交量</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in bars" :key="row.date">
                  <td class="mono">{{ row.date }}</td>
                  <td class="num">{{ fmtNumber(row.close, 2) }}</td>
                  <td class="num">{{ fmtNumber(row.high, 2) }}</td>
                  <td class="num">{{ fmtNumber(row.low, 2) }}</td>
                  <td class="num">{{ fmtNumber(row.volume, 0) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <template #footer>
            <span>{{ bars.length }} 根</span>
            <span>文件按年份分片，永久保留</span>
          </template>
        </PanelCard>
      </div>
    </div>
  </div>
</template>
