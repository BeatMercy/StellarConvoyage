import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles/tokens.css'
import './styles/app.css'
import './styles/motion.css'
import { installMotion } from './directives/motion'

createApp(App).use(router).mount('#app')

// Material 交互动效：涟漪（圆形遮罩）+ 指针圆形聚光
installMotion()
