<script setup>
import { computed, onMounted, ref } from 'vue'

import { api } from '../api/client'
import PanelCard from '../components/PanelCard.vue'
import { fmtSigned, toneClass } from '../utils/format'
import { useTabSlide } from '../composables/useTabSlide'
import { circleReveal, revealOrigin, setRevealOrigin } from '../directives/motion'
import SlideTransition from '../components/SlideTransition.vue'

const meta = ref(null)
const detail = ref(null)
const activeId = ref('')
const caseLoading = ref(false)
const loading = ref(true)
const errorText = ref('')
const lightbox = ref(null)

async function loadCase(caseId) {
  if (!caseId) return
  caseLoading.value = true
  try {
    detail.value = await api.get('/api/lessons/case', { id: caseId })
    activeId.value = caseId
  } catch (error) {
    errorText.value = error.message
  } finally {
    caseLoading.value = false
  }
}

onMounted(async () => {
  try {
    const payload = await api.get('/api/lessons')
    meta.value = payload
    await loadCase(payload?.cases?.[0]?.id)
  } catch (error) {
    errorText.value = error.message
  } finally {
    loading.value = false
  }
})

const cases = computed(() => meta.value?.cases || [])
const principles = computed(() => meta.value?.principles || [])
// 案例 Tab 切换时，案例内容按选项顺序左右平移
const caseIndex = computed(() => cases.value.findIndex((item) => item.id === activeId.value))
const caseTransition = useTabSlide(caseIndex)
const signals = computed(() => detail.value?.signals || [])
const conclusion = computed(() => detail.value?.conclusion || {})
const rules = computed(() => conclusion.value.rules || [])
const checklist = computed(() => conclusion.value.checklist || [])

const chartShots = computed(() => {
  const list = []
  signals.value.forEach((signal) => {
    ;(signal.charts || []).forEach((chart) => {
      list.push({ ...chart, signalTitle: signal.title, signalDate: signal.date })
    })
  })
  return list
})

const summaryShot = computed(() => detail.value?.summaryChart || null)

function money(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(2) : '—'
}

function outcomeTone(changePct) {
  if (typeof changePct !== 'number') return 'muted'
  return changePct >= 0 ? 'tk-up' : 'tk-down'
}

function openLightbox(shot, event) {
  if (!shot?.url) return
  if (event?.clientX != null) setRevealOrigin(event.clientX, event.clientY)
  lightbox.value = shot
}

// 放大图从点击位置以圆形揭示
function onLightboxEnter(el, done) {
  circleReveal(el, revealOrigin, { duration: 680 }).then(done)
}
</script>

<template>
  <div class="stack">
    <div v-if="errorText" class="error-banner">
      <strong>经验总结加载失败：</strong>{{ errorText }}
    </div>

    <!-- 页头 -->
    <section class="ls-hero panel">
      <div class="ls-hero-main">
        <div class="ls-hero-kicker">Trade Review · 盘前必读</div>
        <h1 class="ls-hero-title">{{ meta?.title || '交易前必看 · 经验总结' }}</h1>
        <p class="ls-hero-sub">{{ meta?.subtitle || '相同的买点原则，不同的后续走势' }}</p>
        <p v-if="meta?.intro" class="ls-hero-intro">{{ meta.intro }}</p>
      </div>
      <div class="ls-hero-meta">
        <span class="chip teal">已收录 {{ meta?.count ?? 0 }} 个案例</span>
        <span v-if="meta?.updatedAt" class="chip">更新 {{ meta.updatedAt }}</span>
        <span v-if="detail?.stock?.code" class="chip violet">
          {{ detail.stock.name }} {{ detail.stock.code }}
        </span>
      </div>
    </section>

    <div v-if="loading" class="panel">
      <div class="empty">正在载入经验总结…</div>
    </div>

    <template v-else-if="meta">
      <!-- 多案例时切换 -->
      <div v-if="cases.length > 1" class="ls-case-tabs">
        <button
          v-for="item in cases"
          :key="item.id"
          type="button"
          class="ls-case-tab"
          :class="{ active: item.id === activeId }"
          :disabled="caseLoading"
          @click="loadCase(item.id)"
        >
          <b>{{ item.stock?.name || item.title }}</b>
          <span>{{ item.stock?.code }} · {{ item.signalCount }} 个买点</span>
        </button>
      </div>

      <!-- 买点原则 -->
      <PanelCard
        v-for="principle in principles"
        :key="principle.id"
        :title="principle.name"
        :subtitle="`${principle.indicator} ${principle.params || ''}`"
      >
        <template #titleExtra>
          <span class="badge teal">长期跟踪</span>
        </template>

        <p class="ls-principle-desc">{{ principle.desc }}</p>

        <div class="ls-formula-grid">
          <code v-for="formula in principle.formulas || []" :key="formula" class="ls-formula">
            {{ formula }}
          </code>
        </div>

        <ul class="ls-notes">
          <li v-for="(note, index) in principle.notes || []" :key="index">{{ note }}</li>
        </ul>
      </PanelCard>

      <SlideTransition :name="caseTransition" mode="out-in">
      <div :key="activeId" class="stack">
      <!-- 案例 -->
      <PanelCard
        v-if="detail"
        :title="detail.title"
        :subtitle="detail.subtitle"
      >
        <template #titleExtra>
          <span class="badge teal">{{ detail.stock?.board }}</span>
          <span class="badge">{{ detail.stock?.code }}</span>
        </template>
        <template #actions>
          <span class="chip">{{ detail.signalCount }} 个买点信号</span>
        </template>

        <p class="ls-case-context">{{ detail.context }}</p>

        <!-- 两次信号对照 -->
        <div class="ls-divider">
          <span class="ls-divider-label">同一个买点原则 · 两种结果</span>
        </div>

        <div class="ls-compare">
          <article
            v-for="signal in signals"
            :key="signal.id"
            class="ls-signal"
            :class="['ls-signal-' + (signal.type || 'neutral'), 'tone-' + (signal.tone || 'neutral')]"
          >
            <header class="ls-signal-head">
              <div>
                <div class="ls-signal-title">{{ signal.title }}</div>
                <div class="ls-signal-date mono">{{ signal.date }}</div>
              </div>
              <span class="ls-tag" :class="signal.tone">{{ signal.typeLabel }}</span>
            </header>

            <div class="ls-signal-badge">
              <span class="chip" :class="signal.tone === 'danger' ? 'red' : 'green'">
                {{ signal.badge }}
              </span>
            </div>

            <dl class="ls-kv">
              <div class="ls-kv-row">
                <dt>{{ signal.priceLabel }}</dt>
                <dd class="num">{{ money(signal.price) }}</dd>
              </div>
              <div class="ls-kv-row">
                <dt>前低</dt>
                <dd class="num">
                  {{ money(signal.prevLow) }}
                  <small class="dim">{{ signal.prevLowLabel }}</small>
                </dd>
              </div>
            </dl>

            <div class="ls-indicators">
              <div class="ls-indicator">
                <span>短期底部</span>
                <b>{{ money(signal.indicator?.base) }}</b>
              </div>
              <div class="ls-indicator">
                <span>长期趋势</span>
                <b>{{ money(signal.indicator?.trend) }}</b>
              </div>
              <div class="ls-indicator">
                <span>BBI</span>
                <b>{{ money(signal.indicator?.bbi) }}</b>
              </div>
            </div>

            <p class="ls-keypoint">{{ signal.keyPoint }}</p>

            <div class="ls-outcome">
              <div class="ls-outcome-head">{{ signal.outcome?.headline }}</div>
              <p class="ls-outcome-text">{{ signal.outcome?.text }}</p>
              <div class="ls-outcome-path">
                <span class="num">{{ money(signal.outcome?.from) }}</span>
                <span class="ls-arrow" :class="outcomeTone(signal.outcome?.changePct)">
                  {{ signal.outcome?.changePct >= 0 ? '▲' : '▼' }}
                </span>
                <span class="num">{{ money(signal.outcome?.to) }}</span>
                <span class="ls-outcome-pct" :class="outcomeTone(signal.outcome?.changePct)">
                  {{ fmtSigned(signal.outcome?.changePct, 1, '%') }}
                </span>
                <span v-if="signal.outcome?.duration" class="dim tiny">{{ signal.outcome.duration }}</span>
              </div>
            </div>
          </article>
        </div>

        <!-- 截图 -->
        <div class="ls-divider">
          <span class="ls-divider-label">盘面截图</span>
        </div>

        <div class="ls-shots">
          <figure v-for="shot in chartShots" :key="shot.path" class="ls-shot">
            <button class="ls-shot-btn" type="button" @click="openLightbox(shot, $event)">
              <img :src="shot.url" :alt="shot.caption" loading="lazy" />
              <span class="ls-shot-zoom">点击放大</span>
            </button>
            <figcaption>
              <b>{{ shot.caption }}</b>
              <span>{{ shot.note }}</span>
            </figcaption>
          </figure>

          <figure v-if="summaryShot" class="ls-shot ls-shot-wide">
            <button class="ls-shot-btn" type="button" @click="openLightbox(summaryShot, $event)">
              <img :src="summaryShot.url" :alt="summaryShot.caption" loading="lazy" />
              <span class="ls-shot-zoom">点击放大</span>
            </button>
            <figcaption>
              <b>{{ summaryShot.caption }}</b>
              <span>{{ summaryShot.note }}</span>
            </figcaption>
          </figure>
        </div>
      </PanelCard>

      <!-- 经验结论 -->
      <PanelCard v-if="detail" :title="conclusion.title || '经验结论'" :subtitle="conclusion.headline">
        <p class="ls-conclusion-text">{{ conclusion.text }}</p>

        <div class="ls-rules">
          <div
            v-for="(rule, index) in rules"
            :key="index"
            class="ls-rule"
            :class="toneClass(rule.tone)"
          >
            <div class="ls-rule-title">{{ rule.title }}</div>
            <p class="ls-rule-text">{{ rule.text }}</p>
          </div>
        </div>

        <div class="ls-checklist">
          <div class="ls-checklist-title">盘前检查清单</div>
          <ul class="ls-checklist-list">
            <li v-for="(item, index) in checklist" :key="index">
              <span class="ls-check-dot"></span>
              <span>{{ item }}</span>
            </li>
          </ul>
        </div>
      </PanelCard>

      <p v-if="detail?.boundary" class="ls-boundary">{{ detail.boundary }}</p>
      </div>
      </SlideTransition>
    </template>

    <!-- 图片放大：从点击位置以圆形揭示 -->
    <Transition appear :css="false" @enter="onLightboxEnter">
    <div v-if="lightbox" class="ls-lightbox" @click="lightbox = null">
      <button class="ls-lightbox-close" type="button" @click="lightbox = null">✕</button>
      <figure class="ls-lightbox-figure" @click.stop>
        <img :src="lightbox.url" :alt="lightbox.caption" />
        <figcaption>
          <b>{{ lightbox.caption }}</b>
          <span>{{ lightbox.note }}</span>
        </figcaption>
      </figure>
    </div>
    </Transition>
  </div>
</template>
