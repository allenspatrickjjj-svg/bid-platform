// 登录流程调试（CDP 驱动本机 Chrome，观察登录态/authState）。
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const CHROME = process.env.CHROME_BIN
  || 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'
const PORT = Number(process.env.E2E_CDP_PORT || 9223)
const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
const USERDIR = process.env.E2E_USERDIR
  || fs.mkdtempSync(path.join(os.tmpdir(), 'bid-e2e-'))

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function waitFor(fn, timeout = 20000, interval = 300) {
  const t0 = Date.now()
  while (Date.now() - t0 < timeout) {
    try { const v = await fn(); if (v) return v } catch {}
    await sleep(interval)
  }
  throw new Error('waitFor timeout')
}

class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map()
    ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data)
      if (m.id && this.pending.has(m.id)) {
        const { resolve, reject } = this.pending.get(m.id); this.pending.delete(m.id)
        m.error ? reject(new Error(JSON.stringify(m.error))) : resolve(m.result)
      }
    })
  }
  send(method, params = {}) {
    const id = ++this.id
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
      setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); reject(new Error('timeout ' + method)) } }, 30000)
    })
  }
  async eval(e) {
    const r = await this.send('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })
    if (r.exceptionDetails) return { __ex: JSON.stringify(r.exceptionDetails).slice(0, 400) }
    return r.result?.value
  }
}

try { fs.rmSync(USERDIR, { recursive: true, force: true }) } catch {}
fs.mkdirSync(USERDIR, { recursive: true })
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${USERDIR}`,
  '--no-first-run', '--disable-extensions', 'about:blank'], { stdio: 'ignore' })

const v = await waitFor(async () => { try { return await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json() } catch { return null } })
console.log('browser:', v.Browser)

const tgt = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json()
const ws = new WebSocket(tgt.webSocketDebuggerUrl)
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j })
const cdp = new CDP(ws)
await cdp.send('Page.enable'); await cdp.send('Runtime.enable'); await cdp.send('Network.enable')

// 捕获网络响应
const netLog = []
ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data)
  if (m.method === 'Network.responseReceived' && m.params.response.url.includes('/api/')) {
    netLog.push(`${m.params.response.status} ${m.params.response.url}`)
  }
})

await cdp.send('Page.navigate', { url: BASE + '/' })
await waitFor(async () => (await cdp.eval('document.readyState')) === 'complete')
await sleep(1500)

console.log('--- 设值前 ---')
console.log('inputs count:', await cdp.eval(`document.querySelectorAll('input').length`))
console.log('login btn:', await cdp.eval(`!!document.querySelector('button.login-btn')`))

console.log('--- 用 keyboard 方式输入（更真实）---')
await cdp.eval(`document.querySelector('input[type=text]').focus()`)
await cdp.eval(`
  (() => {
    const el = document.querySelector('input[type=text]')
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set
    setter.call(el, 'admin')
    el.dispatchEvent(new Event('input', {bubbles:true}))
    const el2 = document.querySelector('input[type=password]')
    setter.call(el2, '123456')
    el2.dispatchEvent(new Event('input', {bubbles:true}))
    return [el.value, el2.value]
  })()
`).then(r => console.log('设值结果:', JSON.stringify(r)))

await sleep(300)
console.log('读回 value:', await cdp.eval(`[document.querySelector('input[type=text]')?.value, document.querySelector('input[type=password]')?.value]`))

console.log('--- 点击登录 ---')
console.log('click result:', await cdp.eval(`(() => { const b=document.querySelector('button.login-btn'); if(!b) return 'no-btn'; b.click(); return 'clicked' })()`))

for (let i = 0; i < 10; i++) {
  await sleep(800)
  const t = ((await cdp.eval('document.body.innerText')) || '').replace(/\s+/g, ' ')
  console.log(`[t+${(i + 1) * 0.8}s] ${t.slice(0, 130)}`)
  if (!t.includes('用户名')) { console.log('→ 已离开登录页'); break }
}

console.log('--- localStorage ---')
console.log(await cdp.eval(`JSON.stringify(Object.entries(localStorage))`))
console.log('--- 网络 /api 请求 ---')
netLog.forEach((l) => console.log(' ', l))

ws.close(); chrome.kill('SIGKILL'); process.exit(0)
