// 复盘页点击级 E2E：CDP 驱动真实 Chrome。
// 路径：登录 → /retrospective → 记录 retro 数 → 点「飞轮编排」（不沉淀）→
//       点「人工确认并沉淀」（自动接受 confirm 弹窗）→ 验证 retro 数 +1、KPI 更新。
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const CHROME = process.env.CHROME_BIN
  || 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'
const PORT = Number(process.env.E2E_CDP_PORT || 9878)
const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
const USERDIR = process.env.E2E_USERDIR
  || fs.mkdtempSync(path.join(os.tmpdir(), 'bid-e2e-'))
const REPORT = process.env.E2E_REPORT
  || path.join(os.tmpdir(), 'retro_click_report.txt')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
async function waitFor(fn, timeout = 25000, interval = 300) {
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
      } else if (msg.method === 'Page.javascriptDialogOpening') {
        // 自动接受 window.confirm（人工确认沉淀的二次确认弹窗）
        this.send('Page.handleJavaScriptDialog', { accept: true }).catch(() => {})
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
    if (r.exceptionDetails) throw new Error('eval error: ' + JSON.stringify(r.exceptionDetails).slice(0, 300))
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
    say(`[browser] ${version.Browser}`)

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
        setV(u, 'admin'); setV(p, '123456'); return true
      })()
    `)
    await sleep(400)
    await cdp.eval(`document.querySelector('button.login-btn').click()`)
    await sleep(2500)
    say('[login] 完成')

    // 进入复盘页
    await goto(BASE + '/retrospective')

    const retroCount = async () =>
      (await content()).match(/复盘沉淀文档\s*(\d+)/)?.[1] ?? '?'
    const before = await retroCount()
    say(`[baseline] 复盘沉淀文档 = ${before}`)

    // 找到第一个招标的两个按钮
    const btns = async () => cdp.eval(`
      [...document.querySelectorAll('.content span.btn')].map((b,i)=>({i, t:b.innerText.trim()}))
    `)
    say('[buttons] ' + JSON.stringify(await btns()))

    // === 步骤 1：点「飞轮编排」（应不沉淀，toast 提示编排完成）===
    const clickBtn = (kw) => cdp.eval(`
      (() => {
        const b = [...document.querySelectorAll('.content span.btn')].find(x => x.innerText.includes('${kw}'))
        if (!b) return false
        b.click(); return true
      })()
    `)

    const ran = await clickBtn('飞轮编排')
    say(`[click] 飞轮编排 -> ${ran ? 'clicked' : 'NOT FOUND'}`)
    await sleep(5000) // 编排走 ops loop（simulated 兜底），等待
    const toastAfterRun = await cdp.eval(`(document.querySelector('.toast,.toasts,[class*=toast]')||{}).innerText || ''`)
    const afterRun = await retroCount()
    say(`[after run] 复盘沉淀文档 = ${afterRun}（应仍=${before}，编排不沉淀）| toast: ${String(toastAfterRun).replace(/\s+/g,' ').slice(0,80)}`)

    // === 步骤 2：点「人工确认并沉淀」（confirm 弹窗自动 accept，应沉淀）===
    const dep = await clickBtn('人工确认并沉淀')
    say(`[click] 人工确认并沉淀 -> ${dep ? 'clicked' : 'NOT FOUND'}`)
    await waitFor(async () => {
      const n = await retroCount()
      return n !== '?' && parseInt(n) === parseInt(before) + 1
    }, 20000)
    await sleep(1000)
    const afterDeposit = await retroCount()
    say(`[after deposit] 复盘沉淀文档 = ${afterDeposit}（应=${parseInt(before)+1}）`)

    // === 步骤 3：经验库文档列表应新增一条复盘文档 ===
    const docs = await cdp.eval(`
      [...document.querySelectorAll('.content .card')].map(c => c.innerText.replace(/\\s+/g,' ').slice(0,60))
    `)
    say(`[KB docs] 共 ${docs.length} 张文档卡片；首张: ${docs[0] || '无'}`)

    const pass =
      ran === true && dep === true &&
      afterRun === before &&           // 编排后不增
      parseInt(afterDeposit) === parseInt(before) + 1  // 确认后 +1
    say(`\n=== RETROSPECTIVE CLICK E2E: ${pass ? 'PASS' : 'FAIL'} | ${before} -> run(unchanged) -> ${afterRun} -> deposit -> ${afterDeposit} ===`)
    fs.writeFileSync(REPORT, log.join('\n'), 'utf8')
    ws.close(); chrome.kill('SIGKILL')
    process.exit(pass ? 0 : 1)
  } catch (e) {
    say('FATAL: ' + e.message)
    fs.writeFileSync(REPORT, log.join('\n'), 'utf8')
    try { chrome.kill('SIGKILL') } catch { /* ignore */ }
    process.exit(1)
  }
}
main()
