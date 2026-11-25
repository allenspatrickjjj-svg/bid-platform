/**
 * Phase 14.4 E2E Isolation Hardening — globalSetup（per-spec backend 编排 + 预检）
 *
 * 职责：
 *  1. 预检 dist / backend 目录存在；
 *  2. **为每个 spec 文件启动一个独立 backend**（独立端口 + 独立临时 SQLite +
 *     独立 uvicorn 子进程），并行启动；
 *  3. 把「spec 文件绝对路径 → baseURL」的映射写到 JSON 文件，
 *     并同步进 process.env.E2E_BACKEND_MAP 供 worker 读取；
 *  4. teardown：杀掉全部 backend 进程树、清理临时目录与映射文件。
 *
 * 【为什么 backend 必须在 globalSetup 里启动，不能在 worker 里】
 * Windows 实测：Playwright worker 进程只要 spawn 过子进程或用过 Node 的 http 客户端，
 * 收尾后就无法退出，Playwright 等满 300s 后强杀并报
 * "worker process did not exit within 300000ms after stop"，整轮 run 以 exit 1 结束。
 * 详见 backend-registry.ts 顶部说明与 _probe1~6 对照实验结论。
 *
 * 【为什么这样就消除了顺序/命名依赖】
 * 每个 spec 打的是**自己的** backend 与**自己的**库，互不可见。
 * 因此 spec 的文件名、字母序、执行先后、是否 serial、workers 数量都不影响结果
 * （Phase 14.3 的 b-tenders 命名 hack 即由此彻底移除）。
 */
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  assertDistBuilt,
  externalBackend,
  externalRuntimeUrl,
  startBackend,
  stopBackend,
  type Backend,
} from './backend-registry'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND_DIR = path.resolve(__dirname, '..')
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..')
const BACKEND_DIR = path.join(REPO_ROOT, 'backend')

/**
 * backend 启动并发上限（env 覆盖；默认不限，CI 行为不变）。
 *
 * Windows 本地实测：8+ 个 uvicorn + Alembic 冷启动并发时，某个 backend 会
 * 卡在启动窗口（日志为空、进程存活）直至 120s 超时——本机环境既有问题
 * （未改任何代码的首轮全量跑即复现；4 并发双轮稳定 8.3s）。与 CI（Linux）
 * 无关。本地可用 E2E_BACKEND_START_CONCURRENCY=4 缓解；生产/CI 不设该变量，
 * 保持全并行（31 个 spec 的启动 burst 在 Linux runner 上实测无此问题）。
 */
const START_CONCURRENCY = Number(process.env.E2E_BACKEND_START_CONCURRENCY || 0)

// 启动信号量（进程内单例；globalSetup 每进程只跑一次）。
let _active = 0
const _queue: Array<() => void> = []

function _acquire(): Promise<void> {
  return new Promise<void>((resolve) => {
    if (START_CONCURRENCY <= 0 || _active < START_CONCURRENCY) {
      _active += 1
      resolve()
    } else {
      _queue.push(() => { _active += 1; resolve() })
    }
  })
}

function _release(): void {
  _active -= 1
  const next = _queue.shift()
  if (next) next()
}

/** 取信号量槽位后执行启动任务（limit<=0 时直通，语义与原全并行一致）。 */
function withStartSlot<T>(task: () => Promise<T>): Promise<T> {
  return _acquire().then(() => task().finally(() => { _release() }))
}

// 映射文件固定路径：worker 侧无需依赖 env 传递即可定位（同一机器上并发跑会互相覆盖，
// 当前工作流不存在该场景；若将来需要，改为 globalSetup 注入 env 即可，env 优先）。
export const BACKEND_MAP_PATH = path.join(os.tmpdir(), 'bid-e2e-backend-map.json')

/**
 * 【不要在这里发 HTTP 做预热】
 * 曾尝试在 globalSetup 里对每个 backend 预热（GET / + POST /api/auth/login），
 * 把首次请求的迁移/种子开销挪出用例首登。实测本机（Windows）runner 进程同样会
 * 卡在该 HTTP 请求上：日志停在 backend 已启动、后续 10 分钟无任何输出，
 * 整轮 run 不产出结论。所以保持「启动只读日志、不主动发请求」的既有策略，
 * 登录慢的问题改由 loginViaUI 侧放宽等待解决（见 helpers.ts）。
 */
export default async function globalSetup(): Promise<() => Promise<void>> {
  // ---- 预检 ----
  const missing: string[] = []
  if (!fs.existsSync(path.join(FRONTEND_DIR, 'dist', 'index.html'))) {
    missing.push('frontend/dist/index.html —— 请先执行 vite build（npm run build）')
  }
  if (!fs.existsSync(path.join(BACKEND_DIR, 'main.py'))) {
    missing.push('backend/main.py —— backend 目录缺失')
  }
  if (missing.length) {
    throw new Error(`E2E 预检失败：\n  - ${missing.join('\n  - ')}`)
  }
  assertDistBuilt()

  // ---- 外部真实 runtime 优先；未配置时回退到 per-spec 隔离 backend ----

/**
 * 只启动本次会被执行的 spec 的 backend（单 spec 排障必需）。
 *
 * 优先级：E2E_SPECS 环境变量（逗号分隔，文件名或去后缀名）> CLI 位置参数中的
 * *.spec.ts > 全部。完整套件不传参时行为与之前完全一致（逐个 spec 都能跑）。
 */
function selectSpecs(all: string[]): string[] {
  const norm = (v: string) => v.replace(/\.spec\.ts$/, '')
  const explicit = (process.env.E2E_SPECS || '')
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean)
  if (explicit.length) {
    const want = new Set(explicit.map(norm))
    const picked = all.filter((f) => want.has(norm(f)))
    if (picked.length) return picked
  }
  const hinted = process.argv
    .slice(2)
    .filter((a) => a.endsWith('.spec.ts'))
    .map((a) => path.basename(a))
    .filter((b) => all.includes(b))
  if (hinted.length) return all.filter((f) => hinted.includes(f))
  return all
}

  const specFiles = selectSpecs(fs
    .readdirSync(__dirname)
    .filter((f) => f.endsWith('.spec.ts') && !f.startsWith('_'))
    .sort())

  const externalUrl = externalRuntimeUrl()
  const backends: Backend[] = externalUrl
    ? specFiles.map((f) => externalBackend(path.resolve(__dirname, f), externalUrl))
    : await Promise.all(specFiles.map((f) => withStartSlot(() => startBackend(path.resolve(__dirname, f)))))

  const map: Record<string, string> = {}
  for (const b of backends) map[path.resolve(b.key)] = b.url
  fs.writeFileSync(BACKEND_MAP_PATH, JSON.stringify(map, null, 2))
  process.env.E2E_BACKEND_MAP = BACKEND_MAP_PATH

  // eslint-disable-next-line no-console
  console.log(externalUrl
    ? `[e2e-runtime] ${backends.length} 个 spec 复用外部 runtime ${externalUrl}（不创建/停止外部进程）`
    : `[e2e-isolation] 已启动 ${backends.length} 个 per-spec backend（每 spec 独立端口 + 独立临时 SQLite）`)

  // ---- teardown ----
  return async () => {
    await Promise.all(backends.map((b) => stopBackend(b)))
    try { fs.rmSync(BACKEND_MAP_PATH, { force: true }) } catch { /* ignore */ }
  }
}
