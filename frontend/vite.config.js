import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  // V1.0-36：base 必须是绝对路径。相对 base（./）在子路径加载时会把
  // assets/index-*.js 解析成 /project/assets/... ，被后端 SPA 回退成 HTML，
  // 触发严格 MIME 检查 → 白屏（深链接 / 子路径刷新 / 过期回登录均会命中）。
  base: '/',
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:18080',
    },
  },
})
