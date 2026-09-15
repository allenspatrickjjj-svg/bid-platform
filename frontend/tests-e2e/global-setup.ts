/**
 * Phase 14.2 Browser E2E Foundation — globalSetup
 *
 * 职责（每 worker 独立环境）：
 *  - 为当前 worker 分配独立端口（18180 + workerIndex）与独立临时 SQLite 文件；
 *  - 以子进程启动后端 uvicorn（单端口托管 API + 预构建 frontend/dist SPA）；
 *  - 通过 env 注入 DATABASE_URL（临时 SQLite）/ BID_SKIP_DEMO=1 / PORT；
 *  - 轮询 /api/health 直到就绪，再交由测试执行。
 *
 * 真实纪律：
 *  - 使用真实 Alembic 建表 + ensure_default_users（admin/manager/member，dev 密码 123456）；
 *  - 不 monkeypatch 业务逻辑，不绕过 Identity/Tenant/RBAC；
 *  - AI 不设密钥 → 走业务内置 simulated 降级路径（非 mock）。
 */
import { spawn, type ChildProcess } from 'node:child_process'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'

// ESM（package.json type:module）下无 __dirname，用 import.meta.url 推导
const __dirname = path.dirname(fileURLToPath(import.meta.url))

// 后端权威 venv 解释器（含 fastapi/uvicorn/sqlalchemy/alembic，CI 用 python3 回退）
const MANAGED_PY =
  'C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe'

function resolvePython(): string {
  if (process.env.E2E_PYTHON && fs.existsSync(process.env.E2E_PYTHON)) {
    return process.env.E2E_PYTHON
  }
  if (fs.existsSync(MANAGED_PY)) return MANAGED_PY
  return 'python3' // CI (ubuntu) 回退：setup-python 已将依赖装入 PATH
}

// frontend/ -> repoRoot
const FRONTEND_DIR = path.resolve(__dirname, '..')
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..')
const BACKEND_DIR = path.join(REPO_ROOT, 'backend')

const BASE_PORT = Number(process.env.E2E_PORT || 18180)

async function waitForHealth(port: number, proc: ChildProcess, timeoutMs = 120000): Promise<void> {
  const started = Date.now()
  let lastErr = ''
  while (Date.now() - started < timeoutMs) {
    if (proc.exitCode !== null) {
      throw new Error(`backend exited early (code=${proc.exitCode}). last output:\n${lastErr}`)
    }
    try {
      const res = await fetch(`http://127.0.0.1:${port}/api/health`)
      if (res.ok) return
    } catch (e) {
      lastErr = String(e)
    }
    await new Promise((r) => setTimeout(r, 500))
  }
  throw new Error(`backend health check timeout after ${timeoutMs}ms. lastErr=${lastErr}`)
}

export default async function globalSetup(): Promise<() => Promise<void>> {
  const workerIndex = Number(process.env.TEST_WORKER_INDEX || 0)
  const port = BASE_PORT + workerIndex

  // 每 worker 独立临时 SQLite（先删后建，保证干净库）
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), `bid-e2e-w${workerIndex}-`))
  const dbPath = path.join(tmpDir, 'e2e.db')
  if (fs.existsSync(dbPath)) fs.unlinkSync(dbPath)
  const dbUrl = 'sqlite:///' + dbPath.replace(/\\/g, '/')

  const py = resolvePython()
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    DATABASE_URL: dbUrl,
    PORT: String(port),
    HOST: '127.0.0.1',
    APP_ENV: 'dev', // dev：种子 admin/manager/member（密码 123456）
    BID_SKIP_DEMO: '1', // 跳过 flywheel demo 数据污染
    BID_AUTO_MIGRATE: '1', // 真实 Alembic 建表
  }

  // 后端日志写入临时文件（而非 pipe）。pipe 有两个稳定性隐患：
  //  ① backend 大量输出写满 OS pipe buffer，uvicorn block 在 write() 上无法响应 kill；
  //  ② pipe listener 持有 Node 事件循环句柄，worker 进程 teardown 后无法退出
  //     （Playwright 报 "worker process did not exit" 并强杀）。
  const backendLogPath = path.join(tmpDir, 'backend.log')
  const backendLogFd = fs.openSync(backendLogPath, 'w')
  const proc = spawn(py, ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(port)], {
    cwd: BACKEND_DIR,
    env,
    stdio: ['ignore', backendLogFd, backendLogFd],
  })
  // 不因子进程句柄阻止 Node 退出（子进程仍由 teardown 显式 kill）
  proc.unref()

  const readBackendLog = (): string => {
    try { return fs.readFileSync(backendLogPath, 'utf8') } catch { return '' }
  }

  // 供测试断言 baseURL
  process.env.E2E_BASE_URL = `http://127.0.0.1:${port}`

  await waitForHealth(port, proc).catch((err) => {
    try { proc.kill('SIGTERM') } catch { /* ignore */ }
    throw new Error(`${err.message}\n--- backend log ---\n${readBackendLog().slice(-3000)}`)
  })

  // teardown：kill 后端子进程，清理临时目录。
  return async () => {
    // Windows：proc.kill 只终止父 python 句柄，uvicorn（含 fork/reload 子进程）常不响应
    // SIGTERM；且 proc.unref() 后 exit 事件不可靠，等 exitCode 会挂住 worker。
    // 用 taskkill /T /F 杀整棵进程树，不依赖 exit 事件；非 Windows 走 SIGTERM→SIGKILL。
    if (process.platform === 'win32' && proc.pid != null) {
      try {
        const { execSync } = await import('node:child_process')
        execSync(`taskkill /PID ${proc.pid} /T /F`, { stdio: 'ignore' })
      } catch { /* 进程可能已退出 */ }
    } else {
      try { proc.kill('SIGTERM') } catch { /* ignore */ }
      try { proc.kill('SIGKILL') } catch { /* ignore */ }
    }
    // 给 OS 一点时间回收进程，再关日志 fd 与临时目录（不等 exitCode，避免挂住）。
    await new Promise((r) => setTimeout(r, 500))
    try { fs.closeSync(backendLogFd) } catch { /* ignore */ }
    try { fs.rmSync(tmpDir, { recursive: true, force: true }) } catch { /* ignore */ }
  }
}
