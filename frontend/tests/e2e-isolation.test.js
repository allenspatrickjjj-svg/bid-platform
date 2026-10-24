/**
 * Phase 14.4 E2E Isolation Hardening — 结构性守卫
 *
 * 目的：把「每 spec 独立隔离」从约定升级为**可被测试断言的不变量**，
 * 防止后续新增 spec 时不经意回退到 Phase 14.3 的脆弱做法
 * （共享单库 + 靠文件名排序/serial 规避污染）。
 *
 * 这些是静态源码扫描，不需要浏览器，因此跑在 vitest（前端单测门禁）里；
 * E2E 本身也必须保持 blocking，禁止通过 job 级容错或重试掩盖失败。
 */
import { describe, it, expect } from 'vitest'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const E2E_DIR = path.resolve(__dirname, '..', 'tests-e2e')

const specFiles = fs
  .readdirSync(E2E_DIR)
  .filter((f) => f.endsWith('.spec.ts'))
  .sort()

const read = (f) => fs.readFileSync(path.join(E2E_DIR, f), 'utf8')

describe('E2E 隔离守卫', () => {
  it('至少存在一个 spec 文件', () => {
    expect(specFiles.length).toBeGreaterThan(0)
  })

  it('每个 spec 必须从 ./isolated 导入 test（禁止直接用 @playwright/test）', () => {
    const violations = []
    for (const f of specFiles) {
      const src = read(f)
      // 顶层具名导入里带 test 的，来源必须是 './isolated'
      const m = src.match(/^import\s*\{([^}]*)\}\s*from\s*'([^']+)'/gm) || []
      let importsTest = false
      let fromIsolated = false
      let fromPlaywright = false
      for (const line of m) {
        const names = (line.match(/\{([^}]*)\}/) || ['', ''])[1]
          .split(',')
          .map((s) => s.trim())
        if (!names.includes('test')) continue
        importsTest = true
        if (line.includes("'./isolated'")) fromIsolated = true
        if (line.includes("'@playwright/test'")) fromPlaywright = true
      }
      if (!importsTest || fromPlaywright || !fromIsolated) {
        violations.push(f)
      }
    }
    expect(
      violations,
      `以下 spec 未从 ./isolated 导入 test（会退回到共享 backend）：${violations.join(', ')}`
    ).toEqual([])
  })

  it('spec 文件名不得带顺序 hack 前缀（如 b-tenders）', () => {
    // Phase 14.3 曾用 b-tenders.spec.ts 靠字母序抢跑以保证空态；该 hack 已废弃。
    const bad = specFiles.filter((f) => /^[a-z]-.+\.spec\.ts$/.test(f))
    expect(
      bad,
      `发现文件名顺序 hack（单字母前缀）：${bad.join(', ')}。隔离须靠 per-spec 独立 backend，不得靠命名/顺序。`
    ).toEqual([])
  })

  it('backend-registry 必须提供 per-spec 生命周期 API 且使用独立临时目录', () => {
    const src = read('backend-registry.ts')
    for (const api of ['startBackend', 'stopBackend', 'freePort']) {
      expect(src, `backend-registry.ts 缺少 export ${api}`).toContain(`export ${api.startsWith('free') ? 'function' : 'async function'} ${api}`)
    }
    // 每个 spec 一个独立临时目录（独立 SQLite 落在这里）
    expect(src).toContain('mkdtempSync')
    // 端口由 OS 分配，杜绝跨 worker 撞端口
    expect(src).toContain('freePort')
    // 独立库必须经 DATABASE_URL 注入
    expect(src).toContain('DATABASE_URL')
  })

  it('backend-registry 支持显式 external runtime，并保留隔离 backend fallback', () => {
    const registry = read('backend-registry.ts')
    const setup = read('global-setup.ts')
    expect(registry).toContain('E2E_EXTERNAL_BASE_URL')
    expect(registry).toContain('externalRuntimeUrl')
    expect(registry).toContain('externalBackend')
    expect(registry).toContain('if (!b.managed || b.proc == null) return')
    expect(setup).toContain('externalRuntimeUrl()')
    expect(setup).toContain('externalBackend(')
    expect(setup).toContain('startBackend(')
    expect(setup).toMatch(/externalUrl\s*\?[\s\S]*externalBackend[\s\S]*:\s*await Promise\.all[\s\S]*startBackend/)
    const helpers = read('helpers.ts')
    expect(helpers).toContain('E2E_ADMIN_PASSWORD')
    expect(helpers).toContain("|| '123456'")
  })

  it('globalSetup 必须为每个 spec 各起一个 backend 并写出映射文件', () => {
    const src = read('global-setup.ts')
    expect(src).toContain('readdirSync')
    expect(src).toContain('startBackend')
    expect(src).toContain('stopBackend')
    expect(src).toContain('writeFileSync')
    expect(src).toContain('E2E_BACKEND_MAP')
  })

  it('isolated.ts 的 baseURL 必须按 spec 文件隔离，且不得在 worker 内 spawn 或发 HTTP', () => {
    const src = read('isolated.ts')
    expect(src).toContain('testInfo.file')
    expect(src).toContain('backendMap')
    // 【防回归硬约束】worker 内 spawn 子进程 / 使用 http 客户端会让 Playwright worker
    // 在 Windows 上无法退出（等满 300s 被强杀，整轮 run exit 1）。
    expect(src, 'isolated.ts 不得 import node:child_process').not.toMatch(/from 'node:child_process'/)
    expect(src, 'isolated.ts 不得使用 http/https 客户端').not.toMatch(/from 'node:https?'/)
    expect(src, 'isolated.ts 不得使用 fetch').not.toMatch(/\bfetch\(/)
  })

  it('任何 E2E 运行期文件都不得使用 HTTP 客户端', () => {
    // 实测（Windows 本机）：worker 内 http 客户端/spawn 会让 worker 退不出；
    // 连 globalSetup（runner）里对 backend 发 HTTP 预热也会卡住整轮 run
    // （backend 已启动后 10 分钟无输出）。就绪判定只读 uvicorn 日志，
    // 运行时一律不主动发请求。
    const files = ['isolated.ts', 'backend-registry.ts', 'global-setup.ts', ...specFiles]
    for (const f of files) {
      const src = read(f)
      expect(src, `${f} 不得 import node:http(s)`).not.toMatch(/from 'node:https?'/)
      expect(src, `${f} 不得使用 fetch`).not.toMatch(/\bfetch\(/)
    }
    for (const f of ['isolated.ts', ...specFiles]) {
      expect(read(f), `${f} 不得 spawn 子进程`).not.toMatch(/from 'node:child_process'/)
    }
  })

  it('backend 就绪判定不得使用 HTTP 客户端（改用日志就绪标记）', () => {
    const src = read('backend-registry.ts')
    expect(src, 'backend-registry.ts 不得使用 http/https 客户端').not.toMatch(/from 'node:https?'/)
    expect(src, 'backend-registry.ts 不得使用 fetch').not.toMatch(/\bfetch\(/)
    expect(src).toContain('Uvicorn running on')
  })

  it('playwright.config 不得把 retries 当作掩盖 flake 的手段（默认 0）', () => {
    const cfg = fs.readFileSync(path.resolve(E2E_DIR, '..', 'playwright.config.ts'), 'utf8')
    expect(cfg).toMatch(/E2E_RETRIES\s*\|\|\s*0/)
  })

  it('CI browser-e2e 必须是 blocking gate', () => {
    const workflow = fs.readFileSync(
      path.resolve(E2E_DIR, '..', '..', '.github', 'workflows', 'ci.yml'),
      'utf8'
    )
    const browserJob = workflow.match(/\n  browser-e2e:\n([\s\S]*?)(?=\n  [a-zA-Z0-9_-]+:|$)/)?.[1] || ''
    expect(browserJob, 'CI 缺少 browser-e2e job').not.toBe('')

    // Phase 43：断言精确到**步骤**，不再对整块 job 一刀切。
    // 约定：跑用例的步骤是硬门禁；仅「证据上传」可 best-effort
    //（GitHub 制品配额耗尽时上传失败，不应把已通过的用例判红）。
    const stepAt = (name) => {
      const idx = browserJob.indexOf(`- name: ${name}`)
      if (idx < 0) return ''
      const rest = browserJob.slice(idx)
      const next = rest.slice(1).search(/\n {6}- name:/)
      return next < 0 ? rest : rest.slice(0, next + 1)
    }

    const runStep = stepAt('Run browser E2E')
    expect(runStep, 'CI 缺少 Run browser E2E 步骤').not.toBe('')
    expect(runStep, 'Run browser E2E 不得 continue-on-error 掩盖失败')
      .not.toMatch(/continue-on-error:\s*true/)

    const uploadStep = stepAt('Upload E2E evidence')
    expect(uploadStep, 'CI 缺少证据上传步骤').not.toBe('')
    expect(uploadStep, '证据上传应为 best-effort（制品配额受限不判红）')
      .toMatch(/continue-on-error:\s*true/)
    expect(uploadStep, '证据保留期应 <= 3 天以控制制品配额')
      .toMatch(/retention-days:\s*[1-3]\b/)
  })
})
