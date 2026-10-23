// V1.0-42 — legacy 集合写路径错误面收敛（canonical 靶 409 → 用户可见指引）。
// 覆盖：writeErrors 纯函数行为、api.js 错误对象契约、四个 legacy 集合页的
// save/del/import 写路径 try/catch + notify('err') 收敛。
import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import {
  CANONICAL_PROJECT_GATE,
  isCanonicalProjectGate,
  writeFailureMessage,
} from '../src/writeErrors'

import CostCenterSrc from '../src/pages/CostCenter.tsx?raw'
import SourcingCenterSrc from '../src/pages/SourcingCenter.tsx?raw'
import SchemeCenterSrc from '../src/pages/SchemeCenter.tsx?raw'
import ProjectDashboardSrc from '../src/pages/ProjectDashboard.tsx?raw'
import apiSrc from '../src/api.js?raw'

import CostCenter from '../src/pages/CostCenter'
import SourcingCenter from '../src/pages/SourcingCenter'
import SchemeCenter from '../src/pages/SchemeCenter'

// SSR 下无 Router 上下文：useProjectParam 依赖 useSearchParams，需桩掉
vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useParams: () => ({ id: '1' }),
    useSearchParams: () => [new URLSearchParams()],
  }
})

const COST = CostCenterSrc as unknown as string
const SOURCING = SourcingCenterSrc as unknown as string
const SCHEME = SchemeCenterSrc as unknown as string
const DASHBOARD = ProjectDashboardSrc as unknown as string

function gateError() {
  const e = new Error('请求失败: 409 — 项目 7 是 canonical BizProject，legacy 集合不可作为其子键')
  ;(e as Error & { status?: number; errorCode?: string }).status = 409
  ;(e as Error & { errorCode?: string }).errorCode = CANONICAL_PROJECT_GATE
  return e
}

describe('writeErrors 纯函数', () => {
  it('canonical 闸错误（errorCode）被识别', () => {
    expect(isCanonicalProjectGate(gateError())).toBe(true)
  })

  it('canonical 闸错误兜底识别：409 + detail 文案（无 errorCode）', () => {
    const e = new Error('请求失败: 409 — 项目 7 是 canonical BizProject，legacy 集合不可作为其子键')
    ;(e as Error & { status?: number }).status = 409
    expect(isCanonicalProjectGate(e)).toBe(true)
  })

  it('普通 400 错误不误判为 canonical 闸', () => {
    const e = new Error('请求失败: 400 — name 不能为空')
    ;(e as Error & { status?: number }).status = 400
    expect(isCanonicalProjectGate(e)).toBe(false)
  })

  it('非 Error 抛出值不误判', () => {
    expect(isCanonicalProjectGate('boom')).toBe(false)
    expect(isCanonicalProjectGate(null)).toBe(false)
  })

  it('canonical 闸失败文案带「作战项目」页指引', () => {
    const msg = writeFailureMessage('新增产品', gateError())
    expect(msg).toContain('新增产品失败')
    expect(msg).toContain('canonical BizProject')
    expect(msg).toContain('「作战项目」页')
  })

  it('普通失败文案透传服务端 detail、不附加指引', () => {
    const e = new Error('请求失败: 400 — name 不能为空')
    expect(writeFailureMessage('删除产品', e)).toBe('删除产品失败：请求失败: 400 — name 不能为空')
  })

  it('非 Error 抛出值也可格式化', () => {
    expect(writeFailureMessage('导入产品', '网络中断')).toBe('导入产品失败：网络中断')
  })
})

describe('api.js 错误对象契约（源码级）', () => {
  it('request() 非 2xx 时抛出对象携带 status 与 errorCode', () => {
    const API = apiSrc as unknown as string
    expect(API).toContain('err.status = res.status')
    expect(API).toContain('if (errorCode) err.errorCode = errorCode')
  })
})

describe('CostCenter 写路径错误面', () => {
  it('引入共享写错误模块', () => {
    expect(COST).toContain("import { writeFailureMessage } from '../writeErrors'")
  })

  it('save/del/import 三处写路径均 try/catch + err 提示', () => {
    expect(COST).toContain("notify(writeFailureMessage(editing === 'new' ? '新增产品' : '更新产品', e), 'err')")
    expect(COST).toContain("notify(writeFailureMessage('删除产品', e), 'err')")
    expect(COST).toContain("notify(writeFailureMessage('导入产品', e), 'err')")
  })

  it('失败不关弹窗：setEditing(null) 仅存在于 try 成功分支', () => {
    const saveBlock = COST.slice(COST.indexOf('const save = async'), COST.indexOf('const del = async'))
    expect(saveBlock).toContain('try {')
    const tryStart = saveBlock.indexOf('try {')
    const catchStart = saveBlock.indexOf('} catch')
    expect(saveBlock.indexOf('setEditing(null)')).toBeGreaterThan(tryStart)
    expect(saveBlock.indexOf('setEditing(null)')).toBeLessThan(catchStart)
  })

  it('SSR：无数据时走加载态（模块可加载）', () => {
    const html = renderToStaticMarkup(<CostCenter />)
    expect(html).toContain('加载中')
  })
})

describe('SourcingCenter 写路径错误面', () => {
  it('引入共享写错误模块', () => {
    expect(SOURCING).toContain("import { writeFailureMessage } from '../writeErrors'")
  })

  it('saveSpec/delSpec/cycleSourcing 三处写路径均 err 提示', () => {
    expect(SOURCING).toContain("notify(writeFailureMessage(editing.spec ? '更新指标' : '新增指标', e), 'err')")
    expect(SOURCING).toContain("notify(writeFailureMessage('删除指标', e), 'err')")
    expect(SOURCING).toContain("notify(writeFailureMessage(`切换「${p.name}」寻源状态`, e), 'err')")
  })

  it('SSR：无数据时走加载态（模块可加载）', () => {
    const html = renderToStaticMarkup(<SourcingCenter />)
    expect(html).toContain('加载中')
  })
})

describe('SchemeCenter 写路径错误面', () => {
  it('引入共享写错误模块', () => {
    expect(SCHEME).toContain("import { writeFailureMessage } from '../writeErrors'")
  })

  it('save/del/setProgress + 弹窗标记完成均 err 提示', () => {
    expect(SCHEME).toContain("notify(writeFailureMessage(editing === 'new' ? '新增方案模块' : '更新方案模块', e), 'err')")
    expect(SCHEME).toContain("notify(writeFailureMessage('删除方案模块', e), 'err')")
    expect(SCHEME).toContain("notify(writeFailureMessage(`更新「${s.name}」进度`, e), 'err')")
    expect(SCHEME).toContain("notify(writeFailureMessage(`标记「${rw.module.name}」完成`, e), 'err')")
  })

  it('SSR：无数据时走加载态（模块可加载）', () => {
    const html = renderToStaticMarkup(<SchemeCenter />)
    expect(html).toContain('加载中')
  })
})

describe('ProjectDashboard 写路径错误面', () => {
  it('引入共享写错误模块', () => {
    expect(DASHBOARD).toContain("import { writeFailureMessage } from '../writeErrors'")
  })

  it('六个写路径（项目/阶段/任务×3/结果）均 err 提示', () => {
    expect(DASHBOARD).toContain("notify(writeFailureMessage('保存项目信息', e), 'err')")
    expect(DASHBOARD).toContain("notify(writeFailureMessage('推进项目阶段', e), 'err')")
    expect(DASHBOARD).toContain("notify(writeFailureMessage(taskEditing === 'new' ? '新增任务' : '更新任务', e), 'err')")
    expect(DASHBOARD).toContain("notify(writeFailureMessage(`切换「${t.name}」任务状态`, e), 'err')")
    expect(DASHBOARD).toContain("notify(writeFailureMessage('删除任务', e), 'err')")
    expect(DASHBOARD).toContain("notify(writeFailureMessage('录入开标结果', e), 'err')")
  })

  it('canonical 项目仍走身份视图早返回（不落入 legacy 写路径）', () => {
    expect(DASHBOARD).toContain("if (canonicalSource === 'canonical:biz_projects') {")
  })
})
