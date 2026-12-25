/**
 * Phase 15.1 — GitHub Actions 最小权限结构守卫。
 *
 * 普通工作流只做测试与本地镜像构建，不发布、不部署、不回写仓库，因此：
 * - 顶层 GITHUB_TOKEN 只能读取 contents；
 * - checkout 不得把凭据持久化进 runner 的本地 Git 配置。
 *
 * release.yml 是唯一例外：它仅由版本 tag 触发，只在 release job 内
 * 授予 contents: write，用于创建 GitHub Release，顶层仍为只读。
 *
 * 采用文本结构断言，避免 YAML 1.1 解析器把 GitHub Actions 的 `on` 当成布尔值。
 */
import { describe, expect, it } from 'vitest'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const WORKFLOW_DIR = path.resolve(__dirname, '..', '..', '.github', 'workflows')
const workflowFiles = fs.readdirSync(WORKFLOW_DIR).filter((name) => name.endsWith('.yml')).sort()

describe('CI 最小权限守卫', () => {
  it('每个工作流顶层都把 GITHUB_TOKEN 收敛为 contents: read', () => {
    expect(workflowFiles.length).toBeGreaterThan(0)
    for (const name of workflowFiles) {
      const source = fs.readFileSync(path.join(WORKFLOW_DIR, name), 'utf8')
      expect(source, `${name} 缺少顶层最小权限声明`).toMatch(
        /^permissions:\r?\n  contents: read\s*$/m
      )
      if (name !== 'release.yml' && name !== 'publish-image.yml') {
        expect(source, `${name} 不得声明 write 权限`).not.toMatch(/^\s+[a-z-]+:\s*write\s*$/m)
      }
    }
  })

  it('发布写权限仅限 tag 触发的 release job', () => {
    const source = fs.readFileSync(path.join(WORKFLOW_DIR, 'release.yml'), 'utf8')
    expect(source).toMatch(/^\s{4}tags:\r?\n\s{6}-\s*["']v\*\.\*\.\*["']\s*$/m)
    expect(source).not.toMatch(/^\s{2}(branches|pull_request|workflow_dispatch):/m)
    expect(source).toMatch(
      /^\s{4}permissions:\r?\n\s{6}contents:\s*write\s*$/m
    )
    expect(source).toMatch(/permissions:[\s\S]*checks:\s*read/)
    expect((source.match(/^\s+[a-z-]+:\s*write\s*$/gm) || []).length).toBe(1)
    expect(source).not.toMatch(/packages:\s*write|id-token:\s*write|actions:\s*write/)
  })

  it('镜像发布写权限仅限手动触发的 publish-image job', () => {
    const source = fs.readFileSync(path.join(WORKFLOW_DIR, 'publish-image.yml'), 'utf8')
    // 仅手动触发：不得由 push / pull_request / tag 自动发布镜像
    expect(source).toMatch(/^on:\r?\n  workflow_dispatch:/m)
    expect(source).not.toMatch(/^\s{2}(push|pull_request|branches|tags):/m)
    // 写权限只在 job 级、且唯一写权限为 packages: write（顶层 contents: read 由上个用例校验）
    expect(source).toMatch(
      /^\s{4}permissions:\r?\n\s{6}contents:\s*read\r?\n\s{6}packages:\s*write\s*$/m
    )
    expect((source.match(/^\s+[a-z-]+:\s*write\s*$/gm) || []).length).toBe(1)
    expect(source).not.toMatch(/(contents|id-token|actions):\s*write/)
  })

  it('所有 checkout 步骤都禁用凭据持久化', () => {
    for (const name of workflowFiles) {
      const source = fs.readFileSync(path.join(WORKFLOW_DIR, name), 'utf8')
      const checkoutCount = (source.match(/uses:\s*actions\/checkout@/g) || []).length
      const hardenedCount = (source.match(/persist-credentials:\s*false/g) || []).length
      expect(checkoutCount, `${name} 应至少包含一个 checkout`).toBeGreaterThan(0)
      expect(hardenedCount, `${name} 有 checkout 未禁用凭据持久化`).toBe(checkoutCount)
    }
  })

  it('所有第三方 Action 都固定到不可变 commit SHA', () => {
    for (const name of workflowFiles) {
      const source = fs.readFileSync(path.join(WORKFLOW_DIR, name), 'utf8')
      const uses = [...source.matchAll(/^\s*-?\s*uses:\s*([^\s#]+)(?:\s+#\s*(\S+))?\s*$/gm)]
      expect(uses.length, `${name} 应至少使用一个第三方 Action`).toBeGreaterThan(0)
      for (const match of uses) {
        const reference = match[1]
        const versionComment = match[2]
        expect(reference, `${name} 的 ${reference} 必须固定为 40 位 commit SHA`)
          .toMatch(/^[\w.-]+\/[\w.-]+@[0-9a-f]{40}$/)
        expect(versionComment, `${name} 的 ${reference} 必须保留可读版本注释`).toMatch(/^v\d+/)
      }
    }
  })

  it('每个 CI job 都有合理的执行超时', () => {
    // 默认上限 30m；仅允许有实测依据的逐 job 例外（并仍受上限约束）。
    // 例外的理由必须写在对应 workflow 的注释里，不靠放宽全局上限掩盖。
    const jobTimeoutOverrides = { 'ci.yml': { test: 45 } }
    for (const name of workflowFiles) {
      const source = fs.readFileSync(path.join(WORKFLOW_DIR, name), 'utf8')
      const jobCount = (source.match(/^  [a-zA-Z0-9_-]+:\r?\n    runs-on:/gm) || []).length
      const timeouts = [...source.matchAll(/^    timeout-minutes:\s*(\d+)\s*$/gm)]
        .map((match) => Number(match[1]))
      expect(jobCount, `${name} 应至少定义一个 job`).toBeGreaterThan(0)
      expect(timeouts.length, `${name} 每个 job 都必须显式设置 timeout-minutes`).toBe(jobCount)
      for (const timeout of timeouts) {
        expect(timeout, `${name} timeout-minutes 不得低于 5`).toBeGreaterThanOrEqual(5)
      }
      // 逐 job 例外：按 job 块解析 timeout，只对显式登记的 job 放宽到登记上限。
      const lines = source.split(/\r?\n/)
      let inJobs = false
      let currentJob = null
      const perJob = new Map()
      for (const line of lines) {
        if (/^jobs:\s*$/.test(line)) { inJobs = true; continue }
        if (inJobs && /^[A-Za-z0-9_-]+:\s*$/.test(line)) { inJobs = false; currentJob = null }
        if (!inJobs) continue
        const jobMatch = line.match(/^ {2}([A-Za-z0-9_-]+):\s*$/)
        if (jobMatch) { currentJob = jobMatch[1]; continue }
        const t = line.match(/^ {4}timeout-minutes:\s*(\d+)\s*$/)
        if (t && currentJob) perJob.set(currentJob, Number(t[1]))
      }
      expect(perJob.size, `${name} 每个 job 都必须能解析到 timeout-minutes`).toBe(jobCount)
      const overrides = jobTimeoutOverrides[name] || {}
      for (const job of Object.keys(overrides)) {
        expect(perJob.has(job), `${name} 例外登记了不存在的 job: ${job}`).toBe(true)
      }
      for (const [job, timeout] of perJob) {
        const max = overrides[job] || 30
        expect(timeout, `${name}:${job} timeout-minutes 不得超过 ${max}`).toBeLessThanOrEqual(max)
      }
    }
  })
})
