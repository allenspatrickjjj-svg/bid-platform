// V1.0-28 复盘页点击级 E2E：验证 V1.0-27「编排自动挂接方案 → 真实评审/仿真产物」
// 在真实浏览器 UI 上落地（API 通 ≠ UI 点击通，守住禁止假成功）。
//
// 链路：登录 → /retrospective → 记录「复盘沉淀文档」baseline →
//   在【MCP 演示招标】(名下有方案) 行点「▶ 飞轮编排」
//     → 高频轮询捕获 toast（toast 2.6s 自动消失，不能 sleep 后再读）
//     → 断言 toast 含「评审#<数字> · 模拟#<数字> · 未沉淀知识」且计数不变（Knowledge Gate）
//   → 点「✓ 人工确认并沉淀」（自动 accept window.confirm）
//     → 断言计数 +1、toast「复盘已沉淀到投标经验库（文档 #N）」
//   → 经验库文档列表出现来源 flywheel-retrospective 的复盘文档。
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const CHROME = process.env.CHROME_BIN
  || 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'
const PORT = Number(process.env.E2E_CDP_PORT || 9879)   // 避开 Windows 保留段（9176-9275 等）
const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
const USERDIR = process.env.E2E_USERDIR
  || fs.mkdtempSync(path.join(os.tmpdir(), 'bid-e2e-'))
const REPORT = process.env.E2E_REPORT
  || path.join(os.tmpdir(), 'retro_chain_report.txt')
const TARGET_ROW_KW = 'MCP 演示招标'      // 该招标名下有方案 1/2，编排应产出真实 review/sim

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
  const checks = []   // {name, pass, detail}
  const check = (name, pass, detail) => { checks.push({ name, pass: !!pass, detail }); say(`[${pass ? 'PASS' : 'FAIL'}] ${name} :: ${detail}`) }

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
    const retroCount = async () =>
      (await content()).match(/复盘沉淀文档\s*(\d+)/)?.[1] ?? '?'
    // 高频读取 toast（toast 2.6s 自动消失）；返回命中关键字的首条非空文本
    const captureToast = async (kw, timeout = 22000) => {
      const t0 = Date.now()
      while (Date.now() - t0 < timeout) {
        const txt = await cdp.eval(`(document.querySelector('.toast')||{}).innerText || ''`)
        const t = String(txt).replace(/\s+/g, ' ').trim()
        if (t && (!kw || t.includes(kw))) return t
        await sleep(220)
      }
      return ''
    }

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
    const before = await retroCount()
    say(`[baseline] 复盘沉淀文档 = ${before}`)

    // 列出各行招标 + 按钮，确认目标行存在
    const rows = await cdp.eval(`
      [...document.querySelectorAll('.content table tbody tr')].map((tr) => ({
        title: (tr.querySelector('td div')||{}).innerText || '',
        btns: [...tr.querySelectorAll('span.btn')].map(b => b.innerText.trim())
      }))
    `)
    say('[rows] ' + JSON.stringify(rows))

    // 在目标招标行点「飞轮编排」
    const clickRowBtn = (rowKw, btnKw) => cdp.eval(`
      (() => {
        const tr = [...document.querySelectorAll('.content table tbody tr')]
          .find(r => r.innerText.includes('${rowKw}'))
        if (!tr) return 'ROW_NOT_FOUND'
        const b = [...tr.querySelectorAll('span.btn')].find(x => x.innerText.includes('${btnKw}'))
        if (!b) return 'BTN_NOT_FOUND'
        b.click(); return 'CLICKED'
      })()
    `)

    // === 步骤 1：飞轮编排（目标行有方案 → 应产出 评审#N · 模拟#N）===
    const ran = await clickRowBtn(TARGET_ROW_KW, '飞轮编排')
    say(`[click] 飞轮编排(${TARGET_ROW_KW}) -> ${ran}`)
    const runToast = await captureToast('飞轮编排完成')   // 等编排接口返回后 toast 出现
    say(`[run toast] ${runToast || '(未捕获)'}`)
    await sleep(400)
    const afterRun = await retroCount()
    say(`[after run] 复盘沉淀文档 = ${afterRun}（应仍=${before}，编排不沉淀）`)

    const mReview = runToast.match(/评审#(\d+)/)
    const mSim = runToast.match(/模拟#(\d+)/)
    check('编排 toast 出现真实评审编号', !!mReview, runToast ? `评审#${mReview ? mReview[1] : '?'} <- "${runToast.slice(0,60)}"` : 'toast 未捕获')
    check('编排 toast 出现真实仿真编号', !!mSim, runToast ? `模拟#${mSim ? mSim[1] : '?'} <- "${runToast.slice(0,60)}"` : 'toast 未捕获')
    check('编排 toast 明示未沉淀（Gate 文案）', runToast.includes('未沉淀知识'), runToast.includes('未沉淀知识') ? '含「未沉淀知识」' : '缺 Gate 文案')
    check('编排后计数不变（Knowledge Gate）', afterRun !== '?' && afterRun === before, `${before} -> ${afterRun}`)

    // === 步骤 2：人工确认并沉淀（confirm 自动 accept）===
    const dep = await clickRowBtn(TARGET_ROW_KW, '人工确认并沉淀')
    say(`[click] 人工确认并沉淀(${TARGET_ROW_KW}) -> ${dep}`)
    const depToast = await captureToast('复盘已沉淀')
    say(`[deposit toast] ${depToast || '(未捕获)'}`)
    await waitFor(async () => {
      const n = await retroCount()
      return n !== '?' && parseInt(n) === parseInt(before) + 1
    }, 20000)
    await sleep(800)
    const afterDeposit = await retroCount()
    say(`[after deposit] 复盘沉淀文档 = ${afterDeposit}（应=${parseInt(before) + 1}）`)

    const mDoc = depToast.match(/文档\s*#([\d,]+)/)
    check('沉淀 toast 出现文档编号', !!mDoc, mDoc ? `文档 #${mDoc[1]}` : (depToast || 'toast 未捕获'))
    check('确认后计数 +1', parseInt(afterDeposit) === parseInt(before) + 1, `${before} -> ${afterDeposit}`)

    // === 步骤 3：经验库文档列表应含 flywheel-retrospective 来源 ===
    const docs = await cdp.eval(`
      [...document.querySelectorAll('.content .card')].map(c => c.innerText.replace(/\\s+/g,' ').trim())
    `)
    const retroDoc = docs.find((d) => d.includes('flywheel-retrospective'))
    say(`[KB docs] 共 ${docs.length} 张；含 flywheel-retrospective: ${retroDoc ? '是' : '否'}`)
    if (retroDoc) say(`  └─ ${retroDoc.slice(0, 80)}`)
    check('经验库出现复盘沉淀文档(flywheel-retrospective)', !!retroDoc, retroDoc ? retroDoc.slice(0, 60) : '未找到')

    const allPass = checks.every((c) => c.pass) && ran === 'CLICKED' && dep === 'CLICKED'
    say('')
    say('=== 判定明细 ===')
    for (const c of checks) say(`  ${c.pass ? '✓' : '✗'} ${c.name} — ${c.detail}`)
    say(`\n=== RETRO CHAIN CLICK E2E (V1.0-28): ${allPass ? 'PASS' : 'FAIL'} | baseline=${before} -> run(unchanged, 评审#${mReview?mReview[1]:'?'} 模拟#${mSim?mSim[1]:'?'}) -> deposit=${afterDeposit} ===`)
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
