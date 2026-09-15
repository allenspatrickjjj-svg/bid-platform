/**
 * Phase 14.2 Browser E2E Foundation — Playwright 配置
 *
 * 生命周期：globalSetup 为每 worker 启动独立 uvicorn（独立端口 + 独立临时 SQLite），
 * 后端单端口托管 API + 预构建 frontend/dist SPA（与 prod 同形态）。
 *
 * 纪律：真实登录 / 真实 Identity·Tenant·RBAC·HumanConfirmation，不绕过安全机制；
 * AI 不设密钥走业务内置 simulated 降级。失败保留 trace/screenshot/video 证据。
 */
import { defineConfig, devices } from '@playwright/test'

const BASE_URL = process.env.E2E_BASE_URL || `http://127.0.0.1:${process.env.E2E_PORT || 18180}`

export default defineConfig({
  testDir: './tests-e2e',
  // P0 串行：最小 foundation 阶段规避共享状态/端口竞争，先求稳定证据。
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI
    ? [['github'], ['html', { open: 'never' }]]
    : [['list'], ['html', { open: 'never' }]],
  globalSetup: './tests-e2e/global-setup.ts',
  timeout: 60000,
  expect: { timeout: 10000 },
  use: {
    baseURL: BASE_URL,
    // 失败证据：trace 全量保留，screenshot/video 仅失败保留
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    actionTimeout: 15000,
    navigationTimeout: 30000,
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
  outputDir: './test-results',
})
