import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles/tokens.css'
import './styles/app.css'
import './styles/components.css'
import './styles/views.css'
import './styles/motion.css'
import { installMotion } from './directives/motion'
import { initTheme } from './composables/useTheme'

initTheme()

createApp(App).use(router).mount('#app')

// Material 交互动效：涟漪 + 分段 / Tab 滑移指示
installMotion()
