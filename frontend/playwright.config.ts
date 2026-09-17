/**
 * Phase 14.4 E2E Isolation Hardening — Playwright 配置
 *
 * 隔离模型（关键变更）：
 *   - 后端不再由 globalSetup 统一启动。每个 spec 文件通过 isolated.ts 的 baseURL
 *     fixture 获得**独享**的 uvicorn 子进程：独立端口（OS 分配）、独立临时 SQLite
 *     （真实 Alembic 建表 + dev 种子用户）、独立工作目录。
 *   - 因此跨 spec 零共享可变状态，与文件名、字母序、执行顺序、serial 均无关。
 *   - `fullyParallel: false` 使「spec 文件之间并行、文件内用例顺序执行」，
 *     既拿到并行收益，又天然满足文件内业务流的先后依赖（无需 serial 兜底）。
 *
 * 纪律：真实登录 / 真实 Identity·Tenant·RBAC·HumanConfirmation，不绕过安全机制；
 * AI 不设密钥走业务内置 simulated 降级。失败保留 trace/screenshot/video 证据。
 */
import { defineConfig, devices } from '@playwright/test'

/**
 * Windows 本地已知环境问题（与本项目代码无关，已在 P0/P1 阶段就存在）：
 * 只要浏览器发生了真实 HTTP 交互，Playwright worker 收尾后就不再自行退出，
 * Playwright 会等满 PWTEST_CHILD_PROCESS_TIMEOUT（默认 300s）后强杀并报
 * "worker process did not exit within 300000ms after stop"，用例全绿也仍然 exit 1。
 * 对照实验（原生 @playwright/test 亦复现）：about:blank ✅ / 真实访问 backend ❌。
 * Linux CI 不存在该现象（browser-e2e job 约 2 分钟正常结束）。
 *
 * 处置：仅 Windows 且非 CI 时缩短该等待，避免本地每次空等 5 分钟；
 * CI 保持默认 300s，不掩盖任何真实问题。
 */
if (process.platform === 'win32' && !process.env.CI && !process.env.PWTEST_CHILD_PROCESS_TIMEOUT) {
  process.env.PWTEST_CHILD_PROCESS_TIMEOUT = '15000'
}

// workers 可用 E2E_WORKERS 覆盖（验证 workers=2 时用）。默认 2：
// Phase 14.4 之后各 spec 完全隔离，可安全并行。
const WORKERS = Number(process.env.E2E_WORKERS || 2)

// retries 默认 0：隔离硬化后不允许用重试掩盖 flake（flake 必须真实暴露并修根因）。
const RETRIES = Number(process.env.E2E_RETRIES || 0)

/**
 * Windows 本地 trace EPERM（已知环境问题，与代码无关）：
 * 并发写 trace 时偶发 `browserContext.close: EPERM: operation not permitted, open
 * ...\.playwright-artifacts-N\traces\*-recordingN.trace`，**用例断言其实已通过**，
 * 却在收尾阶段被判失败（实测全量 workers=2 每次随机 2 例）。
 * 处置：Windows 非 CI 默认关闭 trace；需要排障时 E2E_TRACE=on 打开。
 * CI（Linux）不受影响，始终保持 retain-on-failure 以保留证据。
 */
const IS_WIN_LOCAL = process.platform === 'win32' && !process.env.CI
const TRACE = process.env.E2E_TRACE === 'on'
  ? 'retain-on-failure'
  : (IS_WIN_LOCAL ? 'off' : 'retain-on-failure')

/**
 * Windows 本地 video 写盘被本机安全软件/沙箱 EPERM 拦截（已知环境问题，与代码无关）：
 * `EPERM: operation not permitted, mkdir ...\test-results\<用例>`，且 video 缓冲加大
 * Chromium 内存占用、workers=2 全量时叠加诱发 `Target crashed`（浏览器崩溃），把已
 * 通过用例在收尾/取页阶段误判失败。处置同 trace：Windows 非 CI 默认关 video；
 * 需要排障时 E2E_VIDEO=on 打开。CI（Linux）保持 retain-on-failure 保留证据。
 */
const VIDEO = process.env.E2E_VIDEO === 'on'
  ? 'retain-on-failure'
  : (IS_WIN_LOCAL ? 'off' : 'retain-on-failure')

export default defineConfig({
  testDir: './tests-e2e',
  // 文件之间并行、文件内串行。spec 级资源隔离已由 isolated.ts 保证，
  // 故文件是否并行、以何顺序并行都不影响结果。
  fullyParallel: false,
  workers: WORKERS,
  forbidOnly: !!process.env.CI,
  retries: RETRIES,
  reporter: process.env.CI
    ? [['github'], ['html', { open: 'never' }]]
    : [['list'], ['html', { open: 'never' }]],
  globalSetup: './tests-e2e/global-setup.ts',
  // 单用例超时含 per-spec backend 首次启动（uvicorn + Alembic 建表），留足余量。
  timeout: 120000,
  expect: { timeout: 10000 },
  use: {
    // 真实 baseURL 由 isolated.ts 的 baseURL fixture 按 spec 覆盖；此处仅为缺省占位。
    baseURL: 'http://127.0.0.1:0',
    // 失败证据：trace/video 保留（Windows 本地默认关闭，见上方 EPERM/资源说明）、
    // screenshot 仅失败保留
    trace: TRACE as 'off' | 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: VIDEO as 'off' | 'retain-on-failure',
    actionTimeout: 15000,
    navigationTimeout: 30000,
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
  outputDir: './test-results',
})
