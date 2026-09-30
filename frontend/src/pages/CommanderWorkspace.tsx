/**
 * 006D-R — Project Commander Workspace（前端只读作战投影，消费 sealed 006C API）。
 *
 * 铁律（前端侧）：
 * - 仅消费 3 个 project-scoped 端点（GET situation / GET actions / POST advisory-runs）。
 * - 不构成任何前端权威：不判定 tenant / RBAC / readiness / score；状态语义（AVAILABLE/
 *   EMPTY/DEGRADED/UNAVAILABLE）原样透传，DEGRADED 标注「源未接线」绝不翻写为 ready。
 * - 无通用命令执行（无 /commands/{id}/execute）；唯一经 advisory-runs 可提交的是
 *   advisory.reanalyze.v1（CMD-04），且为 request-only + human-gated。
 * - 不直连 Provider / WorkBuddy，不新建第二 AI 权威。
 * - 不伪造：AI 进度 / 在线状态 / Token 成本 / 最终分数。提交后仅展示服务端返回的只读证据。
 * - 归档 / 只读项目（readOnly）不开放建议提交。
 */
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api.js'
import { Panel, PageTitle, Tag, LoadingBlock, EmptyBlock, notify } from '../components.jsx'
import {
  buildSituationView,
  buildAttentionView,
  buildNextActionsView,
  buildAdvisoryPayload,
  ADVISORY_COMMAND_ID,
  COMMANDER_API_COUNT,
  COMMANDER_FORBIDDEN_CLIENT_KEYS,
  type SituationResponse,
  type ActionsResponse,
  type AdvisoryResponse,
  type AdvisoryExecutionMode,
} from '../commanderContract'

function toneOf(state: 'available' | 'partial' | 'unavailable'): 'ok' | 'warn' | 'error' {
  if (state === 'available') return 'ok'
  if (state === 'partial') return 'warn'
  return 'error'
}

export default function CommanderWorkspace({ readOnly = false }: { readOnly?: boolean }) {
  const { projectId } = useParams()

  const [situation, setSituation] = useState<SituationResponse | null>(null)
  const [actions, setActions] = useState<ActionsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // advisory 表单与结果（仅经 advisory-runs；request-only + human-gated）
  const [executionMode, setExecutionMode] = useState<AdvisoryExecutionMode>('WORKBUDDY')
  const [instruction, setInstruction] = useState('')
  const [idempotencyKey, setIdempotencyKey] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [advisoryResult, setAdvisoryResult] = useState<AdvisoryResponse | null>(null)
  const [advisoryError, setAdvisoryError] = useState('')

  useEffect(() => {
    if (!projectId) return
    let cancelled = false
    setLoading(true)
    setError('')
    Promise.all([
      api.getCommanderSituation(projectId),
      api.getCommanderActions(projectId),
    ])
      .then(([sit, act]) => {
        if (cancelled) return
        setSituation(sit)
        setActions(act)
      })
      .catch((e) => {
        if (cancelled) return
        setError(e?.message || '加载作战态势失败')
        notify(e?.message || '加载作战态势失败', 'err')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => { cancelled = true }
  }, [projectId])

  const submitAdvisory = async () => {
    if (!projectId) return
    setSubmitting(true)
    setAdvisoryError('')
    setAdvisoryResult(null)
    try {
      const payload = buildAdvisoryPayload({
        execution_mode: executionMode,
        instruction,
        idempotency_key: idempotencyKey || undefined,
      })
      const res = await api.createCommanderAdvisory(projectId, payload)
      setAdvisoryResult(res)
      notify('建议请求已提交（request-only，待人工确收）', 'ok')
    } catch (e) {
      const msg = (e as { message?: string } | null)?.message || '提交失败'
      setAdvisoryError(msg)
      notify(msg, 'err')
    } finally {
      setSubmitting(false)
    }
  }

  const situationRows = situation ? buildSituationView(situation) : []
  const attentionRows = actions ? buildAttentionView(actions.attention) : []
  const nextActionRows = actions ? buildNextActionsView(actions.next_actions) : []
  const advisoryRow = nextActionRows.find((r) => r.is_advisory)
  const projectName = (situation?.project_scope as { name?: string } | undefined)?.name

  return (
    <div style={{ padding: '20px 24px', maxWidth: 1180, margin: '0 auto' }}>
      <PageTitle
        title="项目作战指挥台"
        sub={
          projectName
            ? `项目：${projectName}（#${projectId}）· 只读作战投影`
            : `项目 #${projectId} · 只读作战投影`
        }
        extra={
          <Tag tone="gray">
            Commander API × {COMMANDER_API_COUNT}
          </Tag>
        }
      />

      {error && (
        <div style={{ marginBottom: 16, padding: '10px 14px', borderRadius: 10, background: 'var(--panel-2)', border: '1px solid var(--red)', color: 'var(--red)', fontSize: 13 }}>
          {error}
        </div>
      )}

      {/* ── SITUATION ── */}
      <Panel title="作战态势（SITUATION）" extra={<Tag tone="gray">{situationRows.length} 维度</Tag>}>
        {loading ? (
          <LoadingBlock />
        ) : situationRows.length === 0 ? (
          <EmptyBlock>暂无态势维度</EmptyBlock>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ textAlign: 'left', color: 'var(--text-2)' }}>
                <th style={{ padding: '8px 10px' }}>维度</th>
                <th style={{ padding: '8px 10px' }}>权威源</th>
                <th style={{ padding: '8px 10px' }}>可用性</th>
                <th style={{ padding: '8px 10px' }}>说明</th>
              </tr>
            </thead>
            <tbody>
              {situationRows.map((r) => (
                <tr key={r.key} style={{ borderTop: '1px solid var(--border)' }}>
                  <td style={{ padding: '8px 10px', fontWeight: 600 }}>{r.label}</td>
                  <td style={{ padding: '8px 10px', color: 'var(--text-2)' }}>{r.source || '—'}</td>
                  <td style={{ padding: '8px 10px' }}><Tag tone={r.meta.tone}>{r.meta.label}</Tag></td>
                  <td style={{ padding: '8px 10px', color: 'var(--text-2)' }}>{r.reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      {/* ── ATTENTION ── */}
      <Panel title="关注事项（ATTENTION）" extra={<Tag tone="gray">{attentionRows.length} 项</Tag>} style={{ marginTop: 16 }}>
        {loading ? (
          <LoadingBlock />
        ) : attentionRows.length === 0 ? (
          <EmptyBlock>暂无关注事项</EmptyBlock>
        ) : (
          <ul style={{ margin: 0, padding: 0, listStyle: 'none' }}>
            {attentionRows.map((a, i) => (
              <li key={i} style={{ padding: '10px 0', borderTop: i === 0 ? 'none' : '1px solid var(--border)' }}>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <Tag tone={a.source_meta ? a.source_meta.tone : 'gray'}>{a.severity}</Tag>
                  <span style={{ fontWeight: 600 }}>{a.source}</span>
                  {a.related_command_id && <Tag tone="gray">→ {a.related_command_id}</Tag>}
                </div>
                <div style={{ marginTop: 6, color: 'var(--text-2)', fontSize: 12.5 }}>{a.reason}</div>
                {a.evidence && (
                  <div style={{ marginTop: 4, color: 'var(--text-2)', fontSize: 12 }}>证据：{a.evidence}</div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {/* ── NEXT ACTIONS ── */}
      <Panel title="下一步行动（NEXT ACTIONS）" extra={<Tag tone="gray">{nextActionRows.length} 命令</Tag>} style={{ marginTop: 16 }}>
        {loading ? (
          <LoadingBlock />
        ) : nextActionRows.length === 0 ? (
          <EmptyBlock>暂无行动建议</EmptyBlock>
        ) : (
          <ul style={{ margin: 0, padding: 0, listStyle: 'none' }}>
            {nextActionRows.map((na, i) => (
              <li key={na.command_id} style={{ padding: '10px 0', borderTop: i === 0 ? 'none' : '1px solid var(--border)' }}>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Tag tone="gray">{na.command_id}</Tag>
                  <Tag tone={toneOf(na.availability_view.state)}>{na.availability_view.label}</Tag>
                  {na.is_advisory && <Tag tone="ok">advisory</Tag>}
                </div>
                <div style={{ marginTop: 6, color: 'var(--text-2)', fontSize: 12.5 }}>
                  {na.reason || '—'}
                  {na.availability_view.note && (
                    <span style={{ marginLeft: 8, color: 'var(--red)' }}>{na.availability_view.note}</span>
                  )}
                </div>
                <div style={{ marginTop: 4, color: 'var(--text-2)', fontSize: 12 }}>
                  执行归属：{na.execution_owner || '—'} · 人工闸门：{na.human_gate || '—'} · 结果权威：{na.result_authority || '—'}
                </div>
                {na.interactive && !readOnly && advisoryRow && (
                  <div style={{ marginTop: 8 }}>
                    <a
                      href={`#/projects/${projectId}/commander#advisory`}
                      onClick={(e) => { e.preventDefault(); document.getElementById('commander-advisory')?.scrollIntoView({ behavior: 'smooth' }) }}
                      style={{ color: 'var(--accent, #2f7cf6)', fontSize: 13 }}
                    >
                      前往「分析建议」提交 →
                    </a>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {/* ── ADVISORY ── */}
      <Panel title="分析建议（ADVISORY）" style={{ marginTop: 16 }} extra={<Tag tone="gray">{ADVISORY_COMMAND_ID}</Tag>}>
        <div id="commander-advisory">
          {readOnly ? (
            <EmptyBlock>只读 / 归档项目，不开放分析建议提交</EmptyBlock>
          ) : (
            <>
              <div style={{ fontSize: 13, color: 'var(--text-2)', marginBottom: 12, lineHeight: 1.6 }}>
                仅可经 <code>{ADVISORY_COMMAND_ID}</code>（CMD-04）提交「分析建议」请求。该请求为
                <b> request-only</b> 且需<b>人工确收（human-gated）</b>；实际受治理执行由既有 Business AI /
                ExternalDispatch 权威完成，Commander 不在此执行、不建第二 AI 权威。
                前端绝不上送服务端权威键（{COMMANDER_FORBIDDEN_CLIENT_KEYS.join('、')}）。
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 640 }}>
                <label style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13 }}>
                  <span style={{ color: 'var(--text-2)' }}>执行通道</span>
                  <select
                    value={executionMode}
                    onChange={(e) => setExecutionMode(e.target.value as AdvisoryExecutionMode)}
                    style={{ padding: '8px 10px', border: '1px solid var(--border)', borderRadius: 8, background: 'var(--panel-2)', fontSize: 13, color: 'var(--text)' }}
                  >
                    <option value="WORKBUDDY">WORKBUDDY（已支持）</option>
                    <option value="PLATFORM_AI">PLATFORM_AI（可能不可用：capability 未配置时服务端诚实拒绝）</option>
                  </select>
                </label>

                <label style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13 }}>
                  <span style={{ color: 'var(--text-2)' }}>指令（可选，交由 Business AI context 处理）</span>
                  <textarea
                    rows={3}
                    value={instruction}
                    placeholder="例如：请基于当前招标与评分，给出差异化报价与风险应对建议"
                    onChange={(e) => setInstruction(e.target.value)}
                    style={{ padding: '8px 10px', border: '1px solid var(--border)', borderRadius: 8, background: 'var(--panel-2)', fontSize: 13, color: 'var(--text)', resize: 'vertical' }}
                  />
                </label>

                <label style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13 }}>
                  <span style={{ color: 'var(--text-2)' }}>幂等键（可选）</span>
                  <input
                    value={idempotencyKey}
                    placeholder="留空由服务端生成"
                    onChange={(e) => setIdempotencyKey(e.target.value)}
                    style={{ padding: '8px 10px', border: '1px solid var(--border)', borderRadius: 8, background: 'var(--panel-2)', fontSize: 13, color: 'var(--text)' }}
                  />
                </label>

                <div>
                  <button
                    className="btn"
                    onClick={submitAdvisory}
                    disabled={submitting}
                    style={{ opacity: submitting ? 0.6 : 1 }}
                  >
                    {submitting ? '提交中…' : '请求分析建议'}
                  </button>
                </div>

                {advisoryError && (
                  <div style={{ padding: '10px 14px', borderRadius: 10, border: '1px solid var(--red)', color: 'var(--red)', fontSize: 12.5 }}>
                    {advisoryError}
                  </div>
                )}

                {advisoryResult && (
                  <div style={{ padding: '12px 14px', borderRadius: 10, border: '1px solid var(--border)', background: 'var(--panel-2)', fontSize: 12.5 }}>
                    <div style={{ fontWeight: 600, marginBottom: 8 }}>请求已受理（只读回执，非最终结果）</div>
                    <div style={{ color: 'var(--text-2)', lineHeight: 1.7 }}>
                      <div>命令：{advisoryResult.command_id}</div>
                      <div>映射任务：{advisoryResult.business_task_type}</div>
                      <div>执行 ID：{advisoryResult.execution_id}</div>
                      <div>通道：{advisoryResult.mode}</div>
                      <div>侧效应：{advisoryResult.side_effect} · 人工闸门：{advisoryResult.human_gate}</div>
                      <div>结果权威：{advisoryResult.result_authority}</div>
                      {advisoryResult.created_job_id != null && <div>Job ID：{advisoryResult.created_job_id}</div>}
                      {advisoryResult.created_attempt_id != null && <div>Attempt ID：{advisoryResult.created_attempt_id}</div>}
                      <div style={{ marginTop: 6, color: 'var(--text-2)' }}>{advisoryResult.note}</div>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </Panel>

      <div style={{ marginTop: 18, fontSize: 12, color: 'var(--text-2)', lineHeight: 1.6 }}>
        本页为只读作战投影，全部数据来自服务端 006C 冻结契约。源状态语义（AVAILABLE / EMPTY / DEGRADED /
        UNAVAILABLE）原样透传；DEGRADED 表示权威源尚未接线，不伪造成 ready。Commander 不持有任何前端权威，
        不判定租户 / 权限 / 就绪度，不伪造 AI 进度、在线状态或 Token 成本。
      </div>
    </div>
  )
}
