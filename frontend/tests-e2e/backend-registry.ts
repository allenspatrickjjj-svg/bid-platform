/**
 * Phase 14.4 E2E Isolation Hardening — per-spec backend 生命周期
 *
 * 每个 spec 文件独享：
 *   - 一个由 OS 分配的空闲端口（跨 worker 不可能撞端口）
 *   - 一个独立的临时 SQLite（真实 Alembic 建表 + dev 种子用户）
 *   - 一个独立的 uvicorn 子进程（托管 API + 预构建 frontend/dist SPA）
 *
 * 【必须跑在 globalSetup（runner 进程），绝不能在 worker 里 spawn】
 * Windows 实测：Playwright worker 进程只要 spawn 过子进程、或用过 Node 的 http 客户端，
 * 收尾后就再也无法退出，Playwright 会等满 PWTEST_CHILD_PROCESS_TIMEOUT（默认 300s）
 * 后强杀并报 "worker process did not exit within 300000ms after stop"，
 * 即使全部用例通过，整轮 run 仍以 exit 1 结束。
 * 对照实验（_probe1~6）：
 *   noop ✅ / browser ✅ / net server listen-close ✅ / http.get ❌ / spawn ❌
 * 因此 backend 的 spawn 与健康判定全部上移到 globalSetup，worker 侧只读映射文件。
 */
import { spawn, execSync, type ChildProcess } from 'node:child_process'
import * as fs from 'node:fs'
import * as net from 'node:net'
import * as os from 'node:os'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND_DIR = path.resolve(__dirname, '..')
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..')
const BACKEND_DIR = path.join(REPO_ROOT, 'backend')

// 后端权威 venv 解释器（含 fastapi/uvicorn/sqlalchemy/alembic，CI 用 python3 回退）
const MANAGED_PY = 'C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe'

/**
 * 治理 E2E 一次性系统引导令牌（确定性，>=32 位）。
 * 仅注入本 spec 的隔离临时 backend；spec 走真实治理序列，令牌绝不入库/日志/审计。
 * 可被进程环境变量覆盖（CI 若需独立值）。
 */
const E2E_BOOTSTRAP_TOKEN =
  process.env.E2E_BOOTSTRAP_TOKEN || 'e2e-governance-bootstrap-token-0123456789abcdef-0123456789'

/**
 * E2E 确定性铁律：per-spec backend 一律【不带真实 AI 提供方密钥】启动。
 *
 * 实证（2026-10-23，V1.0-42 #565 收口）：
 *  - CI browser-e2e job 不注入任何 AI 密钥 → ai platform is_available()=False →
 *    Ops Loop 各步走业务内置 simulated 降级（solution/scoring spec 头部契约：
 *    「AI 不设密钥（simulated）」），飞轮编排毫秒级完成，retrospective spec 通过。
 *  - 本机 shell 一旦 export 了 STARSEA_API_KEY 等提供方密钥，子进程经
 *    ...process.env 继承后 is_available()=True（providers 配置中 starsea/deepseek
 *    enabled=true，api_key_ref=env:*）→ retrospective 飞轮编排的「策略/方案」两步
 *    会发真实外部 HTTP（provider 超时 60s/步）；全量 31 个 backend 并发负载下
 *    单步 Toast 超过默认 10s expect 超时 → 假失败（隔离单跑 4/4、CI 基线通过，
 *    均证明非产品回归，而是环境差异）。
 *  - E2E 职责是 UI/编排链路/门禁红线，不断言 AI 生成内容（真实 AI 集成由 backend
 *    单测 + business-ai-launch 的离线 echo（BID_AI_E2E_ECHO）覆盖）。故默认剥离
 *    提供方密钥 = 与权威门禁（CI）环境对齐，非弱化覆盖。
 *
 * 确需 AI 的 spec 显式按 spec 注入（如 BID_AI_E2E_ECHO 离线 echo，零网络），
 * 不受本默认影响。LLM_API_KEY 同属 legacy llm.py 通道密钥，一并剥离以保证
 * getAIConfig().configured 在本机与 CI 一致（false）。
 */
const AI_SECRET_ENV_KEYS = [
  'STARSEA_API_KEY',
  'VOLCARK_API_KEY',
  'DEEPSEEK_API_KEY',
  'OPENAI_API_KEY',
  'ANTHROPIC_API_KEY',
  'GEMINI_API_KEY',
  'ARK_API_KEY',
  'DASHSCOPE_API_KEY',
  'ZHIPU_API_KEY',
  'MOONSHOT_API_KEY',
  'LINGXI_API_KEY',
  'AI_RELAY_API_KEY',
  'PRIVATE_MODEL_API_KEY',
  'LLM_API_KEY',
]

export function resolvePython(): string {
  if (process.env.E2E_PYTHON && fs.existsSync(process.env.E2E_PYTHON)) {
    return process.env.E2E_PYTHON
  }
  if (fs.existsSync(MANAGED_PY)) return MANAGED_PY
  return 'python3' // CI (ubuntu)
}

/** 向 OS 申请空闲端口（net server 在 worker 内也是安全的，spawn/http 才是致命项）。 */
export function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address() as net.AddressInfo | null
      if (!addr) { reject(new Error('freePort: no address')); return }
      srv.close(() => resolve(addr.port))
    })
  })
}

export interface Backend {
  /** 该 backend 归属的 spec 文件绝对路径（隔离键） */
  key: string
  url: string
  port: number
  proc: ChildProcess | null
  tmpDir: string
  logPath: string
  logFd: number
  /** false 表示复用外部已运行环境；registry 不拥有也不得停止该进程。 */
  managed: boolean
}

/**
 * 可选外部 runtime。未配置时返回 null，调用方继续使用隔离临时 backend。
 * 仅接受无凭据的 http(s) 根地址，避免把 token/路径误当成 E2E authority。
 */
export function externalRuntimeUrl(): string | null {
  const raw = process.env.E2E_EXTERNAL_BASE_URL?.trim()
  if (!raw) return null
  let parsed: URL
  try { parsed = new URL(raw) } catch { throw new Error(`E2E_EXTERNAL_BASE_URL 无效：${raw}`) }
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) {
    throw new Error('E2E_EXTERNAL_BASE_URL 必须是无凭据的 http(s) 地址')
  }
  if (parsed.pathname !== '/' || parsed.search || parsed.hash) {
    throw new Error('E2E_EXTERNAL_BASE_URL 必须指向 runtime 根地址，不得包含路径、查询或 fragment')
  }
  return parsed.origin
}

/** 构造不受 registry 管理的外部 backend 句柄；停止阶段必须保持 no-op。 */
export function externalBackend(key: string, url: string): Backend {
  return { key, url, port: Number(new URL(url).port || 0), proc: null, tmpDir: '', logPath: '', logFd: -1, managed: false }
}

/** 预检：E2E 跑的是构建产物，dist 缺失会导致一堆莫名其妙的失败。 */
export function assertDistBuilt(): void {
  const idx = path.join(FRONTEND_DIR, 'dist', 'index.html')
  if (!fs.existsSync(idx)) {
    throw new Error(
      `frontend/dist/index.html 不存在 —— E2E 跑的是构建产物，请先执行 vite build。\n` +
      `期望路径：${idx}`
    )
  }
}

function tailLog(logPath: string, bytes = 8000): string {
  try { return fs.readFileSync(logPath, 'utf8').slice(-bytes) } catch { return '' }
}

/** 就绪判定读 uvicorn 自己的日志，避免在进程内发起 HTTP/TCP 请求。 */
const READY_RE = /Uvicorn running on|Application startup complete/

/** 启动一个 per-spec 独立 backend 并等待就绪。 */
export async function startBackend(key: string, timeoutMs = 120000): Promise<Backend> {
  const port = await freePort()
  const safe = path.basename(key).replace(/[^A-Za-z0-9._-]/g, '_').replace(/\.spec\.ts$/, '')
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), `bid-e2e-${safe}-`))
  const dbPath = path.join(tmpDir, 'e2e.db')
  const dbUrl = 'sqlite:///' + dbPath.replace(/\\/g, '/')

  const logPath = path.join(tmpDir, 'backend.log')
  const logFd = fs.openSync(logPath, 'w')

  // 子进程环境：继承父环境 → 覆盖隔离项 → 剥离 AI 提供方密钥（见 AI_SECRET_ENV_KEYS 注释）。
  // 顺序不可换：先复制再删，避免误删调用方显式注入的 spec 级变量。
  const childEnv: NodeJS.ProcessEnv = { ...process.env }
  for (const k of AI_SECRET_ENV_KEYS) delete childEnv[k]

  const proc = spawn(
    resolvePython(),
    ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(port)],
    {
      cwd: BACKEND_DIR,
      env: {
        ...childEnv,
        DATABASE_URL: dbUrl,
        PORT: String(port),
        HOST: '127.0.0.1',
        APP_ENV: 'dev',          // dev：种子 admin/manager/member（密码 123456）
        BID_SKIP_DEMO: '1',      // 跳过 flywheel demo 数据污染
        BID_AUTO_MIGRATE: '1',   // 真实 Alembic 建表
        // 治理 E2E：一次性系统引导须部署层凭据。此处注入【确定性的 E2E 测试令牌】，
        // 仅存在于本 spec 的临时 backend（独立端口/临时 SQLite），属隔离测试环境；
        // 对应 spec 走真实 /system/bootstrap + 孤儿治理 + 租户治理序列，绝不绕过门禁。
        BID_SYSTEM_BOOTSTRAP_TOKEN: E2E_BOOTSTRAP_TOKEN,
        // 治理 E2E：为默认租户种一个测试治理主体（manager），使正常租户治理端点可用。
        // 仅 dev + 显式开启才生效（main.py 门控），生产绝不注入。
        BID_E2E_SEED_GOVERNOR: '1',
        // E2E 隔离后端：仅 business-ai-launch spec 注入离线 echo AI service（零网络、
        // 确定性），使 PLATFORM_AI 执行闭环可在无真实密钥下离线验证（main.py 门控）。
        // 【必须按 spec 限定】：若对所有 spec 注入，会把前端 getAIConfig 探得的
        // aiCfg.enabled/configured 翻真，改变既有解析类页面（BidDocAnalysis 等）
        // 的渲染/状态，破坏其确定性规则模拟路径 —— 曾致 biddoc-score 闭环回归。
        ...(key.includes('business-ai-launch') ? { BID_AI_E2E_ECHO: '1' } : {}),
        // 仅寻源 spec 注入「已映射项目对」种子，避免影响其它 spec 的项目列表
        ...(['sourcing','pricing','delivery'].some((k) => key.includes(k)) ? { BID_E2E_SOURCING_SEED: '1' } : {}),
      },
      // 写文件而非 pipe：pipe 写满会让 uvicorn block 在 write() 上无法响应 kill。
      stdio: ['ignore', logFd, logFd],
    }
  )
  // 诊断：spawn 失败（ENOENT/EACCES）不会写日志文件，必须显式打到 Job Log
  proc.on('error', (err) => {
    // eslint-disable-next-line no-console
    console.error(`[e2e-backend] spawn 失败 spec=${key} port=${port} ` +
      `cmd=${resolvePython()} cwd=${BACKEND_DIR}: ${err.message}`)
  })
  // eslint-disable-next-line no-console
  console.log(`[e2e-backend] 启动 spec=${key} pid=${proc.pid ?? 'n/a'} port=${port} log=${logPath}`)
  proc.unref()

  const b: Backend = { key, url: `http://127.0.0.1:${port}`, port, proc, tmpDir, logPath, logFd, managed: true }

  const started = Date.now()
  for (;;) {
    if (proc.exitCode !== null) {
      await stopBackend(b)
      throw new Error(
        `backend 提前退出 (spec=${key}, port=${port}, code=${proc.exitCode})\n` +
        `--- backend log ---\n${tailLog(logPath)}`
      )
    }
    if (READY_RE.test(tailLog(logPath))) break
    if (Date.now() - started > timeoutMs) {
      await stopBackend(b)
      // 诊断：超时必须能区分「没起来 / 起来了但没监听 / 监听但没就绪」
      let listening = false
      await new Promise<void>((resolve) => {
        const sock = net.connect({ host: '127.0.0.1', port }, () => {
          listening = true; sock.destroy(); resolve()
        })
        sock.on('error', () => { sock.destroy(); resolve() })
        setTimeout(() => { sock.destroy(); resolve() }, 1500)
      })
      const logBody = tailLog(logPath)
      // eslint-disable-next-line no-console
      console.error(
        `[e2e-backend] 超时诊断 spec=${key} pid=${proc.pid ?? 'n/a'} ` +
        `exitCode=${proc.exitCode ?? 'null'} signal=${proc.signalCode ?? 'null'} ` +
        `portListening=${listening} logBytes=${logBody.length}\n` +
        `--- backend log ---\n${logBody || '(空)'}`)
      throw new Error(
        `backend 未就绪超时 ${timeoutMs}ms (spec=${key}, port=${port})\n` +
        `pid=${proc.pid ?? 'n/a'} exit=${proc.exitCode ?? 'null'} ` +
        `listening=${listening} logBytes=${logBody.length}\n` +
        `--- backend log ---\n${logBody || '(空；spawn 失败或进程被杀时通常为空)'}`
      )
    }
    await new Promise((r) => setTimeout(r, 200))
  }

  if (process.env.E2E_VERBOSE === '1') {
    // eslint-disable-next-line no-console
    console.log(`[e2e-isolation] ${path.basename(key)} -> ${b.url} (db=${dbPath})`)
  }
  return b
}

/** 单步清理的最长等待，避免收尾阶段永久阻塞（见 stopBackend 注释）。 */
const KILL_TIMEOUT_MS = 10000
const RMDIR_TIMEOUT_MS = 15000

/** 杀进程树 + 关日志 fd + 删临时目录。 */
export async function stopBackend(b: Backend): Promise<void> {
  if (!b.managed || b.proc == null) return
  // Windows：proc.kill 只终止父 python 句柄，uvicorn 子进程树常不响应 SIGTERM。
  // 用 taskkill /T /F 杀整棵树，且不依赖 exit 事件（会挂住进程）。
  //
  // 【必须带 timeout】taskkill /T /F 在个别进程状态下会一直不返回，
  // 没有 timeout 的 execSync 会让 globalSetup teardown 永久卡死
  // （实测：用例 37/37 全部跑完后，run 挂住 19 分钟不退出）。
  // 超时即放弃，残留子进程由 OS 回收，绝不阻塞整轮测试的结论输出。
  if (process.platform === 'win32' && b.proc.pid != null) {
    try {
      execSync(`taskkill /PID ${b.proc.pid} /T /F`, { stdio: 'ignore', timeout: KILL_TIMEOUT_MS })
    } catch { /* 进程已退出 或 超时放弃 */ }
  } else {
    try { b.proc.kill('SIGTERM') } catch { /* ignore */ }
    try { b.proc.kill('SIGKILL') } catch { /* ignore */ }
  }

  await new Promise((r) => setTimeout(r, 300))
  try { fs.closeSync(b.logFd) } catch { /* ignore */ }

  if (process.env.E2E_KEEP_TMP === '1') {
    // 排障用：保留临时目录与 backend.log（含 uvicorn 堆栈）
    return
  }
  // 删除临时目录：Windows 上**不用** fs.rmSync —— 它会被本机安全删除 shim
  // （回收站机制）接管，导致收尾极慢甚至卡住。改用系统 rmdir：直接删除且带超时。
  try {
    if (process.platform === 'win32') {
      execSync(`cmd /c rmdir /s /q "${b.tmpDir}"`, { stdio: 'ignore', timeout: RMDIR_TIMEOUT_MS })
    } else {
      fs.rmSync(b.tmpDir, { recursive: true, force: true })
    }
  } catch { /* 忽略：残留临时目录由 OS 清理 */ }
}
