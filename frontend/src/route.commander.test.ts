/**
 * 006D-R-C1 §9 / §15 — Commander 路由静态门禁（node 环境，无 DOM，无 node 依赖）。
 * 机械校验 Commander canonical 路由决策：
 *   - 仅声明 canonical 路由 /projects/:projectId/commander；
 *   - 不存在 legacy singular /project/:id/commander；
 *   - 侧边栏指挥台导航占位符为 /projects/1/commander（非 /project/1/commander）；
 *   - 动态当前项目解析兼容 legacy /project 与 canonical /projects，且保留 legacy 驾驶舱。
 */
import { describe, it, expect } from 'vitest'
import {
  COMMANDER_CANONICAL_ROUTE,
  COMMANDER_NAV_PLACEHOLDER,
  currentProjectIdFrom,
  resolveModulePath,
} from './commanderNav'

describe('Commander canonical route + dynamic nav', () => {
  it('A/E: canonical 路由常量 = /projects/:projectId/commander', () => {
    expect(COMMANDER_CANONICAL_ROUTE).toBe('/projects/:projectId/commander')
  })

  it('D/F: 导航占位符为 /projects/1/commander（非 /project/1/commander）', () => {
    expect(COMMANDER_NAV_PLACEHOLDER).toBe('/projects/1/commander')
  })

  it('B/C: currentProjectIdFrom 动态解析（兼容 legacy /project 与 canonical /projects）', () => {
    expect(currentProjectIdFrom('/project/5')).toBe('5')
    expect(currentProjectIdFrom('/projects/7/commander')).toBe('7')
    expect(currentProjectIdFrom('/dashboard')).toBe('1')
  })

  it('B: resolveModulePath 解析占位符为真实 id，并保留 legacy /project/1 驾驶舱', () => {
    expect(resolveModulePath('/projects/1/commander', '9')).toBe('/projects/9/commander')
    expect(resolveModulePath('/project/1', '9')).toBe('/project/9')
  })
})
