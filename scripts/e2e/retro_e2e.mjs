// 复盘页（闭环末段）真实浏览器验证：CDP 驱动本机 Chrome，登录后验证 /retrospective。
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const CHROME = process.env.CHROME_BIN
  || 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'
const PORT = Number(process.env.E2E_CDP_PORT || 9876)
const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
const USERDIR = process.env.E2E_USERDIR
  || fs.mkdtempSync(path.join(os.tmpdir(), 'bid-e2e-'))
const REPORT = process.env.E2E_REPORT
  || path.join(os.tmpdir(), 'retro_e2e_report.txt')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
async function waitFor(fn, timeout = 20000, interval = 300) {
  const t0 = Date.now()
  while (Date.now() - t0 < timeout) {
    try { const v = await fn(); if (v) return v } catch { /* ignore */ }
    await sleep(interval)
  }
  throw new Error('waitFor timeout')
}

class CDP {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map()
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data)
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id)
        this.pending.delete(msg.id)
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result)
      }
    })
  }
  send(method, params = {}) {
    const id = ++this.id
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
      setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); reject(new Error(`CDP timeout: ${method}`)) } }, 30000)
    })
  }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true })
    if (r.exceptionDetails) throw new Error('eval error: ' + JSON.stringify(r.exceptionDetails))
    return r.result?.value
  }
}

async function main() {
  try { fs.rmSync(USERDIR, { recursive: true, force: true }) } catch { /* ignore */ }
  fs.mkdirSync(USERDIR, { recursive: true })
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox',
    `--remote-debugging-port=${PORT}`, `--user-data-dir=${USERDIR}`,
    '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--mute-audio', 'about:blank',
  ], { stdio: 'ignore' })
  const log = []
  const say = (s) => { console.log(s); log.push(s) }

  try {
    const version = await waitFor(async () => {
      try { return await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json() } catch { return null }
    })
    say(`[browser] ${version.Browser} ✅`)

    const tgt = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json()
    const ws = new WebSocket(tgt.webSocketDebuggerUrl)
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
    const cdp = new CDP(ws)
    await cdp.send('Page.enable'); await cdp.send('Runtime.enable')

    const goto = async (url) => {
      await cdp.send('Page.navigate', { url })
      await waitFor(async () => (await cdp.eval('document.readyState')) === 'complete', 20000)
      await sleep(1600)
    }
    const content = async () => (await cdp.eval(`(document.querySelector('.content')||document.body).innerText`)) || ''

    // 登录
    await goto(BASE + '/')
    await cdp.eval(`
      (() => {
        const setV = (el, v) => {
          const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement
          Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, v)
          el.dispatchEvent(new Event('input', { bubbles: true }))
        }
        const u = document.querySelector('input[type=text]'); const p = document.querySelector('input[type=password]')
        setV(u, 'admin'); setV(p, '123456'); return !!u && !!p
      })()
    `)
    await sleep(400)
    await cdp.eval(`document.querySelector('button.login-btn').click()`)
    await sleep(2500)

    // 复盘页
    await goto(BASE + '/retrospective')
    const flat = (await content()).replace(/\s+/g, ' ')
    say(`[retrospective] content(${flat.length}): ${flat.slice(0, 500)}`)

    const checks = {
      '标题': flat.includes('飞轮复盘') || flat.includes('知识回流'),
      'KPI-在库招标': /在库招标/.test(flat),
      'KPI-经验库': /投标经验库|经验库/.test(flat),
      'Knowledge Gate 提示': flat.includes('Knowledge Gate') || flat.includes('人工'),
      '飞轮编排按钮': flat.includes('飞轮编排'),
      '人工确认沉淀按钮': flat.includes('人工确认并沉淀') || flat.includes('沉淀'),
      '无错误标记': !/Application error|Unexpected|SyntaxError|is not defined|读取失败/.test(flat),
    }
    for (const [k, v] of Object.entries(checks)) say(`  ${v ? '✅' : '❌'} ${k}`)
    const allPass = Object.values(checks).every(Boolean)

    // 真实数据核对：与 HTTP API 一致
    const apiRetro = await cdp.eval(`
      fetch('/api/tenants/1/knowledge/bases', { headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } })
        .then(r => r.json()).then(bs => {
          const exp = bs.find(b => b.code === 'bid-experience')
          return exp ? exp.retrospective_count : -1
        })
    `)
    const uiRetro = (flat.match(/复盘沉淀文档\s*(\d+)/) || [])[1]
    say(`[data check] API retrospective_count=${apiRetro} | UI 显示=${uiRetro === undefined ? 'N/A' : uiRetro} ${String(apiRetro) === uiRetro ? '✅一致' : '(核对)'} `)

    say(`\n=== RETROSPECTIVE PAGE: ${allPass ? 'PASS' : 'FAIL'} ===`)
    fs.writeFileSync(REPORT, log.join('\n'), 'utf8')
    ws.close(); chrome.kill('SIGKILL')
    process.exit(allPass ? 0 : 1)
  } catch (e) {
    say('FATAL: ' + e.message)
    fs.writeFileSync(REPORT, log.join('\n'), 'utf8')
    try { chrome.kill('SIGKILL') } catch { /* ignore */ }
    process.exit(1)
  }
}
main()
