<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppSidebar from './components/AppSidebar.vue'
import AppTopbar from './components/AppTopbar.vue'
import FocusBreathBar from './components/FocusBreathBar.vue'
import SlideTransition from './components/SlideTransition.vue'
import ToastHost from './components/ToastHost.vue'
import { NAV_ORDER } from './constants/nav'
import { useTheme } from './composables/useTheme'

const route = useRoute()
const router = useRouter()
const drawerOpen = ref(false)
const transitionName = ref('page-fade')
const { toggle } = useTheme()

// 路由切换方向：按导航顺序向右 / 向左平移；非导航跳转用淡入
router.afterEach((to, from) => {
  const next = NAV_ORDER.indexOf(to.meta.nav)
  const previous = NAV_ORDER.indexOf(from.meta.nav)
  if (next >= 0 && previous >= 0 && next !== previous) {
    transitionName.value = next > previous ? 'page-slide-next' : 'page-slide-prev'
  } else {
    transitionName.value = 'page-fade'
  }
})

const legacyHref = computed(() =>
  router.resolve({ path: route.path, query: { ...route.query, ui: 'v1' } }).href,
)
</script>

<template>
  <!-- 呼吸聚焦光场放在最前面：同一层叠上下文里按文档顺序绘制，
       它先落笔，后面的页面内容再盖上去，于是光场始终待在背景层 -->
  <FocusBreathBar />

  <div class="app-shell">
    <AppSidebar :open="drawerOpen" @navigate="drawerOpen = false" />
    <div v-if="drawerOpen" class="drawer-scrim" @click="drawerOpen = false"></div>

    <div class="app-main">
      <AppTopbar @menu="drawerOpen = !drawerOpen" @theme="toggle" />

      <main class="app-content">
        <div class="page-stage">
          <RouterView v-slot="{ Component }">
            <SlideTransition :name="transitionName">
              <component :is="Component" :key="route.path" />
            </SlideTransition>
          </RouterView>
        </div>
      </main>

      <footer class="app-footer">
        <div class="footer-brand">
          <b>星融通</b>
          <span>利率预期 × 估值水位映射跟踪系统</span>
          <span aria-hidden="true">·</span>
          <span>作者 <span class="author">Mercy</span></span>
        </div>
        <div class="footer-meta">
          <span>数据：FRED / 美国财政部 / 纽约联储</span>
          <span>仅供研究，不构成投资建议</span>
          <a :href="legacyHref" title="查看改动前的界面">旧版界面</a>
        </div>
      </footer>
    </div>

    <ToastHost />
  </div>
</template>
