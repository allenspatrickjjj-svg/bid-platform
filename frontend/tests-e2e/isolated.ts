/**
 * Phase 14.4 E2E Isolation Hardening — 每 spec 独立 baseURL 的 test 导出
 *
 * 用法（所有 spec 一律如此，禁止再 `import { test } from '@playwright/test'`）：
 *   import { test, expect } from './isolated'
 *
 * 机制：
 *   globalSetup 为每个 spec 文件启动了**专属** backend（独立端口 / 独立临时 SQLite /
 *   独立 uvicorn 进程），并把「spec 绝对路径 → baseURL」写进映射文件。
 *   本文件的 baseURL fixture 只做一次**纯文件读取**即可拿到本 spec 的 URL。
 *
 * 【为什么这里绝对不能 spawn 或发 HTTP】
 * Windows 实测：Playwright worker 内 spawn 子进程或使用 Node http 客户端，都会导致
 * worker 收尾后无法退出 → 等满 300s 被强杀 → 整轮 run exit 1（用例全绿也没用）。
 * 详见 backend-registry.ts 顶部说明。
 *
 * 因此：spec 之间的隔离由**进程级资源隔离**保证，与文件名、字母序、是否 serial、
 * workers 数量全部无关。前端 page.goto('/') 自动打到本 spec 的 backend。
 */
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { test as base, expect } from '@playwright/test'

const DEFAULT_MAP_PATH = path.join(os.tmpdir(), 'bid-e2e-backend-map.json')

let cachedMap: Record<string, string> | null = null

function backendMap(): Record<string, string> {
  if (cachedMap) return cachedMap
  const p = process.env.E2E_BACKEND_MAP || DEFAULT_MAP_PATH
  if (!fs.existsSync(p)) {
    throw new Error(
      `E2E backend 映射文件不存在：${p}\n` +
      `请确认 globalSetup 已执行（playwright.config.ts 的 globalSetup 指向 tests-e2e/global-setup.ts）。`
    )
  }
  cachedMap = JSON.parse(fs.readFileSync(p, 'utf8')) as Record<string, string>
  return cachedMap
}

export const test = base.extend<{ baseURL: string }>({
  baseURL: async ({}, use, testInfo) => {
    const key = path.resolve(testInfo.file)
    const map = backendMap()
    let url = map[key]
    if (!url) {
      // 回退：按 basename 匹配（隔离键唯一，兼容路径大小写/分隔符差异）
      const base = path.basename(key)
      const hit = Object.entries(map).find(([k]) => path.basename(k) === base)
      if (hit) url = hit[1]
    }
    if (!url) {
      throw new Error(
        `spec 未分配到独立 backend：${key}\n` +
        `已知 spec：${Object.keys(map).join(', ')}\n` +
        `（globalSetup 会为 tests-e2e 下每个 *.spec.ts 各起一个 backend）`
      )
    }
    await use(url)
  },
})

export { expect }
