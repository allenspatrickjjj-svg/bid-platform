import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import {
  PageTitle, Panel, Tag, useProjects, useDashboard, ProjectSelect,
  useReload, Modal, notify, LoadingBlock,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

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
  execution_id?: string
  request_id?: string
  review_state?: string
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
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const id: Id | undefined = pid ?? undefined
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [result, setResult] = useState<StrategyState | null>(null)   // { s, data }
  const [busy, setBusy] = useState<Id | null>(null)
  const [reviewState, setReviewState] = useState<string>('WAITING_HUMAN')
  const [acting, setActing] = useState(false)
  const [appliedInfo, setAppliedInfo] = useState<{ version?: number } | null>(null)

  if (!d) return <LoadingBlock />
  const strategies = d.scores.filter((s) => s.strategy)
  const weak = d.scores.filter((s) => s.current_score < s.target_score)

  const genStrategy = async (s: ScoreItem) => {
    setBusy(s.id)
    try {
      // d 已非空 ⇒ id 必然已解析（useDashboard 对未解析 id 返回 null）
      const data = (await api.suggestStrategy(id as Id, s)) as unknown as StrategyData
      setResult({ s, data })
      setReviewState(data.review_state || 'WAITING_HUMAN')
      setAppliedInfo(null)
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '生成失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const errText = (e: unknown, fallback: string) => {
    const code = (e as { errorCode?: string })?.errorCode
    if (code === 'ALREADY_APPLIED') return '该策略已应用过，无需重复应用'
    if (code === 'VERSION_CONFLICT') return '评分点内容已被他人更新，请重新生成后再应用（不会覆盖他人修改）'
    if (code === 'APPLY_NOT_SUPPORTED') return '该生成结果没有可信目标，无法应用，请重新生成'
    if (code === 'INVALID_STATE') return '当前状态不允许应用，请先审核通过'
    return (e instanceof Error ? e.message : '') || fallback
  }

  const approveStrategy = async () => {
    const execId = result?.data.execution_id || result?.data.request_id
    if (!execId) { notify('缺少执行标识，请重新生成', 'err'); return }
    setActing(true)
    try {
      await api.approveReview(String(execId), {})
      setReviewState('APPROVED')
      notify('审核通过，可应用到评分点')
    } catch (e: unknown) {
      notify(errText(e, '审核失败'), 'err')
    } finally {
      setActing(false)
    }
  }

  const applyStrategy = async () => {
    const execId = result?.data.execution_id || result?.data.request_id
    if (!execId) { notify('缺少执行标识，请重新生成', 'err'); return }
    setActing(true)
    try {
      const res = (await api.applyReview(String(execId))) as { review_state?: string; target?: { version?: number } }
      setReviewState(res?.review_state || 'APPLIED')
      setAppliedInfo({ version: res?.target?.version })
      notify('已应用到该评分点')
      bump()
    } catch (e: unknown) {
      notify(errText(e, '应用失败'), 'err')
    } finally {
      setActing(false)
    }
  }

  if (!pid) {
    return (
      <Panel title="请选择项目">
        <div className="sg-need-project">
          未选择当前项目。请在顶部「当前项目」中选择，或从「作战项目」进入。
        </div>
      </Panel>
    )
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
              <Tag tone={reviewState === 'APPLIED' ? 'green' : reviewState === 'APPROVED' ? 'blue' : 'amber'}>
                {reviewState === 'APPLIED' ? '已应用' : reviewState === 'APPROVED' ? '已审核' : '待审核'}
              </Tag>
              <button className="btn ghost" onClick={() => setResult(null)}>关闭</button>
              {reviewState === 'WAITING_HUMAN' && (
                <button className="btn" disabled={acting} onClick={() => void approveStrategy()}>
                  {acting ? '处理中…' : '审核通过'}
                </button>
              )}
              {reviewState === 'APPROVED' && (
                <button className="btn" disabled={acting} onClick={() => void applyStrategy()}>
                  {acting ? '应用中…' : '应用到评分点'}
                </button>
              )}
            </>
          }
        >
          {appliedInfo && (
            <div className="sg-hint sg-mb">
              已写入评分点「{result.s.name}」，业务版本 v{appliedInfo.version ?? '-'}
            </div>
          )}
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
