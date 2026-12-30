<script setup>
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useSnapshot } from '../composables/useSnapshot'
import { useLessonsTips } from '../composables/useLessonsTips'
import LessonsTipsCarousel from './LessonsTipsCarousel.vue'
import { NAV_ITEMS } from '../constants/nav'

defineProps({
  /** 窄屏抽屉是否打开 */
  open: { type: Boolean, default: false },
})

const emit = defineEmits(['navigate'])

const route = useRoute()
const { state } = useSnapshot()
const { tips, ensureTips } = useLessonsTips()

// 提前取好盘前经验短句，悬浮时即时出现
onMounted(ensureTips)

const activeKey = computed(() => route.meta.nav || 'dashboard')
const mode = computed(() => state.data?.dataMode || 'demo')
const modeLabel = computed(() => state.data?.dataModeLabel || '连接中')
</script>

<template>
  <aside class="sidebar" :class="{ 'is-open': open }">
    <div class="sidebar-brand">
      <div class="brand-mark" aria-hidden="true">
        <img src="/logo-mark.webp" alt="" width="48" height="48" />
      </div>
      <div class="brand-text">
        <span class="brand-name">星融通</span>
        <span class="brand-sub">利率 × 估值水位</span>
      </div>
    </div>

    <nav class="nav-group" aria-label="主导航">
      <span class="nav-label">导航</span>
      <LessonsTipsCarousel
        v-for="item in NAV_ITEMS"
        :key="item.key"
        :tips="item.key === 'lessons' ? tips : []"
        placement="right"
        label="盘前经验"
        hint="点击进入案例详情"
      >
        <RouterLink
          :to="item.to"
          class="nav-item"
          :class="{ active: activeKey === item.key }"
          @click="emit('navigate')"
        >
          <span class="nav-pill">
            <svg v-if="item.key === 'dashboard'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">
              <rect x="3" y="3" width="7" height="7" rx="1.6" />
              <rect x="14" y="3" width="7" height="7" rx="1.6" />
              <rect x="3" y="14" width="7" height="7" rx="1.6" />
              <rect x="14" y="14" width="7" height="7" rx="1.6" />
            </svg>
            <svg v-else-if="item.key === 'playground'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
              <path d="M4 6h9M17 6h3M4 12h4M12 12h8M4 18h9M17 18h3" />
              <circle cx="15" cy="6" r="2" />
              <circle cx="10" cy="12" r="2" />
              <circle cx="15" cy="18" r="2" />
            </svg>
            <svg v-else-if="item.key === 'amv'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
              <path d="M7 3v3M7 18v3M17 3v3M17 18v3" />
              <rect x="4.5" y="6" width="5" height="7" rx="1" />
              <rect x="14.5" y="10" width="5" height="7" rx="1" />
              <path d="M4 20h16" opacity="0.5" />
            </svg>
            <svg v-else-if="item.key === 'track'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
              <circle cx="12" cy="12" r="7.5" />
              <circle cx="12" cy="12" r="2.6" />
              <path d="M12 2.2v3.1M12 18.7v3.1M2.2 12h3.1M18.7 12h3.1" />
            </svg>
            <svg v-else-if="item.key === 'tasks'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="12" cy="12" r="8" />
              <path d="M12 7.6v4.7l3.2 1.9" />
            </svg>
            <svg v-else-if="item.key === 'lessons'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 3.2 4.6 6v5.4c0 4.3 3 8.1 7.4 9.4 4.4-1.3 7.4-5.1 7.4-9.4V6L12 3.2Z" />
              <path d="M9 12.2l2.1 2.1L15.2 10" />
            </svg>
            <svg v-else-if="item.key === 'data'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">
              <ellipse cx="12" cy="5" rx="7.5" ry="2.8" />
              <path d="M4.5 5v14c0 1.55 3.36 2.8 7.5 2.8s7.5-1.25 7.5-2.8V5" />
              <path d="M4.5 12c0 1.55 3.36 2.8 7.5 2.8s7.5-1.25 7.5-2.8" />
            </svg>
            <svg v-else class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round">
              <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15.5H6.5A2.5 2.5 0 0 0 4 21V5.5Z" />
              <path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20" />
            </svg>
          </span>
          <span class="nav-text">{{ item.label }}</span>
          <span class="nav-badge">{{ item.hint }}</span>
        </RouterLink>
      </LessonsTipsCarousel>
    </nav>

    <div class="sidebar-foot">
      <div class="sidebar-status">
        <span class="badge" :class="mode">
          <i class="badge-dot"></i>
          {{ modeLabel }}
        </span>
        <span class="mono">v1.0</span>
      </div>
      <p class="sidebar-note">利率 25bp 冲击 · 四大水位象限<br />MWI 综合水位 · 戴维斯联动</p>
      <p class="sidebar-note">本地运行 · 不构成投资建议</p>
    </div>
  </aside>
</template>
