import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import {
  PageTitle, Panel, Tag, useProjects, useProjectParam, useDashboard, ProjectSelect,
  useReload, Modal, notify, LoadingBlock,
} from '../components'

// extends UnknownRecord：需作为 api.suggestStrategy 的 item 入参
interface ScoreItem extends UnknownRecord {
  id: Id
  name: string
  category: string
  max_score: number
  target_score: number
  current_score: number
  strategy?: string
}

interface StrategyData {
  strategy?: string
  actions?: string[]
  evidence?: string[]
  engine?: string
  note?: string
  risk?: string
}

interface StrategyState { s: ScoreItem; data: StrategyData }

interface Dashboard { scores: ScoreItem[] }

export default function StrategyCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id: Id | undefined = pid ?? projects[0]?.id
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [result, setResult] = useState<StrategyState | null>(null)   // { s, data }
  const [busy, setBusy] = useState<Id | null>(null)

  if (!d) return <LoadingBlock />
  const strategies = d.scores.filter((s) => s.strategy)
  const weak = d.scores.filter((s) => s.current_score < s.target_score)

  const genStrategy = async (s: ScoreItem) => {
    setBusy(s.id)
    try {
      // d 已非空 ⇒ id 必然已解析（useDashboard 对未解析 id 返回 null）
      const data = (await api.suggestStrategy(id as Id, s)) as unknown as StrategyData
      setResult({ s, data })
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '生成失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const saveStrategy = async () => {
    if (!result) return
    const { s, data } = result
    const text = [data.strategy, data.actions?.length ? `执行动作：${data.actions.join('；')}` : '',
      data.evidence?.length ? `证明材料：${data.evidence.join('；')}` : ''].filter(Boolean).join('\n')
    await api.update('score', s.id, { strategy: text })
    notify('策略已写回该评分点')
    setResult(null)
    bump()
  }

  return (
    <>
      <PageTitle title="🧭 投标策略中心" sub="针对每个评分点制定响应策略，支持 AI 生成后一键写回" />
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span style={{ fontSize: 13, color: 'var(--text-2)' }}>当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span style={{ marginLeft: 'auto', fontSize: 13, color: 'var(--text-2)' }}>共 {strategies.length} 个评分点已制定策略</span>
        </div>
      </div>

      <div className="grid-3">
        {d.scores.map((s) => {
          const isWeak = s.current_score < s.target_score
          return (
            <Panel key={s.id} title={s.name} extra={<Tag tone={isWeak ? 'amber' : 'green'}>{isWeak ? '待加强' : '已达标'}</Tag>}>
              <div style={{ fontSize: 12.5, color: 'var(--text-3)', marginBottom: 6 }}>{s.category} · 满分 {s.max_score} 分 · 目标 {s.target_score} · 当前 {s.current_score}</div>
              <div style={{ fontSize: 13, color: 'var(--text-2)', lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>{s.strategy || '（尚未制定策略，建议尽快补充）'}</div>
              <div style={{ marginTop: 10 }}>
                <button className="btn ghost" style={{ padding: '5px 10px', fontSize: 12 }} disabled={busy === s.id} onClick={() => void genStrategy(s)}>
                  {busy === s.id && <span className="spin" />}{busy === s.id ? '生成中…' : '✦ AI 生成策略'}
                </button>
              </div>
            </Panel>
          )
        })}
      </div>

      {weak.length > 0 && (
        <Panel title="✦ AI 策略优化建议" style={{ marginTop: 14 }}>
          {weak.map((s) => (
            <div className="ai-card warn" key={s.id}>
              <div className="ai-h"><span className="spark">✦</span>{s.name} 存在失分风险</div>
              <div className="ai-b">当前 {s.current_score} 分，距目标 {s.target_score} 分差 {(s.target_score - s.current_score).toFixed(1)} 分，建议补充证明材料并套用历史优秀方案模板。</div>
            </div>
          ))}
        </Panel>
      )}

      {result && (
        <Modal
          title={`✦ AI 策略 · ${result.s.name}`}
          onClose={() => setResult(null)}
          width={640}
          footer={
            <>
              <span style={{ marginRight: 'auto', fontSize: 12, color: 'var(--text-3)' }}>
                引擎：{result.data.engine === 'llm' ? '真实大模型' : '规则化示例'} · {result.data.note}
              </span>
              <button className="btn ghost" onClick={() => setResult(null)}>关闭</button>
              <button className="btn" onClick={() => void saveStrategy()}>写回该评分点</button>
            </>
          }
        >
          <div style={{ fontSize: 13.5, lineHeight: 1.75, marginBottom: 14 }}>{result.data.strategy}</div>
          {result.data.actions && result.data.actions.length > 0 && (
            <>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>执行动作</div>
              <ul style={{ paddingLeft: 18, fontSize: 13, color: 'var(--text-2)', lineHeight: 1.8 }}>
                {result.data.actions.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            </>
          )}
          {result.data.evidence && result.data.evidence.length > 0 && (
            <>
              <div style={{ fontWeight: 600, fontSize: 13, margin: '12px 0 6px' }}>需准备的证明材料</div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {result.data.evidence.map((e, i) => <Tag key={i} tone="blue">{e}</Tag>)}
              </div>
            </>
          )}
          {result.data.risk && (
            <div className="ai-card red" style={{ marginTop: 14 }}>
              <div className="ai-h"><span className="spark">⚠</span>风险评估</div>
              <div className="ai-b">{result.data.risk}</div>
            </div>
          )}
        </Modal>
      )}
    </>
  )
}
