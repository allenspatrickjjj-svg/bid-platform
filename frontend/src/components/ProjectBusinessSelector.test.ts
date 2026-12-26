import { describe, expect, it } from 'vitest'
import { cascadeReset, type BusinessSelection } from './ProjectBusinessSelector'

const sel = (taskId: number | null, assemblyId: number | null, scoreItemId: number | null): BusinessSelection =>
  ({ taskId, assemblyId, scoreItemId })

// 级联规则基于真实数据模型：任务与组装单**平级**（都挂项目），评分项挂任务。
describe('cascadeReset', () => {
  it('切换任务：清空评分项，但不动组装单', () => {
    expect(cascadeReset(sel(1, 8, 99), 'task', 2)).toEqual(sel(2, 8, null))
  })

  it('清空任务：只清任务与评分项', () => {
    expect(cascadeReset(sel(1, 8, 99), 'task', null)).toEqual(sel(null, 8, null))
  })

  it('切换组装单：不影响任务与评分项（平级关系）', () => {
    expect(cascadeReset(sel(5, 8, 7), 'assembly', 9)).toEqual(sel(5, 9, 7))
  })

  it('清空组装单：只清该层', () => {
    expect(cascadeReset(sel(5, 8, 7), 'assembly', null)).toEqual(sel(5, null, 7))
  })

  it('选择/清空评分项：不动其它层', () => {
    expect(cascadeReset(sel(5, 8, null), 'scoreItem', 7)).toEqual(sel(5, 8, 7))
    expect(cascadeReset(sel(5, 8, 7), 'scoreItem', null)).toEqual(sel(5, 8, null))
  })
})
