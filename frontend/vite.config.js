import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [
    vue({
      template: {
        compilerOptions: {
          // <flux-motion> 是 Web Component，按原生元素编译，事件走 addEventListener
          isCustomElement: (tag) => tag === 'flux-motion',
        },
      },
    }),
  ],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:6880',
        changeOrigin: false,
      },
      '/docs': {
        target: 'http://127.0.0.1:6880',
        changeOrigin: false,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 1600,
    rollupOptions: {
      output: {
        manualChunks: {
          echarts: ['echarts'],
          vendor: ['vue', 'vue-router'],
        },
      },
    },
  },
})
