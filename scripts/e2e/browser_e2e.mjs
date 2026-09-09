// 真实浏览器 E2E：用 CDP 驱动本机 Chrome，登录后逐页验证真实渲染。
// 运行前先在 frontend/ 起 `npm run dev`（默认 5173），或用 E2E_BASE_URL 指向 compose 的 8000。
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

// 所有机器相关项均可由环境变量覆盖；Chrome 画像与报告默认落系统临时目录。
const CHROME = process.env.CHROME_BIN
  || 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'
const PORT = Number(process.env.E2E_CDP_PORT || 9877)
const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
const USERDIR = process.env.E2E_USERDIR
  || fs.mkdtempSync(path.join(os.tmpdir(), 'bid-e2e-'))
const REPORT = process.env.E2E_REPORT
  || path.join(os.tmpdir(), 'browser_e2e_report.txt')

const ROUTES = [
  ['/', '首页总指挥台'],
  ['/enterprises', '投标企业中心'],
  ['/bid-projects', '作战项目'],
  ['/tenders', '招标作战中心'],
  ['/score-cards', '评分拆解中心'],
  ['/tender-strategies', '投标策略'],
  ['/solution-workspace', '方案工作台'],
  ['/ai-tasks', 'AI 任务确收'],
  ['/retrospective', '飞轮复盘回流'],
  ['/observability', '可观测性'],
  ['/results', '项目结果中心'],
  ['/knowledge', '产品/指标知识库'],
]

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function waitFor(fn, timeout = 20000, interval = 300) {
  const t0 = Date.now()
  while (Date.now() - t0 < timeout) {
    try {
      const v = await fn()
      if (v) return v
    } catch { /* ignore */ }
    await sleep(interval)
  }
  throw new Error('waitFor timeout')
}

class CDP {
  constructor(ws) {
    this.ws = ws
    this.id = 0
    this.pending = new Map()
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
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id)
          reject(new Error(`CDP timeout: ${method}`))
        }
      }, 30000)
    })
  }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', {
      expression: expr, returnByValue: true, awaitPromise: true,
    })
    if (r.exceptionDetails) throw new Error('eval error: ' + JSON.stringify(r.exceptionDetails))
    return r.result?.value
  }
}

async function main() {
  // 清理旧 profile
  try { fs.rmSync(USERDIR, { recursive: true, force: true }) } catch { /* ignore */ }
  fs.mkdirSync(USERDIR, { recursive: true })

  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox',
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${USERDIR}`,
    '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--mute-audio',
    'about:blank',
  ], { stdio: 'ignore', detached: false })

  const cleanup = () => { try { chrome.kill('SIGKILL') } catch { /* ignore */ } }
  process.on('exit', cleanup)

  const log = []
  const say = (s) => { console.log(s); log.push(s) }

  try {
    // 等待调试端口
    const version = await waitFor(async () => {
      try {
        const r = await fetch(`http://127.0.0.1:${PORT}/json/version`)
        return await r.json()
      } catch { return null }
    })
    say(`[browser] ${version.Browser} ✅`)

    // 新建标签页
    const tgt = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json()
    const ws = new WebSocket(tgt.webSocketDebuggerUrl)
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
    const cdp = new CDP(ws)
    await cdp.send('Page.enable')
    await cdp.send('Runtime.enable')
    await cdp.send('Network.enable')

    const goto = async (url) => {
      await cdp.send('Page.navigate', { url })
      await waitFor(async () => (await cdp.eval('document.readyState')) === 'complete', 20000)
      await sleep(1500) // React 渲染 + API 拉取
    }
    const text = async () => (await cdp.eval('document.body.innerText')) || ''
    // 只取主内容区（排除侧边栏），确认页面真实加载数据而非空壳
    const content = async () =>
      (await cdp.eval(
        `(document.querySelector('.content')||document.body).innerText`
      )) || ''

    // 1) 登录页真实渲染
    await goto(BASE + '/')
    let t = await text()
    const loginOK = t.includes('用户名') && t.includes('密码')
    say(`[login page] render=${loginOK ? 'OK' : 'FAIL'} | ${t.replace(/\s+/g, ' ').slice(0, 120)}`)
    if (!loginOK) throw new Error('登录页未正确渲染')

    // 2) 真实登录（React 受控组件：用原生 setter + input 事件）
    await cdp.eval(`
      (() => {
        const setV = (el, v) => {
          const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement
          Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, v)
          el.dispatchEvent(new Event('input', { bubbles: true }))
        }
        const u = document.querySelector('input[type=text]')
        const p = document.querySelector('input[type=password]')
        setV(u, 'admin'); setV(p, '123456')
        return !!u && !!p
      })()
    `)
    await sleep(400)
    await cdp.eval(`document.querySelector('button.login-btn').click()`)
    await sleep(2500)

    t = await text()
    const loggedIn = !t.includes('用户名') || t.includes('指挥台') || t.includes('总指挥')
    say(`[login action] loggedIn=${loggedIn ? 'OK' : 'FAIL'} | ${t.replace(/\s+/g, ' ').slice(0, 160)}`)
    if (!loggedIn) throw new Error('登录失败，未进入主界面')

    // 3) 逐页真实渲染验证
    say('\n=== 逐页真实渲染 ===')
    const results = []
    for (const [route, label] of ROUTES) {
      await goto(BASE + route)
      const flat = (await content()).replace(/\s+/g, ' ')
      // 健康判据：主内容区有实质数据 + 无致命错误标记
      const errMark = /Application error|Unexpected|SyntaxError|is not defined|读取失败/.test(flat)
      const stuck = flat.trim().length < 40
      const loading = flat.includes('加载中…') && flat.trim().length < 80
      const ok = !errMark && !stuck && !loading
      results.push({ route, label, len: flat.length, ok })
      say(`  ${ok ? '✅' : '❌'} ${route.padEnd(22)} ${label.padEnd(11)} c=${String(flat.length).padStart(4)} | ${flat.slice(0, 100)}`)
    }

    // 4) 可观测性页深度校验（本轮新增页，需看到真实数据）
    await goto(BASE + '/observability')
    const obs = (await content()).replace(/\s+/g, ' ')
    const obsOK = obs.includes('调用总数') && obs.includes('成本') && obs.includes('Trace')
    say(`\n[observability] 内容区 KPI/表格 render=${obsOK ? 'OK' : 'FAIL'}`)
    say(`  content: ${obs.slice(0, 420)}`)

    // 5) 跨租户：localStorage 中无 token 时应回落到登录页
    await cdp.eval(`localStorage.clear()`)
    await goto(BASE + '/observability')
    const after = (await text()).replace(/\s+/g, ' ')
    const guardOK = after.includes('用户名') && after.includes('密码')
    say(`[auth guard] 清 token 后受保护页回落登录页=${guardOK ? 'OK' : 'FAIL'} | ${after.slice(0, 80)}`)

    const pass = results.filter((r) => r.ok).length
    say(`\n=== SUMMARY: ${pass}/${results.length} 页面真实渲染通过 | observability=${obsOK ? 'OK' : 'FAIL'} | guard=${guardOK ? 'OK' : 'FAIL'} ===`)

    fs.writeFileSync(REPORT, log.join('\n'), 'utf8')
    ws.close()
    chrome.kill('SIGKILL')
    process.exit(pass === results.length && obsOK && guardOK ? 0 : 1)
  } catch (e) {
    say('FATAL: ' + e.message)
    fs.writeFileSync(REPORT, log.join('\n'), 'utf8')
    try { chrome.kill('SIGKILL') } catch { /* ignore */ }
    process.exit(1)
  }
}

main()
