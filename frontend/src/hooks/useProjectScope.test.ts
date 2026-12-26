import { describe, expect, it } from 'vitest'
import { resolveScope } from './useProjectScope'

// 作用域解析是「项目切换不串数据」的第一道闸门：任何回退到"第一个项目"的行为都必须失败。
describe('resolveScope', () => {
  it('路由 id 优先于 store', () => {
    expect(resolveScope(7, 3)).toEqual({ projectId: 7, source: 'route' })
  })

  it('路由缺失时用 store', () => {
    expect(resolveScope(undefined, 3)).toEqual({ projectId: 3, source: 'store' })
  })

  it('两者都缺失时返回 none（绝不猜测项目）', () => {
    expect(resolveScope(undefined, null)).toEqual({ projectId: null, source: 'none' })
  })

  it('非法路由 id（0 / NaN / undefined）不被采纳', () => {
    expect(resolveScope(0, 5)).toEqual({ projectId: 5, source: 'store' })
    expect(resolveScope(Number.NaN, 5)).toEqual({ projectId: 5, source: 'store' })
    expect(resolveScope(0, null)).toEqual({ projectId: null, source: 'none' })
  })

  it('负数与浮点被规范化拒绝', () => {
    expect(resolveScope(-2, 9)).toEqual({ projectId: 9, source: 'store' })
    expect(resolveScope(3.9, null)).toEqual({ projectId: null, source: 'none' })
  })
})
