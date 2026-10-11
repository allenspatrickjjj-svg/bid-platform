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
  const specFiles = fs
    .readdirSync(__dirname)
    .filter((f) => f.endsWith('.spec.ts') && !f.startsWith('_'))
    .sort()

  const externalUrl = externalRuntimeUrl()
  const backends: Backend[] = externalUrl
    ? specFiles.map((f) => externalBackend(path.resolve(__dirname, f), externalUrl))
    : await Promise.all(specFiles.map((f) => startBackend(path.resolve(__dirname, f))))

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
