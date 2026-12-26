// 通用业务对象选择器（UNIFIED_PROJECT_PLATFORM_04）
//
// 设计边界：
// - 项目一律来自 projectStore，本组件**不接受**外部传入的 projectId；
// - 层级：任务（workbench task）→ 评分项（score item）。组装单暂无"按项目列列表"的 API，
//   故不提供该层，避免用占位/伪造数据凑层级；
// - 上级切换必清空下级；项目切换清空全部；
// - 全部请求带 projectId，且用 alive 标记丢弃过期响应，防止旧项目数据覆盖新状态；
// - 不支持受控外的隐式默认值：**绝不默认选中第一个**。
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api.js'

export interface BusinessSelection {
  taskId: number | null
  /** 组装单与任务平级（都直接挂项目），不是任务的子级 */
  assemblyId: number | null
  scoreItemId: number | null
}

export interface SelectorOption {
  id: number
  label: string
  hint?: string
}

/** 纯函数：某级变化后，下级必须清空（便于单测）。 */
export function cascadeReset(
  prev: BusinessSelection,
  level: 'task' | 'assembly' | 'scoreItem',
  id: number | null,
): BusinessSelection {
  if (level === 'task') {
    // 换任务 → 评分项失效；组装单不受影响（平级）
    return { ...prev, taskId: id, scoreItemId: null }
  }
  if (level === 'assembly') {
    return { ...prev, assemblyId: id }
  }
  return { ...prev, scoreItemId: id }
}

interface Props {
  projectId: number | null
  value?: BusinessSelection
  onChange?: (next: BusinessSelection) => void
  levels?: Array<'task' | 'assembly' | 'scoreItem'>
  compact?: boolean
}

export default function ProjectBusinessSelector({
  projectId,
  value,
  onChange,
  levels = ['task', 'scoreItem'],
  compact = false,
}: Props) {
  const [inner, setInner] = useState<BusinessSelection>({ taskId: null, assemblyId: null, scoreItemId: null })
  const selection = value ?? inner
  const isControlled = value !== undefined

  const [tasks, setTasks] = useState<SelectorOption[] | null>(null)
  const [items, setItems] = useState<SelectorOption[] | null>(null)
  const [assemblies, setAssemblies] = useState<SelectorOption[] | null>(null)
  const [err, setErr] = useState('')
  const reqRef = useRef(0)

  const emit = useCallback((next: BusinessSelection) => {
    if (!isControlled) setInner(next)
    onChange?.(next)
  }, [isControlled, onChange])

  // 项目切换：清空所有选择与列表
  useEffect(() => {
    setTasks(null); setItems(null); setAssemblies(null); setErr('')
    if (!isControlled) setInner({ taskId: null, assemblyId: null, scoreItemId: null })
    onChange?.({ taskId: null, assemblyId: null, scoreItemId: null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  // 任务列表
  useEffect(() => {
    if (!projectId || !levels.includes('task')) { setTasks([]); return }
    const my = ++reqRef.current
    setTasks(null); setErr('')
    api.workbenchTasks(projectId)
      .then((rows: unknown) => {
        if (my !== reqRef.current) return   // 过期响应丢弃
        const arr = Array.isArray(rows) ? rows : ((rows as any)?.items || [])
        setTasks(arr.map((t: any) => ({
          id: Number(t.id ?? t.task_id),
          label: t.title || `任务 #${t.id ?? t.task_id}`,
          hint: t.status,
        })))
      })
      .catch((e: unknown) => { if (my === reqRef.current) setErr(e instanceof Error ? e.message : '任务加载失败') })
  }, [projectId, levels])


  // 组装单列表（与任务平级，按项目加载；不受任务影响）
  useEffect(() => {
    if (!projectId || !levels.includes('assembly')) { setAssemblies([]); return }
    const my = ++reqRef.current
    setAssemblies(null)
    api.projectAssemblies(projectId)
      .then((d: any) => {
        if (my !== reqRef.current) return
        const arr = Array.isArray(d?.items) ? d.items : []
        setAssemblies(arr.map((a: any) => ({ id: Number(a.id), label: a.name || `组装单 #${a.id}`, hint: a.created_at })))
      })
      .catch(() => { if (my === reqRef.current) setAssemblies([]) })
  }, [projectId, levels])

  // 评分项列表（依赖已选任务；无任务则不请求）
  useEffect(() => {
    if (!projectId || !levels.includes('scoreItem') || !selection.taskId) { setItems([]); return }
    const my = ++reqRef.current
    setItems(null)
    api.qualityProject(projectId)
      .then((rows: unknown) => {
        if (my !== reqRef.current) return
        const arr = Array.isArray(rows) ? rows : ((rows as any)?.items || [])
        setItems(arr.map((i: any) => ({
          id: Number(i.item_id ?? i.id),
          label: i.title || i.name || `评分项 #${i.item_id ?? i.id}`,
          hint: i.status,
        })))
      })
      .catch(() => { if (my === reqRef.current) setItems([]) })
  }, [projectId, selection.taskId, levels])

  const taskOptions = useMemo(() => tasks ?? [], [tasks])
  const itemOptions = useMemo(() => items ?? [], [items])
  const assemblyOptions = useMemo(() => assemblies ?? [], [assemblies])

  if (!projectId) {
    return <div style={{ fontSize: 13, color: 'var(--muted)' }}>未选择项目，无法选择业务对象。</div>
  }

  if (err) {
    return (
      <div style={{ fontSize: 13, color: 'var(--danger,#d9534f)' }}>
        {err}　<button className="btn" onClick={() => setErr('')}>重试</button>
      </div>
    )
  }

  const box: React.CSSProperties = {
    padding: '5px 10px', border: '1px solid var(--border)', borderRadius: 8,
    background: 'var(--panel-2)', color: 'var(--text)', fontSize: 13, maxWidth: 280,
  }

  return (
    <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: compact ? 0 : 10 }}>
      {levels.includes('task') && (
        <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12, color: 'var(--muted)' }}>
          任务
          {tasks === null ? (
            <span className="spin dark" style={{ width: 14, height: 14 }} />
          ) : taskOptions.length === 0 ? (
            <span style={{ ...box, color: 'var(--muted)' }}>本项目暂无任务</span>
          ) : (
            <select
              style={box}
              value={selection.taskId ?? ''}
              onChange={(e) => emit(cascadeReset(selection, 'task', e.target.value ? Number(e.target.value) : null))}
            >
              <option value="">请选择任务</option>
              {taskOptions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          )}
        </label>
      )}


      {levels.includes('assembly') && (
        <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12, color: 'var(--muted)' }}>
          组装单
          {assemblies === null ? (
            <span className="spin dark" style={{ width: 14, height: 14 }} />
          ) : assemblyOptions.length === 0 ? (
            <span style={{ ...box, color: 'var(--muted)' }}>本项目暂无组装单</span>
          ) : (
            <select
              style={box}
              value={selection.assemblyId ?? ''}
              onChange={(e) => emit(cascadeReset(selection, 'assembly', e.target.value ? Number(e.target.value) : null))}
            >
              <option value="">请选择组装单</option>
              {assemblyOptions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          )}
        </label>
      )}

      {levels.includes('scoreItem') && (
        <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12, color: 'var(--muted)' }}>
          评分项
          {!selection.taskId ? (
            <span style={{ ...box, color: 'var(--muted)' }}>请先选择任务</span>
          ) : items === null ? (
            <span className="spin dark" style={{ width: 14, height: 14 }} />
          ) : itemOptions.length === 0 ? (
            <span style={{ ...box, color: 'var(--muted)' }}>该任务暂无评分项</span>
          ) : (
            <select
              style={box}
              value={selection.scoreItemId ?? ''}
              onChange={(e) => emit(cascadeReset(selection, 'scoreItem', e.target.value ? Number(e.target.value) : null))}
            >
              <option value="">请选择评分项</option>
              {itemOptions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          )}
        </label>
      )}
    </div>
  )
}
