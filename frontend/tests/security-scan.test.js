// Phase 13.5 — 前端源码安全/一致性静态扫描。
// 与后端"密钥永不入库"红线对齐：前端源码不得出现明文密钥、硬编码令牌、
// 绝对本机 API 地址（必须走同源相对路径 / Vite 代理）。
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const SRC = resolve(HERE, '..', 'src')

function walk(dir) {
  const out = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...walk(full))
    else if (/\.(js|jsx|ts|tsx)$/.test(entry)) out.push(full)
  }
  return out
}

const FILES = walk(SRC)

const FORBIDDEN = [
  { name: '明文 OpenAI 风格密钥', pattern: /sk-[A-Za-z0-9]{12,}/ },
  { name: '硬编码 Bearer 令牌', pattern: /Bearer\s+[A-Za-z0-9._-]{20,}/ },
  { name: '绝对本机 API 地址', pattern: /https?:\/\/(localhost|127\.0\.0\.1)/ },
  { name: '明文 api_key 赋值', pattern: /api_key\s*[:=]\s*['"][^'"]{8,}['"]/ },
  { name: '硬编码 secret 赋值', pattern: /secret\s*[:=]\s*['"][^'"]{8,}['"]/ },
]

describe('前端源码静态扫描', () => {
  it('至少扫描到源码文件（防止扫描失效）', () => {
    expect(FILES.length).toBeGreaterThan(10)
  })

  for (const rule of FORBIDDEN) {
    it(`不含「${rule.name}」`, () => {
      const hits = FILES
        .map((file) => ({ file, text: readFileSync(file, 'utf8') }))
        .filter(({ text }) => rule.pattern.test(text))
        .map(({ file }) => relative(SRC, file))
      expect(hits, `命中文件: ${hits.join(', ')}`).toEqual([])
    })
  }
})

describe('api.js 运行时契约', () => {
  const source = readFileSync(join(SRC, 'api.js'), 'utf8')

  it('BASE 为空串（同源相对路径）', () => {
    expect(source).toMatch(/const BASE = ''/)
  })

  it('不直连绝对主机', () => {
    expect(source).not.toMatch(/https?:\/\//)
  })
})
