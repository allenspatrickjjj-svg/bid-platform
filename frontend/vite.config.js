/// <reference types="vitest/config" />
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
      // 允许联调时指向本地源码后端（默认仍为 18080，不改变既有行为）
      '/api': process.env.VITE_API_TARGET || 'http://127.0.0.1:18080',
    },
  },
  // 006D-R §25/§27：前端定向测试（node 环境，无需 jsdom）。
  // 渲染用 react-dom/server 的 renderToStaticMarkup（effect 不触发，聚焦 loading/section 结构）。
  test: {
    environment: 'node',
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
