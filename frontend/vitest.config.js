import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// Phase 13.5 — 前端单测（vitest）。
// environment: node + 最小 DOM 桩（tests/setup.js），无需 jsdom；
// 组件测试用 react-dom/server 渲染真实组件，不引入额外依赖。
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'node',
    include: ['tests/**/*.test.{js,jsx,ts,tsx}', 'src/**/*.test.{ts,tsx}'],
    setupFiles: ['./tests/setup.js'],
    globals: false,
    reporters: 'default',
  },
})
