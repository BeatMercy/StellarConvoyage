// Flux Prism：先注册 <flux-motion> 自定义元素并引入 skill 样式，再叠加项目覆盖
import './vendor/flux-motion'
import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles/tokens.css'
import './styles/app.css'
import './styles/components.css'
import './styles/views.css'
import './styles/motion.css'
import './styles/flux.css'
import { installMotion } from './directives/motion'
import { initTheme } from './composables/useTheme'

initTheme()

createApp(App).use(router).mount('#app')

// Material 交互动效：涟漪 + 分段 / Tab 滑移指示
installMotion()
