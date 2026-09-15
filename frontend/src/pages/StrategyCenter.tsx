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
      <div className="panel sg-mb" >
        <div className="panel-b sg-toolbar" >
          <span className="sg-label">当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span className="sg-meta-right">共 {strategies.length} 个评分点已制定策略</span>
        </div>
      </div>

      <div className="grid-3">
        {d.scores.map((s) => {
          const isWeak = s.current_score < s.target_score
          return (
            <Panel key={s.id} title={s.name} extra={<Tag tone={isWeak ? 'amber' : 'green'}>{isWeak ? '待加强' : '已达标'}</Tag>}>
              <div className="sg-hint">{s.category} · 满分 {s.max_score} 分 · 目标 {s.target_score} · 当前 {s.current_score}</div>
              <div className="sg-pre">{s.strategy || '（尚未制定策略，建议尽快补充）'}</div>
              <div className="sg-mt10">
                <button className="btn ghost sg-btn-sm"  disabled={busy === s.id} onClick={() => void genStrategy(s)}>
                  {busy === s.id && <span className="spin" />}{busy === s.id ? '生成中…' : '✦ AI 生成策略'}
                </button>
              </div>
            </Panel>
          )
        })}
      </div>

      {weak.length > 0 && (
        <div className="sg-mt14">
          <Panel title="✦ AI 策略优化建议">
          {weak.map((s) => (
            <div className="ai-card warn" key={s.id}>
              <div className="ai-h"><span className="spark">✦</span>{s.name} 存在失分风险</div>
              <div className="ai-b">当前 {s.current_score} 分，距目标 {s.target_score} 分差 {(s.target_score - s.current_score).toFixed(1)} 分，建议补充证明材料并套用历史优秀方案模板。</div>
            </div>
          ))}
          </Panel>
        </div>
      )}

      {result && (
        <Modal
          title={`✦ AI 策略 · ${result.s.name}`}
          onClose={() => setResult(null)}
          width={640}
          footer={
            <>
              <span className="sg-note-right">
                引擎：{result.data.engine === 'llm' ? '真实大模型' : '规则化示例'} · {result.data.note}
              </span>
              <button className="btn ghost" onClick={() => setResult(null)}>关闭</button>
              <button className="btn" onClick={() => void saveStrategy()}>写回该评分点</button>
            </>
          }
        >
          <div className="sg-lead">{result.data.strategy}</div>
          {result.data.actions && result.data.actions.length > 0 && (
            <>
              <div className="sg-head">执行动作</div>
              <ul className="sg-list">
                {result.data.actions.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            </>
          )}
          {result.data.evidence && result.data.evidence.length > 0 && (
            <>
              <div className="sg-head2">需准备的证明材料</div>
              <div className="sg-chip-row">
                {result.data.evidence.map((e, i) => <Tag key={i} tone="blue">{e}</Tag>)}
              </div>
            </>
          )}
          {result.data.risk && (
            <div className="ai-card red sg-card-mt" >
              <div className="ai-h"><span className="spark">⚠</span>风险评估</div>
              <div className="ai-b">{result.data.risk}</div>
            </div>
          )}
        </Modal>
      )}
    </>
  )
}
