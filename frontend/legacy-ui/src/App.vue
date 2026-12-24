<script setup>
import { ref } from 'vue'
import { useRoute } from 'vue-router'
import AppSidebar from './components/AppSidebar.vue'
import AppTopbar from './components/AppTopbar.vue'
import ToastHost from './components/ToastHost.vue'
import { revealOrigin } from './directives/motion'

const route = useRoute()
const stageRef = ref(null)

// 圆形遮罩揭示的起点（取自最近一次导航点击，换算为舞台内百分比）
// 页面级切换已改用 fade through；该原点供 KPI 网格、面板标题条的圆形遮罩使用。
const pageStyle = () => {
  let x = 50
  let y = 50
  const stage = stageRef.value
  if (stage && revealOrigin.clientX != null) {
    const rect = stage.getBoundingClientRect()
    if (rect.width && rect.height) {
      x = ((revealOrigin.clientX - rect.left) / rect.width) * 100
      y = ((revealOrigin.clientY - rect.top) / rect.height) * 100
    }
  }
  return {
    '--rx': `${x}%`,
    '--ry': `${y}%`,
  }
}
</script>

<template>
  <div class="app-shell">
    <AppSidebar />
    <div class="app-main">
      <AppTopbar />
      <main class="app-content">
        <div ref="stageRef" class="page-stage" :style="pageStyle()">
          <RouterView v-slot="{ Component }">
            <Transition name="page">
              <component :is="Component" :key="route.path" />
            </Transition>
          </RouterView>
        </div>
      </main>
      <footer class="app-footer">
        <span>StellarConvoyage v1.0 · 利率预期 × 估值水位映射跟踪系统</span>
        <span>数据：FRED / 美国财政部 / 纽约联储 ｜ 模型：DCF · 戈登增长 ｜ 仅供研究，不构成投资建议</span>
      </footer>
    </div>
    <ToastHost />
  </div>
</template>
